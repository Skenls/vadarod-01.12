import base64
from datetime import date, datetime
from decimal import Decimal
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
from time import time
from uuid import uuid4

from fastapi import HTTPException

from . import bank, bank_gateway
from .storage import connection, encode

PENDING = {"awaiting_confirmation", "awaiting_code"}
APPROVED = {"confirmed", "created", "filled", "awaiting_second_signature", "accepted", "executed", "declined"}
BANK_STATUS = {"awaiting_second_signature": 17015, "accepted": 17020, "executed": 17041}


def audit(db, trace_id, event, version=1, **result):
    db.execute(
        "INSERT INTO demo_events(trace_id, at, event, version, result) VALUES (?, ?, ?, ?, ?)",
        (trace_id, time(), event, version, encode(result)),
    )


def get_draft(db, session, draft_id):
    row = db.execute(
        "SELECT * FROM payment_drafts WHERE id=? AND session=?", (draft_id, session)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Карточка не найдена")
    return row


def draft_stage(row):
    stage = row["stage"]
    if stage in PENDING and row["expires_at"] <= time():
        return "expired"
    if stage == "awaiting_code" and (
        (row["otp_expires_at"] or 0) <= time() or row["otp_attempts"] >= 5
    ):
        return "awaiting_confirmation"
    return stage


def public_draft(db, row):
    stage = draft_stage(row)
    actions = {
        "awaiting_confirmation": ["request_signature", "cancel"],
        "awaiting_code": ["confirm", "cancel"],
        "confirmed": ["resume_confirmation"],
        "created": ["resume_confirmation"],
        "filled": ["resume_confirmation"],
    }.get(stage, [])
    if row["otp_attempts"] >= 5 and stage in PENDING:
        actions = ["cancel"]
    status = status_summary(db, row) if stage in BANK_STATUS or stage == "declined" else None
    return {
        "id": row["id"], "version": row["version"], "trace_id": row["trace_id"],
        "stage": stage, "expires_at": row["expires_at"], "simulation": True,
        "bank_status": BANK_STATUS.get(stage),
        "business_description": status["business_description"] if status else None,
        "payment_status": status,
        "document_id": row["document_id"], "payment": json.loads(row["snapshot"]),
        "actions": actions,
    }


def status_summary(db, row):
    stage = draft_stage(row)
    source, message = {
        "awaiting_second_signature": ("mock_sign", "Банк ожидает вторую подпись. Источник — ответ симулятора подписания."),
        "accepted": ("mock_sign", "Платёж принят банком, исполнение ещё не подтверждено. "
                     "Источник — ответ симулятора подписания. Маршрут межбанковского платежа проходит "
                     "через СДБО, АБС плательщика, BISS и банк получателя. В лекции приведён ориентир "
                     "от 5–10 минут до 2–3 банковских дней. Комплаенс, ручной разбор и запрос документов "
                     "могут задержать прохождение. Проверьте это же поручение позже в «Документах». "
                     "Данных о зачислении получателю нет."),
        "executed": ("payer_document", "Платёж исполнен в симуляции на стороне плательщика. "
                     "Источник — статус поручения плательщика. Данных о зачислении получателю нет. "
                     "Получатель может проверить свою выписку. Если деньги ещё не видны, "
                     "банки могут провести сверку по поручению."),
        "declined": ("payer_document", "Платёж отклонён. Источник — статус поручения плательщика."),
        "awaiting_confirmation": ("draft", "Карточка ожидает подтверждения. Отправки в банк ещё не было."),
        "awaiting_code": ("draft", "Карточка ожидает ввода учебного кода. Отправки в банк ещё не было."),
        "cancelled": ("draft", "Карточка отменена. Отправки в банк не было."),
        "expired": ("draft", "Срок карточки истёк. Отправки в банк не было."),
        "stale": ("draft", "Обработка остановлена. Проверьте карточку и подготовьте новую."),
    }.get(stage, ("draft", "Подтверждение получено. Статус банка пока неизвестен. Проверьте эту же карточку."))
    business_description = None
    next_step = None
    if stage == "declined":
        status = bank.document(db, row["client_id"], row["document_id"])["status"]
        business_description = status.get("businessDescription")
        next_step = ("Откройте поручение в «Документах». Сверьте реквизиты с получателем "
                     "перед подготовкой нового платежа.")
        reason = business_description or "Причина в поручении не указана."
        message = f"{message} {reason} Резерв снят, списания по поручению не было. {next_step}"
    return {
        "document_id": row["document_id"], "stage": stage, "bank_status": BANK_STATUS.get(stage),
        "source": source, "beneficiary_credit": "unknown", "message": message,
        "business_description": business_description, "next_step": next_step,
    }


def check_version(row, version):
    if row["version"] != version:
        raise HTTPException(409, "Версия карточки изменилась")


def require_pending(row):
    if draft_stage(row) not in PENDING:
        raise HTTPException(409, "Карточка больше не ожидает подтверждения")


def cancel_draft(db, row):
    if row["stage"] != "cancelled":
        require_pending(row)
        db.execute(
            """UPDATE payment_drafts SET stage='cancelled', otp_digest=NULL, otp_expires_at=NULL,
               otp_duplicate_document_id=NULL WHERE id=?""",
            (row["id"],),
        )
        audit(db, row["trace_id"], "draft.cancelled", row["version"])
    return get_draft(db, row["session"], row["id"])


def otp_digest(secret, draft_id, version, value):
    return hmac.digest(secret, f"{draft_id}:{version}:{value}".encode(), hashlib.sha256).hex()


def issue_challenge(db, row, secret, *, acknowledged_document_id=None):
    require_pending(row)
    snapshot = json.loads(row["snapshot"])
    bank.validate_payment_fields(snapshot)
    if row["otp_attempts"] >= 5:
        raise HTTPException(429, "Лимит попыток исчерпан. Подготовьте новую карточку")
    if row["otp_expires_at"] and row["otp_expires_at"] > time():
        raise HTTPException(409, "Код уже выдан. Дождитесь окончания срока действия")
    duplicate = bank.recent_matching_payment(db, row["client_id"], snapshot, datetime.now(bank.MINSK).date())
    duplicate_id = duplicate["document_id"] if duplicate else None
    if duplicate is not None and duplicate_id != acknowledged_document_id:
        audit(db, row["trace_id"], "payment.duplicate_warning", row["version"],
              document_id=duplicate_id, status_id=duplicate["status_id"])
        return {"duplicate": duplicate, "simulation": True}
    value = f"{secrets.randbelow(10_000):04}"
    expires_at = min(time() + 120, row["expires_at"])
    db.execute(
        """UPDATE payment_drafts SET stage='awaiting_code', otp_digest=?, otp_expires_at=?,
           otp_duplicate_document_id=?
           WHERE id=?""",
        (otp_digest(secret, row["id"], row["version"], value), expires_at, duplicate_id, row["id"]),
    )
    if duplicate is not None:
        audit(db, row["trace_id"], "payment.duplicate_acknowledged", row["version"], document_id=duplicate_id)
    audit(db, row["trace_id"], "signature.requested", row["version"])
    return {"code": value, "expires_at": expires_at, "simulation": True}


def matches_recipient(recipient, snapshot):
    return (
        recipient["unp"], recipient["account"], recipient["bic"],
        recipient["name"], recipient.get("bank"),
    ) == (
        snapshot["recipient_unp"], snapshot["recipient_account"], snapshot["recipient_bic"],
        snapshot["recipient_name"], snapshot.get("recipient_bank_name"),
    )


def read_bank(db, row, operation, *args, **kwargs):
    request_id = str(uuid4())
    details = {"request_id": request_id, "operation": operation}
    if row["document_id"] is not None:
        details["document_id"] = row["document_id"]
    audit(db, row["trace_id"], "bank.call", row["version"], **details)
    read = getattr(bank_gateway.active_gateway(), operation)
    try:
        result = read(db, row["client_id"], *args, request_id=request_id, **kwargs)
    except bank.BankError as exc:
        audit(db, row["trace_id"], "bank.result", row["version"], status=exc.status, code=exc.code, **details)
        raise
    audit(db, row["trace_id"], "bank.result", row["version"], status=200, **details)
    return result


def snapshot_current(db, row, snapshot):
    client_id = row["client_id"]
    balance = read_bank(db, row, "balance", snapshot["account"])
    amount = int(Decimal(balance["balance"]) * 100)
    _, revision = bank.account_state(db, client_id, snapshot["account"])
    directory = read_bank(db, row, "counterparties", unp=snapshot["recipient_unp"])
    matches = [
        item for item in directory
        if matches_recipient(item, snapshot)
        and (snapshot.get("recipient_id") is None or str(item["counterparty_id"]) == str(snapshot["recipient_id"]))
    ]
    return (
        revision == snapshot["balance_revision"]
        and amount == snapshot["balance_cents"]
        and amount - snapshot["amount_cents"] >= snapshot["reserve_cents"]
        and len(matches) == 1
    )


def approve(db, row, secret, code):
    """Return a displayable error after committing failed attempts or a stale snapshot."""
    if row["stage"] in APPROVED:
        return None
    require_pending(row)
    if code is None:
        return 422, "Введите учебный код"
    if row["otp_attempts"] >= 5:
        return 429, "Лимит попыток исчерпан. Подготовьте новую карточку"
    if not row["otp_expires_at"] or row["otp_expires_at"] <= time():
        return 409, "Срок учебного кода истёк. Запросите новый"
    if not hmac.compare_digest(row["otp_digest"], otp_digest(secret, row["id"], row["version"], code)):
        db.execute("UPDATE payment_drafts SET otp_attempts=otp_attempts+1 WHERE id=?", (row["id"],))
        audit(db, row["trace_id"], "confirm.rejected", row["version"], reason="invalid_code")
        return 422, "Учебный код неверен"

    snapshot = json.loads(row["snapshot"])
    today = datetime.now(bank.MINSK).date()
    duplicate = bank.recent_matching_payment(db, row["client_id"], snapshot, today)
    if duplicate is not None and duplicate["document_id"] != row["otp_duplicate_document_id"]:
        db.execute(
            """UPDATE payment_drafts SET stage='awaiting_confirmation', otp_digest=NULL, otp_expires_at=NULL,
               otp_duplicate_document_id=NULL WHERE id=?""",
            (row["id"],),
        )
        audit(db, row["trace_id"], "confirm.rejected", row["version"], reason="duplicate_changed",
              document_id=duplicate["document_id"])
        return 409, "Появилось похожее поручение. Сверьте его перед запросом нового учебного кода."
    try:
        current = snapshot_current(db, row, snapshot)
    except bank.BankError as exc:
        if exc.status >= 500:
            return 503, "Проверка банка недоступна. Повторите подтверждение"
        current = False
    if not current:
        db.execute(
            """UPDATE payment_drafts SET stage='stale', otp_digest=NULL, otp_expires_at=NULL,
               otp_duplicate_document_id=NULL WHERE id=?""",
            (row["id"],),
        )
        audit(db, row["trace_id"], "preview.stale", row["version"])
        return 409, "Реквизиты или доступный остаток изменились. Подготовьте новую карточку"

    create_key, sign_key = str(uuid4()), str(uuid4())
    assertion = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    bank.authorize(
        db, row["client_id"], row["id"], create_key=create_key, sign_key=sign_key,
        snapshot=snapshot, today=today, assertion=assertion,
    )
    db.execute(
        """UPDATE payment_drafts SET stage='confirmed', create_key=?, sign_key=?, assertion=?, confirmed_date=?,
           otp_digest=NULL, otp_expires_at=NULL, otp_duplicate_document_id=NULL WHERE id=?""",
        (create_key, sign_key, assertion, today.isoformat(), row["id"]),
    )
    audit(db, row["trace_id"], "confirm.recorded", row["version"])
    return None


def sign_body(row, actor):
    return {"signerId": actor, "signType": "OTP_SMS", "signature": row["assertion"]}


def advance(path: Path, session, draft_id, actor, *, delay):
    """Commit each bank step with its progress marker so a retry resumes at that step."""
    gateway = bank_gateway.active_gateway()
    for expected, operation, label in (
        ("confirmed", "create", "создание"),
        ("created", "patch", "заполнение"),
        ("filled", "sign", "подписание"),
    ):
        request_id = str(uuid4())
        try:
            with connection(path, write=True) as db:
                row = get_draft(db, session, draft_id)
                if row["stage"] != expected:
                    continue
                client = row["client_id"]
                trace, version = row["trace_id"], row["version"]
                document_id = row["document_id"]
                audit(db, trace, "bank.call", version, operation=operation,
                      request_id=request_id, document_id=document_id)
                if expected == "confirmed":
                    http_status, result = gateway.create(
                        db, client, actor, row["create_key"], draft_id, request_id=request_id
                    )
                    document_id = result["id"]
                    attributes = bank.payment_attributes(
                        json.loads(row["snapshot"]), document_id,
                        today=date.fromisoformat(row["confirmed_date"]),
                    )
                    db.execute(
                        "UPDATE payment_drafts SET stage='created', document_id=?, attributes=? WHERE id=?",
                        (document_id, encode(attributes), draft_id),
                    )
                elif expected == "created":
                    http_status, _ = gateway.patch(
                        db, client, document_id, json.loads(row["attributes"]), draft_id, request_id=request_id
                    )
                    db.execute("UPDATE payment_drafts SET stage='filled' WHERE id=?", (draft_id,))
                else:
                    http_status, signed = gateway.sign(
                        db, client, document_id, sign_body(row, actor), row["sign_key"], draft_id,
                        request_id=request_id,
                    )
                    status = signed["status"]["id"]
                    if status == BANK_STATUS["accepted"]:
                        stage, execute_at, event = "accepted", time() + delay, "sign.accepted"
                    elif status == BANK_STATUS["awaiting_second_signature"]:
                        stage, execute_at, event = "awaiting_second_signature", None, "sign.awaiting_second_signature"
                    else:
                        raise bank.BankError(502, "UNKNOWN_SIGN_STATUS", "Статус подписания неизвестен.")
                    db.execute(
                        "UPDATE payment_drafts SET stage=?, execute_at=?, assertion=NULL WHERE id=?",
                        (stage, execute_at, draft_id),
                    )
                    audit(db, trace, event, version, document_id=document_id, bank_status=status)
                audit(db, trace, "bank.result", version, operation=operation, status=http_status,
                      request_id=request_id, document_id=document_id)
        except (bank.BankError, OSError, sqlite3.Error) as exc:
            with connection(path, write=True) as db:
                row = get_draft(db, session, draft_id)
                if row["stage"] == expected:
                    status = getattr(exc, "status", 503)
                    details = {"request_id": request_id, "document_id": row["document_id"], "operation": operation}
                    audit(db, row["trace_id"], "bank.call", row["version"], **details)
                    audit(db, row["trace_id"], "bank.result", row["version"], status=status,
                          code=getattr(exc, "code", "BANK_UNAVAILABLE"), **details)
                    if status < 500:
                        db.execute("UPDATE payment_drafts SET stage='stale', assertion=NULL WHERE id=?", (draft_id,))
            raise HTTPException(
                503 if getattr(exc, "status", 503) >= 500 else 409,
                f"Банк не завершил этап «{label}». Проверьте состояние той же карточки.",
            ) from exc
    with connection(path) as db:
        return public_draft(db, get_draft(db, session, draft_id))


def settle_due(path: Path, *, declined=False):
    with connection(path, write=True) as db:
        rows = db.execute(
            "SELECT * FROM payment_drafts WHERE stage='accepted' AND execute_at<=? ORDER BY execute_at LIMIT 20",
            (time(),),
        ).fetchall()
        for row in rows:
            try:
                document = read_bank(db, row, "document", row["document_id"])
            except (bank.BankError, sqlite3.Error):
                db.execute("UPDATE payment_drafts SET execute_at=? WHERE id=?", (time() + 5, row["id"]))
                continue
            try:
                db.execute("SAVEPOINT settle_payment")
                if document["status"]["id"] == BANK_STATUS["accepted"]:
                    document = bank.settle(db, row["client_id"], row["document_id"], declined=declined)
                status = document["status"]
                if status["id"] == BANK_STATUS["executed"]:
                    stage = "executed"
                elif bank.is_declined(status):
                    stage = "declined"
                else:
                    raise bank.BankError(502, "UNKNOWN_SETTLEMENT_STATUS", "Статус исполнения неизвестен.")
                db.execute("UPDATE payment_drafts SET stage=?, execute_at=NULL WHERE id=?", (stage, row["id"]))
                audit(db, row["trace_id"], f"payment.{stage}", row["version"],
                      document_id=row["document_id"], bank_status=status["id"])
            except (bank.BankError, sqlite3.Error) as exc:
                db.execute("ROLLBACK TO settle_payment")
                db.execute("UPDATE payment_drafts SET execute_at=? WHERE id=?", (time() + 5, row["id"]))
                audit(db, row["trace_id"], "bank.result", row["version"], operation="settle",
                      status=getattr(exc, "status", 503), code=getattr(exc, "code", "SETTLEMENT_FAILED"),
                      document_id=row["document_id"])
            finally:
                db.execute("RELEASE settle_payment")
