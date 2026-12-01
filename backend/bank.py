"""Transactional banking simulator. Call write operations inside BEGIN IMMEDIATE."""

import base64
import binascii
import hashlib
import hmac
import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from unicodedata import normalize
from uuid import UUID
from zoneinfo import ZoneInfo


MINSK = ZoneInfo("Europe/Minsk")
ACCOUNT = "COMMON_COLUMNS_CUSTOMER_ACCOUNT"
RECIPIENT_ACCOUNT = "COMMON_COLUMNS_CONTRAGENT_ACCOUNT"
AMOUNT = "COMMON_COLUMNS_AMOUNT"
DOC_DATE = "COMMON_COLUMNS_DOC_DATE"
RECEIVED = "COMMON_COLUMNS_DATE_RECEIVED"
EXECUTED = "COMMON_COLUMNS_DATE_EXECUTION"
DECLINED_NAME = "Отклонен"
DEMO_DECLINE_REASON = "Учебная проверка АБС не подтвердила реквизиты получателя."
WRITABLE = frozenset({
    "PAYMENT_TYPE", "PAYMENT_URGENCY", "CHARGES_TYPE", DOC_DATE, "COMMON_COLUMNS_DOC_NUMBER",
    ACCOUNT, "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", AMOUNT, "PAYMENT_PURPOSE",
    "COMMON_COLUMNS_CONTRAGENT", "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER",
    RECIPIENT_ACCOUNT, "CONTRAGENT_BANK_NAME", "COMMON_COLUMNS_CONTRAGENT_BANK_BIC",
    "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE",
})
REQUIRED = WRITABLE - {"CONTRAGENT_BANK_NAME"}
MAX_PURPOSE_LENGTH = 210
MAX_RECIPIENT_NAME_LENGTH = 140


