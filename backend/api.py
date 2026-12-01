import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date as Date, datetime
from decimal import Decimal
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
from time import time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import bank, chat, payments
from .storage import connection, encode, initialize

COOKIE = "vadarod_demo"
SESSION_LIFETIME = 8 * 60 * 60
TRACE_LIFETIME = 10 * 60
DEV_ORIGINS = {host: f"http://{host}:8081" for host in ("localhost", "127.0.0.1")}
LOCAL_ALLOWED_IPS = frozenset({"127.0.0.1", "::1", "testclient"})
LOG = logging.getLogger(__name__)


def _parse_allowed_ips(raw_value: str | None):
    """Parse ALLOWED_IP / allowed_ip config into (allow_all, exact_hosts, networks, is_local_only)."""
    raw = (raw_value or "").strip()
    if not raw:
        return False, set(LOCAL_ALLOWED_IPS), [], True
    tokens = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
    if any(token.casefold() in {"all", "*"} for token in tokens):
        return True, set(), [], False
    exact: set[str] = set()
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    local_only = True
    for token in tokens:
        try:
            net = ipaddress.ip_network(token, strict=False)
            networks.append(net)
            if not net.is_loopback:
                local_only = False
        except ValueError:
            exact.add(token)
            if token not in LOCAL_ALLOWED_IPS:
                local_only = False
    return False, exact, networks, local_only


def _is_ip_allowed(client_host: str | None, allow_all: bool, exact: set[str], networks) -> bool:
    """Return True if the connecting client IP is permitted by ALLOWED_IP."""
    if allow_all:
        return True
    if not client_host:
        return False
    if client_host in exact:
        return True
    try:
        addr = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
        if str(addr) in exact:
            return True
    return any(addr in net for net in networks)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatInput(Input):
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    client_id: Annotated[int, Field(gt=0)] | None = None
    account: Annotated[str, Field(max_length=32)] | None = None
    trace_id: UUID | None = None
    version: Annotated[int, Field(ge=1)] | None = None
    draft_id: UUID | None = None
    draft_version: Annotated[int, Field(ge=1)] | None = None


class SessionInput(Input):
    client_id: Annotated[int, Field(strict=True, gt=0, le=2**53 - 1)] | None = None


class ChoiceInput(Input):
    trace_id: UUID
    version: Annotated[int, Field(ge=1)]
    choice: Annotated[str, Field(min_length=1, max_length=80)]


class ForecastActionInput(Input):
    trace_id: UUID
    version: Annotated[int, Field(ge=1)]
    operation: Literal["compare", "prepare", "update", "remove"]
    date: Date | None = None
    event_id: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    amount_cents: Annotated[int, Field(strict=True, gt=0, le=chat.MAX_MONEY_CENTS)] | None = None
    recipient_id: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    purpose: Annotated[str, Field(min_length=1, max_length=bank.MAX_PURPOSE_LENGTH)] | None = None


class BankPatch(Input):
    attributes: list[dict[str, str | None]]
    isFavorite: bool | None = None


class VersionInput(Input):
    version: Annotated[int, Field(ge=1)]


class ChallengeInput(VersionInput):
    acknowledged_document_id: Annotated[int, Field(strict=True, gt=0, le=2**53 - 1)] | None = None


class ConfirmInput(VersionInput):
    code: Annotated[str, Field(pattern=r"^[0-9]{4}$")] | None = None


def trace_row(db, session, trace_id=None):
    if trace_id is None:
        row = db.execute(
            """SELECT * FROM chat_traces AS trace WHERE session=?
               ORDER BY COALESCE((
                   SELECT MAX(at) FROM demo_events WHERE trace_id=trace.id AND event='chat.result'
               ), trace.created_at) DESC, rowid DESC LIMIT 1""", (session,)
        ).fetchone()
    else:
        row = db.execute(
            "SELECT * FROM chat_traces WHERE session=? AND id=?", (session, str(trace_id))
        ).fetchone()
    if row is None:
        raise HTTPException(404, "История запроса не найдена")
    return row


def explanation(db, row):
    events = db.execute(
        "SELECT at, event, version, result FROM demo_events WHERE trace_id=? AND event<>'chat.result' ORDER BY id",
        (row["id"],),
    )
    result = {
        "trace_id": row["id"],
        "facts": json.loads(row["facts"]),
        "events": [
            {"at": event["at"], "event": event["event"], "version": event["version"],
             **json.loads(event["result"])}
            for event in events
        ],
    }
    draft = payment_draft_for_trace(db, row["session"], row["id"])
    if draft is not None:
        result["payment_status"] = payments.status_summary(db, draft)
    return result


