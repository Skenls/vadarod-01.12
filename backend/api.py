import asyncio
import base64
import binascii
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

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import assistant_skill, bank, bank_gateway, chat, chat_read, payments, speech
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
    operation: Literal["compare", "prepare", "update", "remove", "add", "clear_plan"]
    date: Date | None = None
    end_date: Date | None = None
    event_id: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    series_id: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    amount_cents: Annotated[int, Field(strict=True, gt=0, le=chat.MAX_MONEY_CENTS)] | None = None
    kind: Literal["expense", "receipt"] | None = None
    frequency: Literal["once", "daily", "weekly", "biweekly", "monthly", "every_n_days"] | None = None
    interval_days: Annotated[int, Field(strict=True, ge=1, le=365)] | None = None
    occurrences: Annotated[int, Field(strict=True, ge=1, le=chat.MAX_PLAN_SERIES_ITEMS)] | None = None
    label: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    recipient_id: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    purpose: Annotated[str, Field(min_length=1, max_length=bank.MAX_PURPOSE_LENGTH)] | None = None


class VersionInput(Input):
    version: Annotated[int, Field(ge=1)]


class ChallengeInput(VersionInput):
    acknowledged_document_id: Annotated[int, Field(strict=True, gt=0, le=2**53 - 1)] | None = None


class ConfirmInput(VersionInput):
    code: Annotated[str, Field(pattern=r"^[0-9]{4}$")] | None = None