class BankError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def init(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY,
            payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS accounts (
            client_id INTEGER NOT NULL REFERENCES clients(id),
            number TEXT NOT NULL,
            balance_cents INTEGER CHECK(balance_cents >= 0),
            revision INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (client_id, number)
        );
        CREATE TABLE IF NOT EXISTS counterparties (
            client_id INTEGER NOT NULL REFERENCES clients(id),
            id INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (client_id, id)
        );
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY,
            client_id INTEGER NOT NULL REFERENCES clients(id),
            doc_type TEXT NOT NULL,
            status_id INTEGER,
            doc_date TEXT,
            is_favorite INTEGER NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS documents_by_client ON documents (client_id, doc_date, id);
        CREATE TABLE IF NOT EXISTS bank_authorizations (
            id TEXT PRIMARY KEY,
            client_id INTEGER NOT NULL REFERENCES clients(id),
            create_key TEXT NOT NULL,
            sign_key TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            approved_date TEXT NOT NULL,
            assertion_digest TEXT NOT NULL,
            document_id INTEGER UNIQUE REFERENCES documents(id),
            create_digest TEXT,
            sign_digest TEXT,
            sign_response TEXT,
            UNIQUE (client_id, create_key),
            UNIQUE (client_id, sign_key)
        );
        CREATE TABLE IF NOT EXISTS reservations (
            document_id INTEGER PRIMARY KEY REFERENCES documents(id),
            client_id INTEGER NOT NULL,
            account TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            FOREIGN KEY (client_id, account) REFERENCES accounts(client_id, number)
        );
        CREATE INDEX IF NOT EXISTS reservations_by_account ON reservations (client_id, account);
        CREATE TABLE IF NOT EXISTS movements (
            document_id INTEGER PRIMARY KEY REFERENCES documents(id),
            client_id INTEGER NOT NULL,
            account TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            executed_at TEXT NOT NULL,
            FOREIGN KEY (client_id, account) REFERENCES accounts(client_id, number)
        );
    """)


def _require_transaction(db):
    if not db.in_transaction:
        raise RuntimeError("Bank writes require an explicit transaction.")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _status(status_id, name, icon="InProgress", color="#F5A623", *, business_description=None):
    return {
        "id": status_id, "name": name, "businessDescription": business_description,
        "iconName": icon, "statusColor": color,
    }


def is_declined(status):
    return status.get("id") is None and status.get("name") == DECLINED_NAME


def _amount(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def _valid_iban(value):
    if not isinstance(value, str) or re.fullmatch(r"BY[0-9]{2}[A-Z]{4}[0-9]{4}[A-Z0-9]{16}", value) is None:
        return False
    digits = "".join(str(ord(char) - 55) if char.isalpha() else char for char in value[4:] + value[:4])
    return int(digits) % 97 == 1


def profile(db, client_id):
    row = db.execute("SELECT payload FROM clients WHERE id = ?", (client_id,)).fetchone()
    if row is None:
        raise BankError(404, "CLIENT_NOT_FOUND", "Клиент не найден.")
    return json.loads(row[0])


def account_state(db, client_id, number):
    if not _valid_iban(number):
        raise BankError(400, "INVALID_IBAN", "Некорректный счёт IBAN.")
    row = db.execute(
        """SELECT a.balance_cents - COALESCE(SUM(r.amount_cents), 0), a.revision
           FROM accounts AS a
           LEFT JOIN reservations AS r ON r.client_id = a.client_id AND r.account = a.number
           WHERE a.client_id = ? AND a.number = ?
           GROUP BY a.client_id, a.number""",
        (client_id, number),
    ).fetchone()
    if row is None:
        foreign = db.execute("SELECT 1 FROM accounts WHERE number = ?", (number,)).fetchone()
        if foreign:
            raise BankError(403, "ACCOUNT_FORBIDDEN", "Нет доступа к счёту.")
    if row is None or row[0] is None:
        raise BankError(404, "ACCOUNT_NOT_FOUND", "Доступный остаток по счёту не найден.")
    return row[0], row[1]


def balance(db, client_id, number):
    available, _ = account_state(db, client_id, number)
    return {
        "accountNumber": number, "clientId": client_id,
        "currency": {"code": "933", "alphaCode": "BYN"}, "balance": _amount(available),
    }


def counterparties(db, client_id, *, name=None, unp=None):
    profile(db, client_id)
    rows = db.execute("SELECT payload FROM counterparties WHERE client_id = ? ORDER BY id", (client_id,))
    directory = (json.loads(row[0]) for row in rows)
    return [
        item for item in directory
        if (unp is None or item["unp"] == unp) and (name is None or name.casefold() in item["name"].casefold())
    ]


def _iso_date(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise BankError(400, "INVALID_DATE", "Ожидается дата в формате ГГГГ-ММ-ДД.")


def documents(db, client_id, *, doc_type=None, status_id=None, date_from=None, date_to=None,
              is_favorite=None, declined_only=False, limit=20, offset=0):
    profile(db, client_id)
    if not 1 <= limit <= 100 or offset < 0:
        raise BankError(400, "INVALID_PAGINATION", "Проверьте размер страницы и смещение.")
    start = _iso_date(date_from) if date_from is not None else None
    end = _iso_date(date_to) if date_to is not None else None
    if start and end and start > end:
        raise BankError(400, "INVALID_DATE_RANGE", "Начало периода позже его окончания.")
    rows = db.execute(
        """SELECT payload FROM documents WHERE client_id = ?
           AND (? IS NULL OR doc_type = ?)
           AND (? IS NULL OR status_id = ?)
           AND (? IS NULL OR doc_date >= ?)
           AND (? IS NULL OR doc_date <= ?)
           AND (? IS NULL OR is_favorite = ?)
           AND (NOT ? OR (status_id IS NULL AND json_extract(payload, '$.status.name') = ?))
           ORDER BY doc_date DESC, id DESC
           LIMIT ? OFFSET ?""",
        (client_id, doc_type, doc_type, status_id, status_id, start, start, end, end,
         is_favorite, is_favorite, declined_only, DECLINED_NAME, limit, offset),
    )
    return [json.loads(row[0]) for row in rows]


def document(db, client_id, document_id):
    row = db.execute(
        "SELECT payload FROM documents WHERE client_id = ? AND id = ?", (client_id, document_id),
    ).fetchone()
    if row is None:
        raise BankError(404, "DOCUMENT_NOT_FOUND", "Документ не найден.")
    return json.loads(row[0])


def _normalized_purpose(purpose):
    return " ".join(normalize("NFC", purpose).casefold().split())


def _payment_day(value):
    if not value:
        return None
    try:
        if value[2:3] == ".":
            return datetime.strptime(value[:10], "%d.%m.%Y").date()
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.astimezone(MINSK).date() if moment.tzinfo else moment.date()


def recent_matching_payment(db, client_id, snapshot, today):
    """Return the newest possible duplicate from the last seven Minsk calendar dates."""
    start = today - timedelta(days=6)
    rows = db.execute(
        """SELECT id, doc_date, status_id, payload FROM documents
           WHERE client_id = ? AND doc_type = 'PAYDOCBY' AND status_id IN (17020, 17041)""",
        (client_id,),
    )
    expected = {
        ACCOUNT: snapshot["account"],
        RECIPIENT_ACCOUNT: snapshot["recipient_account"],
        "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER": snapshot["recipient_unp"],
        "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE": "933",
        AMOUNT: _amount(snapshot["amount_cents"]),
    }
    purpose = _normalized_purpose(snapshot["purpose"])
    newest = None
    newest_key = None
    for document_id, document_date, status_id, payload in rows:
        document = json.loads(payload)
        fields = {field["enumName"]: field["value"] for field in document["attributes"]}
        if not all(fields.get(key) == value for key, value in expected.items()):
            continue
        if _normalized_purpose(fields.get("PAYMENT_PURPOSE") or "") != purpose:
            continue
        date_field = RECEIVED if status_id == 17020 else EXECUTED
        status_day = _payment_day(fields.get(date_field)) or _payment_day(document_date)
        if status_day is None or not start <= status_day <= today:
            continue
        key = (status_day, document_date or "", document_id)
        if newest_key is None or key > newest_key:
            newest_key = key
            newest = {
                "document_id": document_id, "document_date": document_date, "status_date": status_day.isoformat(),
                "status_id": status_id, "status_name": document["status"]["name"],
            }
    return newest


def _uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise BankError(400, "INVALID_IDEMPOTENCY_KEY", "Ключ повтора должен быть UUID.") from None


def _assertion_digest(assertion):
    if not isinstance(assertion, str) or len(assertion) > 1024:
        raise BankError(400, "INVALID_SIGNATURE", "Некорректный формат подтверждения.")
    try:
        proof = base64.b64decode(assertion, validate=True)
    except (ValueError, binascii.Error):
        raise BankError(400, "INVALID_SIGNATURE", "Некорректный формат подтверждения.") from None
    if len(proof) < 16:
        raise BankError(400, "INVALID_SIGNATURE", "Некорректный формат подтверждения.")
    return hashlib.sha256(proof).hexdigest()


def validate_payment_fields(snapshot):
    amount = snapshot["amount_cents"]
    reserve = snapshot["reserve_cents"]
    if type(amount) is not int or not 0 < amount < 10**17 or type(reserve) is not int or reserve < 0:
        raise BankError(422, "INVALID_AMOUNT", "Проверьте сумму платежа и резерв.")
    if not _valid_iban(snapshot["account"]):
        raise BankError(422, "INVALID_PAYER_IBAN", "Проверьте IBAN счёта списания.")
    if not _valid_iban(snapshot["recipient_account"]):
        raise BankError(422, "INVALID_RECIPIENT_IBAN", "Уточните IBAN получателя в справочнике.")
    unp, bic = snapshot["recipient_unp"], snapshot["recipient_bic"]
    if not isinstance(unp, str) or re.fullmatch(r"[0-9]{9}", unp) is None:
        raise BankError(422, "INVALID_RECIPIENT_UNP", "Проверьте УНП получателя в справочнике. Требуется 9 цифр.")
    if not isinstance(bic, str) or re.fullmatch(r"[A-Z]{4}BY[A-Z0-9]{2}(?:[A-Z0-9]{3})?", bic) is None:
        raise BankError(422, "INVALID_RECIPIENT_BIC", "Уточните БИК получателя в справочнике.")
    purpose, name = snapshot["purpose"], snapshot["recipient_name"]
    if not isinstance(purpose, str) or not purpose.strip():
        raise BankError(422, "MISSING_PURPOSE", "Укажите назначение платежа.")
    if len(purpose) > MAX_PURPOSE_LENGTH:
        raise BankError(422, "PURPOSE_TOO_LONG", f"Сократите назначение платежа до {MAX_PURPOSE_LENGTH} символов.")
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_RECIPIENT_NAME_LENGTH:
        raise BankError(422, "INVALID_RECIPIENT_NAME",
                        f"Проверьте имя получателя в справочнике. Допустимо до {MAX_RECIPIENT_NAME_LENGTH} символов.")


def _validate_snapshot(db, client_id, snapshot):
    validate_payment_fields(snapshot)
    amount, reserve = snapshot["amount_cents"], snapshot["reserve_cents"]
    available, revision = account_state(db, client_id, snapshot["account"])
    if revision != snapshot["balance_revision"]:
        raise BankError(409, "BALANCE_CHANGED", "Остаток изменился. Обновите карточку.")
    if available - amount < reserve:
        raise BankError(422, "INSUFFICIENT_FUNDS", "Средств с учётом резерва недостаточно.")
    candidates = counterparties(db, client_id, unp=snapshot["recipient_unp"])
    matches = [
        item for item in candidates
        if item["account"] == snapshot["recipient_account"] and item["bic"] == snapshot["recipient_bic"]
    ]
    if (len(matches) != 1 or matches[0]["name"] != snapshot["recipient_name"]
            or matches[0].get("bank") != snapshot.get("recipient_bank_name")):
        raise BankError(409, "RECIPIENT_CHANGED", "Реквизиты получателя изменились. Обновите карточку.")


def authorize(db, client_id, authorization_id, *, create_key, sign_key, snapshot, today, assertion):
    """Persist approval issued by the facade after a successful OTP check."""
    _require_transaction(db)
    create_key, sign_key = _uuid(create_key), _uuid(sign_key)
    if create_key == sign_key:
        raise BankError(400, "DUPLICATE_OPERATION_KEY", "Создание и подписание требуют разных ключей.")
    approved_date = _iso_date(today)
    assertion_hash = _assertion_digest(assertion)
    approval = (client_id, create_key, sign_key, _json(snapshot), approved_date, assertion_hash)
    existing = db.execute(
        """SELECT client_id, create_key, sign_key, snapshot, approved_date, assertion_digest
           FROM bank_authorizations WHERE id = ?""",
        (authorization_id,),
    ).fetchone()
    if existing is not None:
        if tuple(existing) != approval:
            raise BankError(409, "AUTHORIZATION_CONFLICT", "Подтверждённая карточка изменилась.")
        return
    _validate_snapshot(db, client_id, snapshot)
    try:
        db.execute(
            """INSERT INTO bank_authorizations
               (id, client_id, create_key, sign_key, snapshot, approved_date, assertion_digest)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (authorization_id, *approval),
        )
    except sqlite3.IntegrityError:
        raise BankError(409, "IDEMPOTENCY_CONFLICT", "Этот ключ уже привязан к другой операции.") from None