def payment_draft_for_trace(db, session, trace_id=None):
    query = "SELECT * FROM payment_drafts WHERE session=?"
    parameters = (session,)
    if trace_id is not None:
        query += " AND trace_id=?"
        parameters += (str(trace_id),)
    return db.execute(query + " ORDER BY rowid DESC LIMIT 1", parameters).fetchone()


def demo_profile(profile):
    return {
        "id": profile["id"],
        "name": profile["name"],
        "unp": profile.get("unp"),
        "is_ip": (profile.get("type") or {}).get("nameShort") == "ИП",
    }


def document_day(value):
    if not value:
        return None
    try:
        return Date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return datetime.strptime(value[:10], "%d.%m.%Y").date().isoformat()


def demo_document(doc):
    attrs = {entry["enumName"]: entry["value"] for entry in doc["attributes"]}
    amount = attrs.get(bank.AMOUNT)
    status = doc.get("status") or {}
    return {
        "id": doc["id"],
        "status_id": status.get("id"),
        "status_name": status.get("name"),
        "business_description": status.get("businessDescription"),
        "declined": bank.is_declined(status),
        "document_number": attrs.get("COMMON_COLUMNS_DOC_NUMBER"),
        "document_date": document_day(attrs.get(bank.DOC_DATE)),
        "execution_date": document_day(attrs.get(bank.EXECUTED)),
        "amount_cents": int(Decimal(amount) * 100) if amount else None,
        "currency": "BYN" if attrs.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE") == "933" else None,
        "recipient_name": attrs.get("COMMON_COLUMNS_CONTRAGENT"),
        "purpose": attrs.get("PAYMENT_PURPOSE"),
        "payer_account": attrs.get(bank.ACCOUNT),
        "recipient_account": attrs.get(bank.RECIPIENT_ACCOUNT),
        "recipient_unp": attrs.get("COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"),
        "recipient_bic": attrs.get("COMMON_COLUMNS_CONTRAGENT_BANK_BIC"),
    }