class SpeechJsonInput(Input):
    audio_base64: Annotated[str, Field(min_length=1, max_length=35_000_000)]
    filename: Annotated[str, Field(min_length=1, max_length=80)] = "voice.m4a"
    content_type: Annotated[str, Field(min_length=1, max_length=80)] = "audio/m4a"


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
    outcome = db.execute(
        "SELECT result FROM demo_events WHERE trace_id=? AND event='chat.result' ORDER BY id DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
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
    if outcome is not None and (summary := json.loads(outcome["result"]).get("summary")):
        result["summary"] = summary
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
    whisper_base = os.environ.get("WHISPER_BASE_URL", "").rstrip("/")
    whisper_language = os.environ.get("WHISPER_LANGUAGE", "ru").strip() or "ru"
    context_turns_limit = max(5, int(os.environ.get("CHAT_CONTEXT_TURNS", "40") or "40"))
    bank_token = os.environ.get("VADAROD_INTERNAL_BANK_TOKEN")
    demo_decline = os.environ.get("VADAROD_DEMO_DECLINE") == "1"
    otp_secret = secrets.token_bytes(32)

    async def settlement():
        while True:
            await asyncio.sleep(0.25)
            try:
                with bank_gateway.use_gateway(gateway):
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

    app.add_exception_handler(RequestValidationError, bank_gateway.validation_error)
    app.add_exception_handler(bank.BankError, bank_gateway.bank_error)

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

    def session_chat_history(db, session, client_id, *, limit=context_turns_limit):
        rows = db.execute(
            """SELECT turn_number, trace_id, created_at, intent, state, user_message, assistant_message, snapshot
               FROM chat_history WHERE session=? AND client_id=?
               ORDER BY turn_number DESC, id DESC LIMIT ?""",
            (session, client_id, limit),
        ).fetchall()
        return [
            {
                "turn_number": row["turn_number"],
                "trace_id": row["trace_id"],
                "created_at": row["created_at"],
                "intent": row["intent"],
                "state": row["state"],
                "user_message": row["user_message"],
                "assistant_message": row["assistant_message"],
                "snapshot": json.loads(row["snapshot"]),
            }
            for row in reversed(rows)
        ]

    def active_session_draft(db, session, client_id, draft_id=None):
        if draft_id is not None:
            row = db.execute(
                "SELECT * FROM payment_drafts WHERE id=? AND session=? AND client_id=?",
                (str(draft_id), session, client_id),
            ).fetchone()
        else:
            row = db.execute(
                """SELECT * FROM payment_drafts WHERE session=? AND client_id=?
                   AND stage IN ('awaiting_confirmation', 'awaiting_code') AND expires_at>?
                   ORDER BY rowid DESC LIMIT 1""",
                (session, client_id, time()),
            ).fetchone()
        if row is None:
            return None
        stage = payments.draft_stage(row)
        if stage not in payments.PENDING:
            return None
        return {
            "id": row["id"],
            "trace_id": row["trace_id"],
            "stage": stage,
            "payment": json.loads(row["snapshot"]),
        }

    def record_chat_turn(db, session, client_id, trace_id, intent, user_message, result,
                         context_value=None, draft=None, history_documents=None):
        if result.get("state") in {"no_trace", "confirmation_required"}:
            return
        snap = chat.build_history_snapshot(
            user_message, intent, result,
            context_value=context_value, draft=draft, history_documents=history_documents,
        )
        existing = db.execute(
            "SELECT id, user_message FROM chat_history WHERE session=? AND client_id=? AND trace_id=? ORDER BY id DESC LIMIT 1",
            (session, client_id, trace_id),
        ).fetchone()
        if existing is not None:
            merged_user = existing["user_message"]
            if user_message and user_message.strip() and user_message.strip() not in merged_user:
                merged_user = f"{merged_user}; {user_message.strip()}"
            db.execute(
                """UPDATE chat_history SET intent=?, state=?, user_message=?, assistant_message=?, snapshot=?
                   WHERE id=?""",
                (snap.get("intent"), result["state"], merged_user, result["message"], encode(snap), existing["id"]),
            )
            return
        next_turn = (db.execute(
            "SELECT COALESCE(MAX(turn_number), 0) FROM chat_history WHERE session=? AND client_id=?",
            (session, client_id),
        ).fetchone()[0] or 0) + 1
        db.execute(
            """INSERT INTO chat_history(
                   session, client_id, trace_id, turn_number, created_at,
                   intent, state, user_message, assistant_message, snapshot
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session, client_id, trace_id, next_turn, time(),
                snap.get("intent"), result["state"], (user_message or snap.get("query") or "").strip(),
                result["message"], encode(snap),
            ),
        )

    def fallback_kind(result, message, intent):
        events = {fact.get("event") for fact in result.get("facts", [])}
        if events & {"intent.unknown", "payment.ineligible_request", "context.unmodifiable"}:
            return "free"
        if "history.empty" in events and chat._period(message.casefold(), datetime.now(chat.MINSK_ZONE).date()) == (None, None):
            return "history_match" if intent == "history" else "archive"
        if "input.invalid" in events and intent == "forecast":
            msg = result.get("message") or ""
            if not any(token in msg for token in ("BYN", "повторите запрос, указав только", "больше нуля")):
                return "archive"
        return None

    def run_chat(db, session, client, *, message="", account=None, trace_id=None, version=None, choice=None,
                 intent=None, forecast_action=None, reasoning_plan=None, read_result=None, list_limit=None,
                 active_draft=None, seed_context=None, allow_llm_fallback=False):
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
                    "message": status["message"] if status else previous.get("summary", "Расчёт и проверка по сохранённым данным"),
                    "data": previous, "actions": [], "can_continue": False, "simulation": True}
        previous = trace_row(db, session, trace_id) if trace_id else None
        context = seed_context
        if previous is not None:
            if previous["version"] != version or previous["expires_at"] <= time() or not previous["context"]:
                raise HTTPException(409, "Уточнение больше не действует. Начните новый запрос")
            context = json.loads(previous["context"])
        if forecast_action is not None and not (context and "forecast_snapshot" in context):
            raise HTTPException(409, "Сначала рассчитайте прогноз")
        current_id = previous["id"] if previous else str(uuid4())
        step = previous["version"] + 1 if previous else 1
        try:
            with bank_gateway.use_gateway(gateway):
                session_plans = {
                    row["account"]: json.loads(row["events"])
                    for row in db.execute("SELECT account, events FROM forecast_plans WHERE session=?", (session,))
                }
                if list_limit is not None:
                    result = chat.list_transactions(db, client, list_limit)
                elif read_result is not None:
                    result = read_result
                elif reasoning_plan is not None:
                    result = chat.execute_context_turn(
                        db, client, message, reasoning_plan,
                        account=account, forecast_events=session_plans, active_draft=active_draft,
                    )
                else:
                    result = chat.handle_chat(
                        db, client, message, account=account, context=context, choice=choice,
                        intent=intent, forecast_action=forecast_action,
                        forecast_events=session_plans, active_draft=active_draft,
                    )
        except bank.BankError as exc:
            result = {"state": "bank_error", "message": "Банк не смог ответить. Повторите запрос или уточните счёт",
                      "data": {}, "actions": [], "facts": [{"status": exc.status, "code": exc.code}]}
        if allow_llm_fallback and read_result is None and list_limit is None and previous is None:
            kind = fallback_kind(result, message, intent)
            if kind is not None:
                return {"_fallback": kind}
        facts = result.pop("facts", [])
        history_documents = result.pop("history_documents", None)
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
        summary = result["message"]
        if read_result is not None:
            summary = "Ответ по данным текущего профиля" if result["data"] else "Свободный ответ ассистента"
        payments.audit(db, current_id, "chat.result", step, summary=summary)
        bank_requests = {}
        for fact in facts:
            event = fact.get("event")
            if event in {"bank.call", "bank.result", "recipient.conflict"}:
                details = {key: value for key, value in fact.items() if key != "event"}
                if event == "bank.call":
                    bank_requests[fact["operation"]] = fact["request_id"]
                elif event == "bank.result" and "request_id" not in details:
                    details["request_id"] = bank_requests.get(fact["operation"])
                payments.audit(db, current_id, event, step, **details)
        draft = None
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
        record_chat_turn(
            db, session, client, current_id,
            (context_value or {}).get("intent") or intent,
            message, result, context_value=context_value, draft=draft, history_documents=history_documents,
        )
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
        if body.draft_id is not None and chat.is_cancel_reply(body.message):
            with connection(path, write=True) as db:
                session, client = session_for(db, request)
                if body.client_id is not None and client != body.client_id:
                    raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
                row = payments.get_draft(db, session, str(body.draft_id))
                payments.check_version(row, body.draft_version)
                draft = payments.public_draft(db, payments.cancel_draft(db, row))
                message = "Карточка отменена. Отправки в банк не было."
                payments.audit(db, draft["trace_id"], "chat.result", draft["version"], summary=message)
                return {
                    "trace_id": draft["trace_id"], "state": "cancelled", "message": message,
                    "data": {"draft": draft}, "actions": [], "can_continue": False, "simulation": True,
                }
        pending_intent = None
        pending_purpose = False
        pending_context = None
        pending_options = None
        session_history = []
        session_plans = {}
        active_draft = None
        with connection(path) as db:
            token_hash = cookie_hash(request)
            existing_session = db.execute(
                "SELECT token_hash, client_id FROM demo_sessions WHERE token_hash=? AND expires_at>?",
                (token_hash, time()),
            ).fetchone()
            if existing_session is None and (body.client_id is not None or body.trace_id is not None):
                raise HTTPException(401, "Откройте сессию чата")
            if existing_session is not None:
                if body.client_id is not None and existing_session["client_id"] != body.client_id:
                    raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
                if body.trace_id is not None:
                    previous = trace_row(db, existing_session["token_hash"], body.trace_id)
                    if previous["version"] == body.version and previous["expires_at"] > time() and previous["context"]:
                        pending = json.loads(previous["context"])
                        pending_context = pending
                        pending_intent = pending["intent"]
                        pending_purpose = chat.awaits_payment_purpose(pending)
                        pending_options = pending.get("choice_options")
                session_history = session_chat_history(db, existing_session["token_hash"], existing_session["client_id"])
                session_plans = {
                    row["account"]: json.loads(row["events"])
                    for row in db.execute(
                        "SELECT account, events FROM forecast_plans WHERE session=?",
                        (existing_session["token_hash"],),
                    )
                }
                active_draft = active_session_draft(
                    db, existing_session["token_hash"], existing_session["client_id"], draft_id=body.draft_id,
                )
        violation = assistant_skill.detect_policy_violation(body.message, pending_purpose=pending_purpose)
        if violation is not None:
            with connection(path, write=True) as db:
                session, client = session_for(
                    db, request, response if body.client_id is None and existing_session is None else None,
                )
                if body.client_id is not None and client != body.client_id:
                    raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
                return run_chat(
                    db, session, client, message=body.message, account=body.account,
                    intent="off_topic", read_result=assistant_skill.policy_refusal(violation),
                    active_draft=active_draft, allow_llm_fallback=False,
                )
        list_limit = chat.transaction_list_limit(body.message)
        matched_choice_id = (
            chat.match_text_choice(body.message, pending_context)
            if pending_context and pending_context.get("allowed")
            else None
        )
        matched_text_choice = matched_choice_id is not None
        if matched_text_choice and pending_context.get("skill_resume") == "chat_read":
            resolution = assistant_skill.resolve_skill_choice(pending_context, matched_choice_id)
            target_client = existing_session["client_id"] if existing_session else client_id
            if resolution["mode"] == "chat_read":
                skill_read = chat_read.respond(
                    path, target_client, resolution["message"], session_history,
                    intent="archive", account=resolution.get("account") or body.account,
                    url=model_url, model_name=model_name, model_key=model_key,
                    active_draft=active_draft, session_plans=session_plans,
                )
                if skill_read is None:
                    raise HTTPException(503, "Локальная модель не ответила. Запрос не обработан. Повторите запрос позже.")
                if resolution.get("document_id") is not None:
                    doc_action = {"type": "open_document", "document_id": resolution["document_id"]}
                    if doc_action not in skill_read["actions"]:
                        skill_read["actions"].append(doc_action)
                with connection(path, write=True) as db:
                    session, client = session_for(db, request)
                    return run_chat(
                        db, session, client, message=body.message, account=resolution.get("account") or body.account,
                        trace_id=body.trace_id, version=body.version, intent="archive",
                        read_result=skill_read, active_draft=active_draft, allow_llm_fallback=False,
                    )
            with connection(path, write=True) as db:
                session, client = session_for(db, request)
                return run_chat(
                    db, session, client, message=resolution["message"],
                    account=resolution.get("account") or body.account,
                    trace_id=body.trace_id, version=body.version, intent=resolution["intent"],
                    seed_context=resolution.get("seed_context"), active_draft=active_draft,
                    allow_llm_fallback=False,
                )
        intent = "archive" if list_limit is not None else (
            "continue" if matched_text_choice else chat.classify_message(
                model_url, body.message, pending_intent=pending_intent,
                **({"pending_purpose": True} if pending_purpose else {}),
                **({"pending_options": pending_options} if pending_options else {}),
                **({"history": session_history} if session_history else {}),
                **({"active_draft": active_draft} if active_draft else {}),
                model_name=model_name, model_key=model_key,
            )
        )
        if intent is None and chat.is_explanation_request(body.message):
            intent = "explain"
        if (
            pending_purpose and intent in {"free", "unknown", "archive"}
            and "?" not in body.message
            and not chat.re.search(
                rf"\b(?:{chat.EXPENSE}|{chat.REPEAT}|баланс|остаток|прогноз|покажи|найди|отмен\w*|нет)\b",
                body.message.casefold(),
            )
        ):
            intent = "continue"
        continuing_trace = body.trace_id is not None and (
            intent in {"continue", "explain", "payment_status"}
            or matched_text_choice
            or chat.is_context_reply(body.message, pending_intent, pending_context)
        )
        if (
            intent == "unknown" and model_url and not continuing_trace
            and not chat.is_explicit_context_reference(body.message, intent)
        ):
            intent = "free"
        read_result = None
        if intent == "off_topic":
            read_result = assistant_skill.policy_refusal("off_topic", intent="off_topic")
            continuing_trace = False
        elif list_limit is None and intent in {"free", "archive"} and not continuing_trace:
            read_result = chat_read.respond(
                path, existing_session["client_id"] if existing_session else client_id,
                body.message, session_history, intent=intent, account=body.account,
                url=model_url, model_name=model_name, model_key=model_key,
                active_draft=active_draft, session_plans=session_plans,
            )
            if read_result is None:
                intent = None
        reasoning_plan = None
        if intent not in {None, "free", "archive"} and (session_history or active_draft) and not continuing_trace and (
            intent in {"context_recall", "context_modify"}
            or chat.is_explicit_context_reference(body.message, intent)
        ):
            reasoning_plan = chat.reason_over_context(
                model_url, body.message, session_history,
                intent_hint=intent,
                **({"active_draft": active_draft} if active_draft else {}),
                model_name=model_name, model_key=model_key,
            )
        target_client = existing_session["client_id"] if existing_session else client_id
        with connection(path, write=True) as db:
            session, client = session_for(
                db, request, response if body.client_id is None and existing_session is None else None,
            )
            if body.client_id is not None and client != body.client_id:
                raise HTTPException(409, "Демо-профиль изменился. Обновите страницу")
            if intent is None:
                trace_id = str(uuid4())
                message = "Локальная модель не ответила. Запрос не обработан. Повторите запрос позже."
                now = time()
                facts = [{"event": "intent.model_unavailable"}]
                db.execute(
                    "INSERT INTO chat_traces(id, session, created_at, expires_at, facts) VALUES (?, ?, ?, ?, ?)",
                    (trace_id, session, now, now + TRACE_LIFETIME, encode(facts)),
                )
                payments.audit(db, trace_id, "chat.result", summary=message)
            else:
                outcome = run_chat(
                    db, session, client, message=body.message, account=body.account,
                    trace_id=body.trace_id if continuing_trace else None,
                    version=body.version, intent=intent, reasoning_plan=reasoning_plan,
                    read_result=read_result, list_limit=list_limit,
                    active_draft=active_draft, allow_llm_fallback=bool(model_url),
                )
                if "_fallback" not in outcome:
                    return outcome
                fallback = outcome["_fallback"]
        if intent is None:
            raise HTTPException(503, message)

        fallback_message = body.message
        fallback_intent = intent
        fallback_seed = None
        fallback_read = None
        if fallback == "history_match":
            with connection(path) as ro_db, bank_gateway.use_gateway(gateway):
                matched = chat.resolve_history_document_with_llm(
                    model_url, ro_db, target_client, body.message, model_name=model_name, model_key=model_key,
                )
            if matched is not None:
                doc = matched["document"]
                recipient_token = doc.get("unp") or doc.get("name") or ""
                parts = [f"Повтори платёж {recipient_token}"]
                if matched["amount_cents"] is not None:
                    parts.append(f"на {chat._cents_to_cmd(matched['amount_cents'])} BYN")
                fallback_message = ", ".join(parts)
                if matched["purpose"]:
                    fallback_message += f", назначение: {matched['purpose']}"
                fallback_intent = "history"
                fallback_seed = {"_seeded": True, "selected_document": doc["document_id"]}
            else:
                fallback = "archive"
        if fallback in {"archive", "free"}:
            fallback_read = chat_read.respond(
                path, target_client, body.message, session_history, intent=fallback,
                account=body.account, url=model_url, model_name=model_name, model_key=model_key,
                active_draft=active_draft, session_plans=session_plans,
            )
            if fallback_read is not None:
                fallback_intent = fallback

        with connection(path, write=True) as db:
            session, client = session_for(db, request)
            return run_chat(
                db, session, client, message=fallback_message, account=body.account,
                intent=fallback_intent,
                reasoning_plan=reasoning_plan if fallback_seed is None and fallback_read is None else None,
                read_result=fallback_read, active_draft=active_draft, seed_context=fallback_seed,
                allow_llm_fallback=False,
            )

    @app.post("/api/speech/transcribe")
    async def transcribe_speech(request: Request):
        with connection(path) as db:
            session_for(db, request)
        ctype = (request.headers.get("content-type") or "").casefold()
        if "application/json" in ctype:
            try:
                raw_json = await request.json()
            except ValueError as exc:
                raise HTTPException(422, "Некорректный JSON с аудиозаписью") from exc
            body = SpeechJsonInput.model_validate(raw_json)
            try:
                payload = base64.b64decode(body.audio_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise HTTPException(422, "Некорректные данные аудиозаписи") from exc
            filename, file_ctype = body.filename, body.content_type
        else:
            form = await request.form()
            uploaded = form.get("file")
            if uploaded is None or not hasattr(uploaded, "read"):
                raise HTTPException(422, "Передайте аудиофайл в поле file")
            payload = await uploaded.read()
            filename = getattr(uploaded, "filename", None) or "voice.webm"
            file_ctype = getattr(uploaded, "content_type", None) or "audio/webm"
        try:
            return await asyncio.to_thread(
                speech.transcribe_audio,
                whisper_base,
                payload,
                filename=filename,
                content_type=file_ctype,
                language=whisper_language,
            )
        except speech.SpeechUnavailableError as exc:
            raise HTTPException(exc.status, exc.detail) from exc

    @app.post("/api/chat/choices")
    def post_choice(body: ChoiceInput, request: Request):
        skill_ctx = None
        session_history = []
        session_plans = {}
        active_draft = None
        client_for_skill = None
        with connection(path) as db:
            session, client = session_for(db, request)
            previous = trace_row(db, session, body.trace_id)
            if previous["version"] == body.version and previous["expires_at"] > time() and previous["context"]:
                parsed = json.loads(previous["context"])
                if parsed.get("skill_resume") == "chat_read":
                    skill_ctx = parsed
                    client_for_skill = client
                    session_history = session_chat_history(db, session, client)
                    session_plans = {
                        row["account"]: json.loads(row["events"])
                        for row in db.execute("SELECT account, events FROM forecast_plans WHERE session=?", (session,))
                    }
                    active_draft = active_session_draft(db, session, client)
        if skill_ctx is not None:
            resolution = assistant_skill.resolve_skill_choice(skill_ctx, body.choice)
            if resolution.get("invalid"):
                invalid_reply = chat._result(
                    "clarification", "Этот вариант недоступен. Выберите значение из списка.",
                    context=skill_ctx, facts=[{"event": "clarification.invalid_choice"}],
                    **chat._choice_payload(skill_ctx),
                )
                with connection(path, write=True) as db:
                    session, client = session_for(db, request)
                    return run_chat(
                        db, session, client, trace_id=body.trace_id, version=body.version,
                        read_result=invalid_reply, intent="archive", allow_llm_fallback=False,
                    )
            if resolution["mode"] == "chat_read":
                skill_read = chat_read.respond(
                    path, client_for_skill, resolution["message"], session_history,
                    intent="archive", account=resolution.get("account"),
                    url=model_url, model_name=model_name, model_key=model_key,
                    active_draft=active_draft, session_plans=session_plans,
                )
                if skill_read is None:
                    raise HTTPException(503, "Локальная модель не ответила. Запрос не обработан. Повторите запрос позже.")
                if resolution.get("document_id") is not None:
                    doc_action = {"type": "open_document", "document_id": resolution["document_id"]}
                    if doc_action not in skill_read["actions"]:
                        skill_read["actions"].append(doc_action)
                with connection(path, write=True) as db:
                    session, client = session_for(db, request)
                    return run_chat(
                        db, session, client, message=resolution["message"], account=resolution.get("account"),
                        trace_id=body.trace_id, version=body.version, intent="archive",
                        read_result=skill_read, active_draft=active_draft, allow_llm_fallback=False,
                    )
            with connection(path, write=True) as db:
                session, client = session_for(db, request)
                return run_chat(
                    db, session, client, message=resolution["message"], account=resolution.get("account"),
                    trace_id=body.trace_id, version=body.version, intent=resolution["intent"],
                    seed_context=resolution.get("seed_context"), active_draft=active_draft,
                    allow_llm_fallback=False,
                )
        with connection(path, write=True) as db:
            session, client = session_for(db, request)
            draft = active_session_draft(db, session, client)
            return run_chat(db, session, client, trace_id=body.trace_id,
                            version=body.version, choice=body.choice, active_draft=draft)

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
        with bank_gateway.use_gateway(gateway):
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

    mock_routes = bank_gateway.mock_bank_routes(
        actor, open_db=lambda **args: connection(path, **args), session_client=bank_client, token=bank_token,
    )
    app.include_router(mock_routes)
    gateway = bank_gateway.BankGateway(mock_routes, failure=os.environ.get("VADAROD_DEMO_BANK_FAILURE", ""))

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