def _approval(db, client_id, authorization_id):
    cursor = db.execute(
        "SELECT * FROM bank_authorizations WHERE client_id = ? AND id = ?", (client_id, authorization_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise BankError(403, "APPROVAL_REQUIRED", "Требуется подтверждение карточки.")
    return dict(zip((column[0] for column in cursor.description), row))


def _document_approval(db, client_id, document_id, authorization_id):
    doc = document(db, client_id, document_id)
    approved = _approval(db, client_id, authorization_id)
    if approved["document_id"] != document_id:
        raise BankError(403, "DOCUMENT_NOT_AUTHORIZED", "Подтверждение относится к другому документу.")
    return doc, approved


def _attribute_map(attributes, *, writable=False):
    if not isinstance(attributes, list):
        raise BankError(400, "INVALID_ATTRIBUTES", "Ожидается список реквизитов.")
    result = {}
    for item in attributes:
        if not isinstance(item, dict) or set(item) != {"enumName", "value"}:
            raise BankError(400, "INVALID_ATTRIBUTE", "Некорректная структура реквизита.")
        key, value = item["enumName"], item["value"]
        if not isinstance(key, str) or value is not None and not isinstance(value, str):
            raise BankError(400, "INVALID_ATTRIBUTE", "Некорректный тип реквизита.")
        if key in result:
            raise BankError(400, "DUPLICATE_ATTRIBUTE", "Реквизит указан несколько раз.")
        if writable and key not in WRITABLE:
            raise BankError(400, "READ_ONLY_ATTRIBUTE", "Этот реквизит нельзя изменить.")
        result[key] = value or None
    return result


def _attributes(values):
    return [{"enumName": key, "value": value} for key, value in values.items()]


def payment_attributes(snapshot, document_id, *, today=None):
    today = today or datetime.now(MINSK).date()
    if isinstance(today, str):
        today = date.fromisoformat(today)
    values = {
        "PAYMENT_TYPE": "1",
        "PAYMENT_URGENCY": "21",
        "CHARGES_TYPE": "1",
        DOC_DATE: today.strftime("%d.%m.%Y"),
        "COMMON_COLUMNS_DOC_NUMBER": str(document_id),
        ACCOUNT: snapshot["account"],
        "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE": "933",
        AMOUNT: _amount(snapshot["amount_cents"]),
        "PAYMENT_PURPOSE": snapshot["purpose"],
        "COMMON_COLUMNS_CONTRAGENT": snapshot["recipient_name"],
        "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER": snapshot["recipient_unp"],
        RECIPIENT_ACCOUNT: snapshot["recipient_account"],
        "CONTRAGENT_BANK_NAME": snapshot.get("recipient_bank_name"),
        "COMMON_COLUMNS_CONTRAGENT_BANK_BIC": snapshot["recipient_bic"],
        "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE": "112",
    }
    return _attributes(values)


def _approved_values(approved, document_id):
    snapshot = json.loads(approved["snapshot"])
    return _attribute_map(payment_attributes(snapshot, document_id, today=approved["approved_date"]))


def _save_document(db, doc):
    values = _attribute_map(doc["attributes"])
    doc_date = values.get(DOC_DATE)
    iso = datetime.strptime(doc_date, "%d.%m.%Y").date().isoformat() if doc_date else None
    db.execute(
        "UPDATE documents SET status_id = ?, doc_date = ?, is_favorite = ?, payload = ? WHERE id = ?",
        (doc["status"]["id"], iso, doc["isFavorite"], _json(doc), doc["id"]),
    )


def create(db, client_id, body, key, *, authorization_id):
    _require_transaction(db)
    approved = _approval(db, client_id, authorization_id)
    if _uuid(key) != approved["create_key"]:
        raise BankError(409, "IDEMPOTENCY_CONFLICT", "Ключ создания не совпадает с подтверждением.")
    digest = _digest(body)
    if approved["document_id"] is not None:
        if approved["create_digest"] != digest:
            raise BankError(409, "IDEMPOTENCY_CONFLICT", "Ключ создания уже использован для другого запроса.")
        return {"id": approved["document_id"]}
    if (
        set(body) != {"docType", "serviceType", "customerCreatorId"} or body["docType"] != "PAYDOCBY"
        or body["serviceType"] not in ("MOBILE_CLIENT", "INTERNET_CLIENT")
        or type(body["customerCreatorId"]) is not int or body["customerCreatorId"] <= 0
    ):
        raise BankError(400, "INVALID_DOCUMENT_METADATA", "Некорректный тип, канал или создатель документа.")
    snapshot = json.loads(approved["snapshot"])
    _validate_snapshot(db, client_id, snapshot)
    customer = profile(db, client_id)
    attributes = _attributes({"COMMON_COLUMNS_CUSTOMER_UNP": customer["unp"]})
    cursor = db.execute(
        """INSERT INTO documents (client_id, doc_type, status_id, doc_date, is_favorite, payload)
           VALUES (?, 'PAYDOCBY', NULL, NULL, 0, '{}')""",
        (client_id,),
    )
    doc = {
        "id": cursor.lastrowid, **body, "attributes": attributes, "status": _status(None, "Черновик"),
        "isFavorite": False,
    }
    _save_document(db, doc)
    db.execute(
        "UPDATE bank_authorizations SET document_id = ?, create_digest = ? WHERE id = ?",
        (doc["id"], digest, authorization_id),
    )
    return {"id": doc["id"]}


def patch(db, client_id, document_id, attributes, *, authorization_id, is_favorite=None):
    _require_transaction(db)
    doc, approved = _document_approval(db, client_id, document_id, authorization_id)
    if doc["status"]["id"] not in (None, 17010):
        raise BankError(409, "DOCUMENT_LOCKED", "Документ закрыт для редактирования.")
    updates = _attribute_map(attributes, writable=True)
    expected = _approved_values(approved, document_id)
    if any(expected[key] != value for key, value in updates.items()):
        raise BankError(409, "DOCUMENT_CHANGED", "Реквизиты отличаются от подтверждённой карточки.")
    fields = _attribute_map(doc["attributes"]) | updates
    doc["attributes"] = _attributes(fields)
    if is_favorite is not None:
        if type(is_favorite) is not bool:
            raise BankError(400, "INVALID_FAVORITE", "Признак избранного должен быть логическим.")
        doc["isFavorite"] = is_favorite
    if all(fields.get(key) for key in REQUIRED):
        doc["status"] = _status(17010, "Готов к подписанию")
    _save_document(db, doc)
    return doc


def sign(db, client_id, document_id, body, key, *, authorization_id, expected_attributes=None, reserve_cents=None):
    _require_transaction(db)
    doc, approved = _document_approval(db, client_id, document_id, authorization_id)
    if _uuid(key) != approved["sign_key"]:
        raise BankError(409, "IDEMPOTENCY_CONFLICT", "Ключ подписи не совпадает с подтверждением.")
    digest = _digest({"documentId": document_id, "body": body})
    if approved["sign_response"] is not None:
        if approved["sign_digest"] != digest:
            raise BankError(409, "IDEMPOTENCY_CONFLICT", "Ключ подписи уже использован для другого запроса.")
        return json.loads(approved["sign_response"])
    if (
        set(body) - {"signerId", "signType", "signature", "postClientSignerId"}
        or not {"signerId", "signType", "signature"} <= set(body)
        or body["signType"] != "OTP_SMS" or type(body["signerId"]) is not int
        or ("postClientSignerId" in body and type(body["postClientSignerId"]) is not int)
    ):
        raise BankError(400, "INVALID_SIGNATURE_BODY", "Ожидается подтверждение формата OTP_SMS.")
    if body["signerId"] != doc["customerCreatorId"]:
        raise BankError(403, "SIGNER_FORBIDDEN", "Подписант не соответствует создателю документа.")
    if not hmac.compare_digest(_assertion_digest(body["signature"]), approved["assertion_digest"]):
        raise BankError(422, "APPROVAL_MISMATCH", "Подтверждение не соответствует карточке.")
    if doc["status"]["id"] != 17010:
        raise BankError(409, "DOCUMENT_NOT_READY", "Документ не готов к подписанию.")
    snapshot = json.loads(approved["snapshot"])
    expected = _approved_values(approved, document_id)
    fields = _attribute_map(doc["attributes"])
    if (
        any(fields.get(key) != value for key, value in expected.items())
        or (expected_attributes is not None and _attribute_map(expected_attributes) != expected)
        or (reserve_cents is not None and reserve_cents != snapshot["reserve_cents"])
    ):
        raise BankError(409, "DOCUMENT_CHANGED", "Реквизиты отличаются от подтверждённой карточки.")
    _validate_snapshot(db, client_id, snapshot)
    db.execute(
        "INSERT INTO reservations VALUES (?, ?, ?, ?)",
        (document_id, client_id, snapshot["account"], snapshot["amount_cents"]),
    )
    db.execute(
        "UPDATE accounts SET revision = revision + 1 WHERE client_id = ? AND number = ?",
        (client_id, snapshot["account"]),
    )
    fields[RECEIVED] = datetime.now(MINSK).strftime("%d.%m.%Y %H:%M:%S")
    doc["attributes"] = _attributes(fields)
    doc["status"] = _status(17020, "Принят банком", color="#2B7DE9")
    _save_document(db, doc)
    db.execute(
        "UPDATE bank_authorizations SET sign_digest = ?, sign_response = ? WHERE id = ?",
        (digest, _json(doc), authorization_id),
    )
    return doc


def settle(db, client_id, document_id, *, declined=False):
    _require_transaction(db)
    doc = document(db, client_id, document_id)
    status = doc["status"]
    if status["id"] == 17041 and not declined or is_declined(status) and declined:
        return doc
    if status["id"] != 17020:
        raise BankError(409, "DOCUMENT_NOT_ACCEPTED", "Документ не ожидает банковского исполнения.")
    reservation = db.execute(
        "SELECT account, amount_cents FROM reservations WHERE document_id = ?", (document_id,),
    ).fetchone()
    if reservation is None:
        raise BankError(500, "RESERVATION_MISSING", "Резерв платежа недоступен.")
    account, amount = reservation
    event_time = datetime.now(MINSK)
    if declined:
        doc["status"] = _status(None, DECLINED_NAME, "Error", "#C03D37",
                                business_description=DEMO_DECLINE_REASON)
    else:
        db.execute(
            "INSERT INTO movements VALUES (?, ?, ?, ?, ?)",
            (document_id, client_id, account, amount, event_time.isoformat()),
        )
        fields = _attribute_map(doc["attributes"])
        fields[EXECUTED] = event_time.strftime("%d.%m.%Y %H:%M:%S")
        fields["COMMON_COLUMNS_DOC_REFERENCE"] = f"MOCK{document_id}"
        doc["attributes"] = _attributes(fields)
        doc["status"] = _status(17041, "Исполнен", "Success", "#21A19A")
    db.execute(
        "UPDATE accounts SET balance_cents = balance_cents - ?, revision = revision + 1 "
        "WHERE client_id = ? AND number = ?",
        (0 if declined else amount, client_id, account),
    )
    db.execute("DELETE FROM reservations WHERE document_id = ?", (document_id,))
    _save_document(db, doc)
    return doc
