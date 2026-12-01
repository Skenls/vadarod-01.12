import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
from time import time
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import bank, chat, payments
from .storage import connection, encode, initialize

COOKIE = "vadarod_demo"
SESSION_LIFETIME = 8 * 60 * 60
TRACE_LIFETIME = 10 * 60
LOG = logging.getLogger(__name__)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatInput(Input):
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    account: Annotated[str, Field(max_length=32)] | None = None
    trace_id: UUID | None = None
    version: Annotated[int, Field(ge=1)] | None = None


class ChoiceInput(Input):
    trace_id: UUID
    version: Annotated[int, Field(ge=1)]
    choice: Annotated[str, Field(min_length=1, max_length=80)]


class BankPatch(Input):
    attributes: list[dict[str, str | None]]
    isFavorite: bool | None = None


class VersionInput(Input):
    version: Annotated[int, Field(ge=1)]


class ConfirmInput(VersionInput):
    code: Annotated[str, Field(pattern=r"^[0-9]{4}$")] | None = None


def trace_row(db, session, trace_id=None):
    if trace_id is None:
        row = db.execute(
            "SELECT * FROM chat_traces WHERE session=? ORDER BY rowid DESC LIMIT 1", (session,)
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
        "SELECT at, event, version, result FROM demo_events WHERE trace_id=? ORDER BY id", (row["id"],)
    )
    return {
        "trace_id": row["id"],
        "facts": json.loads(row["facts"]),
        "events": [
            {"at": event["at"], "event": event["event"], "version": event["version"],
             **json.loads(event["result"])}
            for event in events
        ],
    }


def create_app(path: Path | None = None, *, settle_delay=2.0):
    path = Path(path or os.environ.get("VADAROD_DB", ".var/demo.sqlite3"))
    client_id = int(os.environ.get("VADAROD_CLIENT_ID", "2000000020"))
    actor = int(os.environ.get("VADAROD_ACTOR_ID", "1001"))
    model_url = os.environ.get("VADAROD_MODEL_URL")
    bank_token = os.environ.get("VADAROD_INTERNAL_BANK_TOKEN")
    otp_secret = secrets.token_bytes(32)

    async def settlement():
        while True:
            await asyncio.sleep(0.25)
            try:
                await asyncio.to_thread(payments.settle_due, path)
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

    app = FastAPI(title="Платёж с проверкой · Симуляция", lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def protect_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        same_origin = f"{request.url.scheme}://{request.headers.get('host')}"
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin not in {None, same_origin}:
            return JSONResponse({"detail": "Источник запроса не разрешён"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Неверный формат запроса"}, status_code=422)

    @app.exception_handler(bank.BankError)
    async def bank_error(request, exc):
        message = exc.message if exc.status < 500 else "Локальный банк временно недоступен"
        return JSONResponse({"code": exc.code, "detail": message}, status_code=exc.status)

    def session_for(db, request, response=None):
        token = request.cookies.get(COOKIE, "")
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        row = db.execute(
            "SELECT * FROM demo_sessions WHERE token_hash=? AND expires_at>?", (token_hash, time())
        ).fetchone()
        if row:
            return row["token_hash"], row["client_id"]
        if response is None:
            raise HTTPException(401, "Откройте сессию чата")
        try:
            bank.profile(db, client_id)
        except bank.BankError as exc:
            if exc.status == 404:
                raise HTTPException(503, "Загрузите локальный банковский архив") from exc
            raise
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        db.execute("INSERT INTO demo_sessions VALUES (?, ?, ?)", (token_hash, client_id, time() + SESSION_LIFETIME))
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=SESSION_LIFETIME)
        return token_hash, client_id

    @app.get("/healthz")
    def health():
        with connection(path) as db:
            db.execute("SELECT COUNT(*) FROM demo_sessions").fetchone()
        return {"status": "ok", "simulation": True}

    def run_chat(db, session, client, *, message="", account=None, trace_id=None, version=None, choice=None):
        if message and chat.is_explanation(message):
            try:
                previous = explanation(db, trace_row(db, session, trace_id))
            except HTTPException as exc:
                if trace_id is not None or exc.status_code != 404:
                    raise
                return {"trace_id": None, "state": "no_trace", "message": "Сначала задайте вопрос",
                        "data": {}, "actions": []}
            return {"trace_id": previous["trace_id"], "state": "explanation",
                    "message": "Расчёт и проверка по сохранённым данным",
                    "data": previous, "actions": []}
        previous = trace_row(db, session, trace_id) if trace_id else None
        context = None
        if previous is not None:
            if previous["version"] != version or previous["expires_at"] <= time() or not previous["context"]:
                raise HTTPException(409, "Уточнение больше не действует. Начните новый запрос")
            context = json.loads(previous["context"])
        current_id = previous["id"] if previous else str(uuid4())
        step = previous["version"] + 1 if previous else 1
        try:
            result = chat.handle_chat(
                db, client, message, account=account, context=context, choice=choice, model_url=model_url,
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
            draft = payments.public_draft(payments.get_draft(db, session, draft_id))
            result.setdefault("data", {})["draft"] = draft
        return {**result, "trace_id": current_id, "version": step, "simulation": True}

    @app.post("/api/chat")
    def post_chat(body: ChatInput, request: Request, response: Response):
        if not body.message.strip():
            raise HTTPException(422, "Введите сообщение")
        with connection(path, write=True) as db:
            session, client = session_for(db, request, response)
            return run_chat(db, session, client, message=body.message, account=body.account,
                            trace_id=body.trace_id, version=body.version)

    @app.post("/api/chat/choices")
    def post_choice(body: ChoiceInput, request: Request):
        with connection(path, write=True) as db:
            session, client = session_for(db, request)
            return run_chat(db, session, client, trace_id=body.trace_id,
                            version=body.version, choice=body.choice)

    @app.get("/api/traces/{trace_id}")
    def get_trace(trace_id: UUID, request: Request):
        with connection(path) as db:
            session, _ = session_for(db, request)
            return explanation(db, trace_row(db, session, trace_id))

    @app.get("/api/drafts/{draft_id}")
    def read_draft(draft_id: UUID, request: Request):
        with connection(path) as db:
            session, _ = session_for(db, request)
            return payments.public_draft(payments.get_draft(db, session, str(draft_id)))

    @app.post("/api/drafts/{draft_id}/signature-challenge")
    def challenge(draft_id: UUID, body: VersionInput, request: Request):
        with connection(path, write=True) as db:
            session, _ = session_for(db, request)
            row = payments.get_draft(db, session, str(draft_id))
            payments.check_version(row, body.version)
            return payments.issue_challenge(db, row, otp_secret)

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
            if row["stage"] != "cancelled":
                payments.require_pending(row)
                db.execute(
                    "UPDATE payment_drafts SET stage='cancelled', otp_digest=NULL, otp_expires_at=NULL WHERE id=?",
                    (str(draft_id),),
                )
                payments.audit(db, row["trace_id"], "draft.cancelled", row["version"])
            return payments.public_draft(payments.get_draft(db, session, str(draft_id)))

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
        date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
        date_to: Annotated[date | None, Query(alias="dateTo")] = None,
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

    @app.get("/api/documents/{document_id}")
    def source_document(document_id: int, request: Request):
        with connection(path) as db:
            return bank.document(db, bank_client(db, request), document_id)

    return app