def create_app(path: Path | None = None, *, settle_delay=2.0):
    path = Path(path or os.environ.get("VADAROD_DB", ".var/demo.sqlite3"))
    client_id = int(os.environ.get("VADAROD_CLIENT_ID", "2000000020"))
    actor = int(os.environ.get("VADAROD_ACTOR_ID", "1001"))
    model_base = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
    model_url = f"{model_base}/chat/completions" if model_base else os.environ.get("VADAROD_MODEL_URL")
    model_name = os.environ.get("OPENAI_MODEL") or "qwen3:4b"
    model_key = os.environ.get("OPENAI_API_KEY") or None
    bank_token = os.environ.get("VADAROD_INTERNAL_BANK_TOKEN")
    demo_decline = os.environ.get("VADAROD_DEMO_DECLINE") == "1"
    otp_secret = secrets.token_bytes(32)

    async def settlement():
        while True:
            await asyncio.sleep(0.25)
            try:
                await asyncio.to_thread(payments.settle_due, path, declined=demo_decline)
            except (bank.BankError, sqlite3.Error):
                LOG.error("Local bank settlement failed; pending operations will be retried")

    @asynccontextmanager
    async def lifespan(app):
        initialize(path)
        worker = asyncio.create_task(settlement())
        try:
            yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker

    allow_all_ips, allowed_exact_ips, allowed_networks, local_ips_only = _parse_allowed_ips(
        os.environ.get("ALLOWED_IP") or os.environ.get("allowed_ip")
    )

    app = FastAPI(title="Платёж с проверкой · Симуляция", lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.add_middleware(
        CORSMiddleware, allow_origins=list(DEV_ORIGINS.values()), allow_credentials=True,
        allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Demo-Session"],
        expose_headers=["X-Demo-Session"],
    )
    trusted_hosts = ["localhost", "127.0.0.1", "testserver"] if local_ips_only else ["*"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)

    @app.middleware("http")
    async def protect_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        same_origin = f"{request.url.scheme}://{request.headers.get('host')}"
        allowed_origins = {None, same_origin}
        if request.url.scheme == "http" and (dev_origin := DEV_ORIGINS.get(request.url.hostname)):
            allowed_origins.add(dev_origin)
        if origin not in allowed_origins and (
            request.url.path.startswith("/api/") or request.method not in {"GET", "HEAD", "OPTIONS"}
        ):
            return JSONResponse({"detail": "Источник запроса не разрешён"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def enforce_allowed_ip(request: Request, call_next):
        client_host = request.client.host if request.client else None
        if not _is_ip_allowed(client_host, allow_all_ips, allowed_exact_ips, allowed_networks):
            return JSONResponse({"detail": "Доступ с вашего IP-адреса запрещён"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Неверный формат запроса"}, status_code=422)

    @app.exception_handler(bank.BankError)
    async def bank_error(request, exc):
        message = exc.message if exc.status < 500 else "Локальный банк временно недоступен"
        return JSONResponse({"code": exc.code, "detail": message}, status_code=exc.status)

    def cookie_hash(request):
        token = request.cookies.get(COOKIE) or request.headers.get("x-demo-session") or ""
        return hashlib.sha256(token.encode()).hexdigest()

    def revoke_session(db, token_hash):
        # Keep the draft and audit history linked to the revoked session.
        db.execute("UPDATE demo_sessions SET expires_at=0 WHERE token_hash=?", (token_hash,))

    def session_for(db, request, response=None, selected_client=None):
        token_hash = cookie_hash(request)
        row = db.execute(
            "SELECT * FROM demo_sessions WHERE token_hash=? AND expires_at>?", (token_hash, time())
        ).fetchone()
        if row and selected_client in {None, row["client_id"]}:
            return row["token_hash"], row["client_id"]
        if response is None:
            raise HTTPException(401, "Откройте сессию чата")
        requested = selected_client if selected_client is not None else client_id
        try:
            bank.profile(db, requested)
        except bank.BankError as exc:
            if exc.status == 404 and selected_client is None:
                raise HTTPException(503, "Загрузите локальный банковский архив") from exc
            raise
        if row:
            revoke_session(db, token_hash)
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        db.execute("INSERT INTO demo_sessions VALUES (?, ?, ?)", (token_hash, requested, time() + SESSION_LIFETIME))
        response.set_cookie(
            COOKIE, token, httponly=True, samesite="strict", max_age=SESSION_LIFETIME,
            secure=request.url.scheme == "https",
        )
        response.headers["X-Demo-Session"] = token
        return token_hash, requested

    def session_data(db, client):
        profiles = [
            demo_profile(json.loads(row["payload"]))
            for row in db.execute("SELECT payload FROM clients ORDER BY id")
        ]
        return {"profile": demo_profile(bank.profile(db, client)), "profiles": profiles, "simulation": True}

    @app.get("/api/session")
    def read_session(request: Request):
        with connection(path) as db:
            _, client = session_for(db, request)
            return session_data(db, client)

    @app.post("/api/session")
    def start_session(body: SessionInput, request: Request, response: Response):
        with connection(path, write=True) as db:
            _, client = session_for(db, request, response, selected_client=body.client_id)
            return session_data(db, client)

    @app.post("/api/session/logout")
    def logout_session(request: Request, response: Response):
        with connection(path, write=True) as db:
            revoke_session(db, cookie_hash(request))
        response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=request.url.scheme == "https")
        return {"simulation": True}

    @app.get("/api/accounts")
    def list_accounts(request: Request):
        with connection(path) as db:
            _, client = session_for(db, request)
            accounts = []
            for number in bank.profile(db, client)["accounts"]:
                try:
                    balance, _ = bank.account_state(db, client, number)
                except bank.BankError as exc:
                    if exc.code not in {"ACCOUNT_NOT_FOUND", "INVALID_IBAN"}:
                        raise
                    balance = None
                accounts.append({
                    "number": number, "balance_cents": balance,
                    "currency": "BYN" if balance is not None else None,
                })
            return {"accounts": accounts, "simulation": True}

    @app.get("/healthz")
    def health():
        with connection(path) as db:
            db.execute("SELECT COUNT(*) FROM demo_sessions").fetchone()
        return {"status": "ok", "simulation": True}

    def run_chat(db, session, client, *, message="", account=None, trace_id=None, version=None, choice=None,
                 intent=None, forecast_action=None):
        if intent == "payment_status":
            if trace_id is not None:
                trace_row(db, session, trace_id)
            draft = payment_draft_for_trace(db, session, trace_id)
            status = payments.status_summary(db, draft) if draft is not None else None
            if draft is not None:
                payments.audit(db, draft["trace_id"], "chat.result", draft["version"])
            return {
                "trace_id": draft["trace_id"] if draft is not None else None, "state": "payment_status",
                "message": status["message"] if status else "В этой сессии нет карточки платежа для проверки статуса.",
                "data": {"payment_status": status} if status else {},
                "actions": [], "can_continue": False, "simulation": True,
            }
        if intent == "explain":
            try:
                previous = explanation(db, trace_row(db, session, trace_id))
            except HTTPException as exc:
                if trace_id is not None or exc.status_code != 404:
                    raise
                return {"trace_id": None, "state": "no_trace", "message": "Сначала задайте вопрос",
                        "data": {}, "actions": [], "can_continue": False, "simulation": True}
            status = previous.get("payment_status")
            return {"trace_id": previous["trace_id"], "state": "explanation",
                    "message": status["message"] if status else "Расчёт и проверка по сохранённым данным",
                    "data": previous, "actions": [], "can_continue": False, "simulation": True}
        previous = trace_row(db, session, trace_id) if trace_id else None
        context = None
        if previous is not None:
            if previous["version"] != version or previous["expires_at"] <= time() or not previous["context"]:
                raise HTTPException(409, "Уточнение больше не действует. Начните новый запрос")
            context = json.loads(previous["context"])
        if forecast_action is not None and not (context and "forecast_snapshot" in context):
            raise HTTPException(409, "Сначала рассчитайте прогноз")
        current_id = previous["id"] if previous else str(uuid4())
        step = previous["version"] + 1 if previous else 1
        try:
            result = chat.handle_chat(
                db, client, message, account=account, context=context, choice=choice,
                intent=intent, forecast_action=forecast_action,
                forecast_events={
                    row["account"]: json.loads(row["events"])
                    for row in db.execute("SELECT account, events FROM forecast_plans WHERE session=?", (session,))
                },
            )
        except bank.BankError as exc:
            result = {"state": "bank_error", "message": "Банк не смог ответить. Повторите запрос или уточните счёт",
                      "data": {}, "actions": [], "facts": [{"status": exc.status, "code": exc.code}]}
        facts = result.pop("facts", [])
        forecast_events = result.pop("forecast_events", None)
        forecast_account = result.pop("forecast_account", None)
        if forecast_events is not None and forecast_account is not None:
            db.execute(
                """INSERT INTO forecast_plans VALUES (?, ?, ?)
                   ON CONFLICT(session, account) DO UPDATE SET events=excluded.events""",
                (session, forecast_account, encode(forecast_events)),
            )
        context_value = result.pop("context", None)
        context_json = encode(context_value) if context_value is not None else None
        snapshot = result.pop("draft", None)
        if previous is None:
            now = time()
            db.execute(
                """INSERT INTO chat_traces(id, session, created_at, expires_at, facts, context)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (current_id, session, now, now + TRACE_LIFETIME, encode(facts), context_json),
            )
        else:
            db.execute(
                "UPDATE chat_traces SET version=?, facts=?, context=? WHERE id=?",
                (step, encode(json.loads(previous["facts"]) + facts), context_json, current_id),
            )
        payments.audit(db, current_id, "chat.result", step)
        for fact in facts:
            if fact.get("event") in {"bank.call", "bank.result", "recipient.conflict"}:
                payments.audit(db, current_id, fact["event"], step,
                               **{key: value for key, value in fact.items() if key != "event"})
        if snapshot is not None:
            draft_id = str(uuid4())
            db.execute(
                """INSERT INTO payment_drafts(id, trace_id, session, client_id, snapshot, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (draft_id, current_id, session, client, encode(snapshot), time() + TRACE_LIFETIME),
            )
            payments.audit(db, current_id, "preview.ready", draft_id=draft_id)
            draft = payments.public_draft(db, payments.get_draft(db, session, draft_id))
            result.setdefault("data", {})["draft"] = draft
        return {
            **result, "trace_id": current_id, "version": step,
            "can_continue": context_value is not None and (
                "forecast_snapshot" not in context_value or bool(context_value.get("allowed"))
            ),
            "simulation": True,
        }

    @app.post("/api/chat")
    def post_chat(body: ChatInput, request: Request, response: Response):
        if not body.message.strip():
            raise HTTPException(422, "Введите сообщение")
        pending_intent = None
        if body.client_id is not None or body.trace_id is not None:
            with connection(path) as db:
                session, client = session_for(db, request)
                if body.client_id is not None and client != body.client_id:
                    raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
                if body.trace_id is not None:
                    previous = trace_row(db, session, body.trace_id)
                    if previous["version"] == body.version and previous["expires_at"] > time() and previous["context"]:
                        pending_intent = json.loads(previous["context"])["intent"]
        intent = chat.classify_message(
            model_url, body.message, pending_intent=pending_intent, model_name=model_name, model_key=model_key,
        )
        if intent is None:
            raise HTTPException(503, "Локальная модель не ответила. Повторите запрос позже.")
        with connection(path, write=True) as db:
            session, client = session_for(db, request, response if body.client_id is None else None)
            if body.client_id is not None and client != body.client_id:
                raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
            if body.draft_id is not None and chat.is_cancel_reply(body.message):
                row = payments.get_draft(db, session, str(body.draft_id))
                payments.check_version(row, body.draft_version)
                draft = payments.public_draft(db, payments.cancel_draft(db, row))
                payments.audit(db, draft["trace_id"], "chat.result", draft["version"])
                return {
                    "trace_id": draft["trace_id"], "state": "cancelled",
                    "message": "Карточка отменена. Отправки в банк не было.",
                    "data": {"draft": draft}, "actions": [], "can_continue": False, "simulation": True,
                }
            return run_chat(db, session, client, message=body.message, account=body.account,
                            trace_id=body.trace_id, version=body.version, intent=intent)

    @app.post("/api/chat/choices")
    def post_choice(body: ChoiceInput, request: Request):
        with connection(path, write=True) as db:
            session, client = session_for(db, request)
            return run_chat(db, session, client, trace_id=body.trace_id,
                            version=body.version, choice=body.choice)

    @app.post("/api/chat/forecast-action")
    def post_forecast_action(body: ForecastActionInput, request: Request):
        with connection(path, write=True) as db:
            session, client = session_for(db, request)
            return run_chat(
                db, session, client, trace_id=body.trace_id, version=body.version,
                forecast_action=body.model_dump(mode="json", exclude={"trace_id", "version"}, exclude_none=True),
            )

    @app.get("/api/traces/{trace_id}")
    def get_trace(trace_id: UUID, request: Request):
        with connection(path) as db:
            session, _ = session_for(db, request)
            return explanation(db, trace_row(db, session, trace_id))

    @app.get("/api/drafts")
    def list_drafts(request: Request):
        with connection(path) as db:
            session, _ = session_for(db, request)
            rows = db.execute(
                "SELECT * FROM payment_drafts WHERE session=? ORDER BY rowid DESC LIMIT 20", (session,),
            )
            return {"drafts": [payments.public_draft(db, row) for row in rows], "simulation": True}

    @app.get("/api/drafts/{draft_id}")
    def read_draft(draft_id: UUID, request: Request):
        with connection(path) as db:
            session, _ = session_for(db, request)
            return payments.public_draft(db, payments.get_draft(db, session, str(draft_id)))

    @app.post("/api/drafts/{draft_id}/signature-challenge")
    def challenge(draft_id: UUID, body: ChallengeInput, request: Request):
        with connection(path, write=True) as db:
            session, _ = session_for(db, request)
            row = payments.get_draft(db, session, str(draft_id))
            payments.check_version(row, body.version)
            return payments.issue_challenge(db, row, otp_secret, acknowledged_document_id=body.acknowledged_document_id)

    @app.post("/api/drafts/{draft_id}/confirm")
    def confirm(draft_id: UUID, body: ConfirmInput, request: Request):
        with connection(path, write=True) as db:
            session, _ = session_for(db, request)
            row = payments.get_draft(db, session, str(draft_id))
            payments.check_version(row, body.version)
            error = payments.approve(db, row, otp_secret, body.code)
        if error is not None:
            raise HTTPException(*error)
        return payments.advance(path, session, str(draft_id), actor, delay=settle_delay)

    @app.post("/api/drafts/{draft_id}/cancel")
    def cancel(draft_id: UUID, body: VersionInput, request: Request):
        with connection(path, write=True) as db:
            session, _ = session_for(db, request)
            row = payments.get_draft(db, session, str(draft_id))
            payments.check_version(row, body.version)
            return payments.public_draft(db, payments.cancel_draft(db, row))

    def bank_client(db, request, supplied=None):
        _, client = session_for(db, request)
        if supplied is not None and client != supplied:
            raise HTTPException(404, "Ресурс не найден")
        return client

    @app.get("/api/v1/clients/{id}")
    def read_profile(id: int, request: Request, x_request_id: Annotated[UUID, Header()]):
        with connection(path) as db:
            return bank.profile(db, bank_client(db, request, id))

    @app.get("/api/v1/accounts/{account_number}/balance")
    def read_balance(account_number: str, request: Request, x_request_id: Annotated[UUID, Header()]):
        with connection(path) as db:
            return bank.balance(db, bank_client(db, request), account_number)

    @app.get("/api/v1/clients/{id}/counterparties")
    def read_counterparties(
        id: int, request: Request, x_request_id: Annotated[UUID, Header()],
        name: str | None = None, unp: str | None = None,
    ):
        with connection(path) as db:
            return bank.counterparties(db, bank_client(db, request, id), name=name, unp=unp)

    @app.get("/api/v1/clients/{id}/documents")
    def read_documents(
        id: int, request: Request, x_request_id: Annotated[UUID, Header()],
        doc_type: Annotated[str | None, Query(alias="docType")] = None,
        status_id: Annotated[int | None, Query(alias="statusId")] = None,
        date_from: Annotated[Date | None, Query(alias="dateFrom")] = None,
        date_to: Annotated[Date | None, Query(alias="dateTo")] = None,
        is_favorite: Annotated[bool | None, Query(alias="isFavorite")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    ):
        with connection(path) as db:
            return bank.documents(
                db, bank_client(db, request, id), doc_type=doc_type, status_id=status_id,
                date_from=date_from.isoformat() if date_from else None,
                date_to=date_to.isoformat() if date_to else None,
                is_favorite=is_favorite, limit=limit, offset=offset,
            )

    def internal_bank(request):
        token = request.headers.get("authorization", "")
        if not bank_token or not secrets.compare_digest(
            token.encode(), f"Bearer {bank_token}".encode()
        ):
            raise HTTPException(403, "Внутренний вызов банка")

    @app.post("/api/v1/clients/{id}/documents", status_code=201)
    def create_document(
        id: int, body: dict, request: Request, response: Response,
        x_request_id: Annotated[UUID, Header()],
        x_idempotency_key: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        internal_bank(request)
        if body != payments.create_body(actor):
            raise HTTPException(422, "Проверьте метаданные симулятора")
        with connection(path, write=True) as db:
            result = bank.create(
                db, id, body, str(x_idempotency_key), authorization_id=str(x_authorization_id)
            )
        response.headers["Location"] = f"/api/v1/clients/{id}/documents/{result['id']}"
        return result

    @app.patch("/api/v1/clients/{id}/documents/{document_id}")
    def patch_document(
        id: int, document_id: int, body: BankPatch, request: Request,
        x_request_id: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        internal_bank(request)
        with connection(path, write=True) as db:
            return bank.patch(
                db, id, document_id, body.attributes, authorization_id=str(x_authorization_id),
                is_favorite=body.isFavorite,
            )

    @app.post("/api/v1/clients/{id}/documents/{document_id}/sign")
    def sign_document(
        id: int, document_id: int, body: dict, request: Request,
        x_request_id: Annotated[UUID, Header()],
        x_idempotency_key: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        internal_bank(request)
        with connection(path, write=True) as db:
            return bank.sign(
                db, id, document_id, body, str(x_idempotency_key),
                authorization_id=str(x_authorization_id),
            )

    @app.get("/api/documents")
    def list_documents(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
        declined: bool = False,
    ):
        with connection(path) as db:
            client = bank_client(db, request)
            documents = bank.documents(db, client, limit=limit, offset=offset, declined_only=declined)
            next_offset = offset + len(documents)
            if len(documents) < limit or not bank.documents(
                db, client, limit=1, offset=next_offset, declined_only=declined,
            ):
                next_offset = None
            return {
                "documents": [demo_document(item) for item in documents],
                "next_offset": next_offset,
                "simulation": True,
            }

    @app.get("/api/documents/{document_id}")
    def source_document(document_id: int, request: Request, view: Annotated[Literal["demo"] | None, Query()] = None):
        with connection(path) as db:
            document = bank.document(db, bank_client(db, request), document_id)
            return demo_document(document) if view == "demo" else document

    return app
