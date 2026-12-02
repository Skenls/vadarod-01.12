"""Private in-process HTTP transport for the same mock routes exposed by the facade."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import secrets
from sqlite3 import Connection
from threading import Lock
from typing import Annotated, NotRequired, TypedDict
from urllib.parse import quote
from uuid import UUID

import httpx2
from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from . import bank


class Profile(TypedDict):
    id: int
    name: str
    unp: str | None
    accounts: list[str]


class Balance(TypedDict):
    accountNumber: str
    clientId: int
    currency: dict[str, str]
    balance: str


class Counterparty(TypedDict):
    counterparty_id: str
    name: str
    unp: str
    account: str
    bic: str
    bank: NotRequired[str | None]


class Document(TypedDict):
    id: int
    status: dict
    attributes: list[dict]


class BankPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attributes: list[dict[str, str | None]]
    isFavorite: bool | None = None


async def validation_error(request, exc):
    return JSONResponse({"detail": "Неверный формат запроса"}, status_code=422)


async def bank_error(request, exc):
    message = exc.message if exc.status < 500 else "Локальный банк временно недоступен"
    return JSONResponse({"code": exc.code, "detail": message}, status_code=exc.status)


def create_body(actor: int) -> dict:
    return {"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT", "customerCreatorId": actor}


def mock_bank_routes(actor, *, open_db=None, session_client=None, token=None):
    router = APIRouter(prefix="/api/v1")

    async def perform(request, operation, call, *args, client_id=None, write=False, **kwargs):
        transaction = request.scope.get("bank_transaction")
        if transaction is not None:
            db, client = transaction
            if client_id not in {None, client}:
                raise HTTPException(404, "Ресурс не найден")
            if request.scope["bank_demo_failure"](operation):
                raise bank.BankError(500, "DEMO_BANK_FAILURE", "Учебный сбой банковского API.")
            return call(db, client, *args, **kwargs)

        def public_call():
            if open_db is None:
                raise HTTPException(403, "Внутренний вызов банка")
            if write and (not token or not secrets.compare_digest(
                request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()
            )):
                raise HTTPException(403, "Внутренний вызов банка")
            with open_db(write=write) as db:
                client = client_id if write else session_client(db, request, client_id)
                return call(db, client, *args, **kwargs)

        return await run_in_threadpool(public_call)

    @router.get("/clients/{id}")
    async def read_profile(id: int, request: Request, x_request_id: Annotated[UUID, Header()]):
        return await perform(request, "profile", bank.profile, client_id=id)

    @router.get("/accounts/{account_number}/balance")
    async def read_balance(account_number: str, request: Request, x_request_id: Annotated[UUID, Header()]):
        return await perform(request, "balance", bank.balance, account_number)

    @router.get("/clients/{id}/counterparties")
    async def read_counterparties(
        id: int, request: Request, x_request_id: Annotated[UUID, Header()],
        name: str | None = None, unp: str | None = None,
    ):
        return await perform(request, "counterparties", bank.counterparties, client_id=id, name=name, unp=unp)

    @router.get("/clients/{id}/documents")
    async def read_documents(
        id: int, request: Request, x_request_id: Annotated[UUID, Header()],
        doc_type: Annotated[str | None, Query(alias="docType")] = None,
        status_id: Annotated[int | None, Query(alias="statusId")] = None,
        date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
        date_to: Annotated[date | None, Query(alias="dateTo")] = None,
        is_favorite: Annotated[bool | None, Query(alias="isFavorite")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    ):
        return await perform(
            request, "documents", bank.documents, client_id=id, doc_type=doc_type, status_id=status_id,
            date_from=date_from.isoformat() if date_from else None,
            date_to=date_to.isoformat() if date_to else None,
            is_favorite=is_favorite, limit=limit, offset=offset,
        )

    @router.get("/clients/{id}/documents/{document_id}")
    async def read_document(id: int, document_id: int, request: Request, x_request_id: Annotated[UUID, Header()]):
        return await perform(request, "document", bank.document, document_id, client_id=id)

    @router.post("/clients/{id}/documents", status_code=201)
    async def create_document(
        id: int, body: dict, request: Request, response: Response,
        x_request_id: Annotated[UUID, Header()],
        x_idempotency_key: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        def create(db, client):
            if body != create_body(actor):
                raise HTTPException(422, "Проверьте метаданные симулятора")
            return bank.create(db, client, body, str(x_idempotency_key), authorization_id=str(x_authorization_id))

        result = await perform(request, "create", create, client_id=id, write=True)
        response.headers["Location"] = f"/api/v1/clients/{id}/documents/{result['id']}"
        return result

    @router.patch("/clients/{id}/documents/{document_id}")
    async def patch_document(
        id: int, document_id: int, body: BankPatch, request: Request,
        x_request_id: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        return await perform(
            request, "patch", bank.patch, document_id, body.attributes, client_id=id, write=True,
            authorization_id=str(x_authorization_id), is_favorite=body.isFavorite,
        )

    @router.post("/clients/{id}/documents/{document_id}/sign")
    async def sign_document(
        id: int, document_id: int, body: dict, request: Request,
        x_request_id: Annotated[UUID, Header()],
        x_idempotency_key: Annotated[UUID, Header()],
        x_authorization_id: Annotated[UUID, Header()],
    ):
        return await perform(
            request, "sign", bank.sign, document_id, body, str(x_idempotency_key), client_id=id, write=True,
            authorization_id=str(x_authorization_id),
        )

    return router


class GatewayError(bank.BankError):
    def __init__(self, status, code, message, request_id):
        super().__init__(status, code, message)
        self.request_id = request_id


class BankGateway:
    """Use the mock contract within the caller's SQLite transaction."""

    def __init__(self, router=None, *, failure=""):
        self._app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        self._app.add_exception_handler(bank.BankError, bank_error)
        self._app.add_exception_handler(RequestValidationError, validation_error)
        self._app.include_router(router if router is not None else mock_bank_routes(1001))
        self._failure = failure
        self._failure_lock = Lock()

    def _fail_once(self, operation):
        with self._failure_lock:
            if self._failure == operation:
                self._failure = ""
                return True
            return False

    def _request(
        self, db: Connection, client: int, method: str, path: str, *,
        request_id: str, headers: dict | None = None, params: dict | None = None, body: dict | None = None,
    ) -> tuple[int, dict | list]:
        async def dispatch(scope, receive, send):
            scoped = {**scope, "bank_transaction": (db, client), "bank_demo_failure": self._fail_once}
            await self._app(scoped, receive, send)

        async def send():
            transport = httpx2.ASGITransport(app=dispatch)
            async with httpx2.AsyncClient(transport=transport, base_url="http://bank.local", trust_env=False) as http:
                return await http.request(
                    method, f"/api/v1/{path}", json=body, params=params,
                    headers={**(headers or {}), "X-Request-ID": request_id},
                )

        response = asyncio.run(send())
        payload = response.json()
        if response.is_error:
            raise GatewayError(
                response.status_code, payload.get("code", "BANK_HTTP_ERROR"), payload.get("detail", ""),
                request_id,
            )
        return response.status_code, payload

    def profile(self, db: Connection, client: int, *, request_id: str) -> Profile:
        return self._request(db, client, "GET", f"clients/{client}", request_id=request_id)[1]

    def balance(self, db: Connection, client: int, account: str, *, request_id: str) -> Balance:
        return self._request(db, client, "GET", f"accounts/{quote(account, safe='')}/balance",
                             request_id=request_id)[1]

    def counterparties(self, db: Connection, client: int, *, request_id: str, name=None, unp=None) -> list[Counterparty]:
        params = {key: value for key, value in (("name", name), ("unp", unp)) if value is not None}
        return self._request(db, client, "GET", f"clients/{client}/counterparties",
                             request_id=request_id, params=params)[1]

    def documents(
        self, db: Connection, client: int, *, request_id: str, doc_type=None, status_id=None,
        date_from=None, date_to=None, is_favorite=None, limit=20, offset=0,
    ) -> list[Document]:
        params = {key: value for key, value in (
            ("docType", doc_type), ("statusId", status_id), ("dateFrom", date_from), ("dateTo", date_to),
            ("isFavorite", is_favorite), ("limit", limit), ("offset", offset),
        ) if value is not None}
        return self._request(db, client, "GET", f"clients/{client}/documents",
                             request_id=request_id, params=params)[1]

    def document(self, db: Connection, client: int, document: int, *, request_id: str) -> Document:
        return self._request(db, client, "GET", f"clients/{client}/documents/{document}",
                             request_id=request_id)[1]

    def create(self, db: Connection, client: int, actor: int, key: str, approval: str, *,
               request_id: str) -> tuple[int, Document]:
        return self._request(db, client, "POST", f"clients/{client}/documents", request_id=request_id,
                             headers={"X-Idempotency-Key": key, "X-Authorization-ID": approval},
                             body=create_body(actor))

    def patch(self, db: Connection, client: int, document: int, attributes: list[dict], approval: str, *,
              request_id: str) -> tuple[int, Document]:
        return self._request(db, client, "PATCH", f"clients/{client}/documents/{document}", request_id=request_id,
                             headers={"X-Authorization-ID": approval}, body={"attributes": attributes})

    def sign(self, db: Connection, client: int, document: int, body: dict, key: str, approval: str, *,
             request_id: str) -> tuple[int, Document]:
        return self._request(db, client, "POST", f"clients/{client}/documents/{document}/sign", request_id=request_id,
                             headers={"X-Idempotency-Key": key, "X-Authorization-ID": approval}, body=body)


_ACTIVE_GATEWAY: ContextVar[BankGateway | None] = ContextVar("active_bank_gateway", default=None)
_DEFAULT_GATEWAY = BankGateway()


@contextmanager
def use_gateway(gateway: BankGateway):
    token = _ACTIVE_GATEWAY.set(gateway)
    try:
        yield
    finally:
        _ACTIVE_GATEWAY.reset(token)


def active_gateway() -> BankGateway:
    return _ACTIVE_GATEWAY.get() or _DEFAULT_GATEWAY
