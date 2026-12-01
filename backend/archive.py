"""Load the organizer's synthetic DOCX tables into a local SQLite simulator."""

from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo


DEFAULT_SOURCE = Path(__file__).resolve().parents[1] / "docs" / "Хакатон"
WORD = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
JSON_TOKEN = re.compile(r'("(?:[^"\\]|\\.)*")|\bNULL\b')
PAYER_ACCOUNT = "COMMON_COLUMNS_CUSTOMER_ACCOUNT"
RECIPIENT_ACCOUNT = "COMMON_COLUMNS_CONTRAGENT_ACCOUNT"
RECIPIENT_UNP = "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"
DOC_DATE = "COMMON_COLUMNS_DOC_DATE"
AMOUNT = "COMMON_COLUMNS_AMOUNT"
TIMESTAMPS = ("COMMON_COLUMNS_DATE_RECEIVED", "COMMON_COLUMNS_DATE_EXECUTION")


def _body(path):
    try:
        with ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        body = root.find("w:body", WORD)
        if body is not None:
            return body
    except (OSError, BadZipFile, KeyError, ElementTree.ParseError):
        pass
    raise ValueError(f"Не удалось прочитать DOCX: {path.name}")


def _text(node):
    return "".join(text.text or "" for text in node.findall(".//w:t", WORD))


def _records(body, kind):
    source = "\n".join(_text(p) for p in body.findall("w:p", WORD))
    first, last = source.find("{"), source.rfind("}")
    if first < 0 or last < first:
        raise ValueError(f"Отсутствует JSON-оболочка: {kind}")
    source = JSON_TOKEN.sub(lambda token: token[1] or "null", source[first:last + 1])
    try:
        rows = json.loads(source)[kind]
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"Не удалось прочитать список: {kind}") from None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Ожидался массив объектов: {kind}")
    return rows


def _table(body, header):
    rows = [
        tuple(_text(cell).strip() for cell in row.findall("w:tc", WORD))
        for row in body.findall("w:tbl/w:tr", WORD)
    ]
    if not rows or rows[0] != header or any(len(row) != len(header) for row in rows):
        raise ValueError(f"Неожиданная структура таблицы: {header[0]}, {header[1]}")
    return rows[1:]


def _money_cents(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:[.,][0-9]{1,2})?", value):
        raise ValueError("Недопустимый формат денежной суммы в исходном пакете")
    rubles, _, fraction = value.replace(",", ".").partition(".")
    return int(rubles) * 100 + int(fraction.ljust(2, "0"))


def _iban(original, namespace, owner):
    if not isinstance(original, str) or not re.fullmatch(r"BY[0-9]{2}[A-Z0-9]{24}", original):
        raise ValueError("Недопустимый формат исходного счёта")
    digest = hashlib.sha256(f"{namespace}:{owner}:{original}".encode()).hexdigest()
    bban = f"TSTX0000{digest[:16].upper()}"
    checking = bban + "BY00"
    digits = "".join(str(ord(char) - 55) if char.isalpha() else char for char in checking)
    return f"BY{98 - int(digits) % 97:02d}{bban}"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _profiles(body, source_balances):
    clients, accounts, matched_balances, source_accounts = [], [], set(), set()
    for profile in _records(body, "clients"):
        client_id = profile["id"]
        payload = {key: profile[key] for key in ("id", "name", "branch", "type", "unp", "lawAddress")}
        payload["accounts"] = []
        for original in profile["accounts"]:
            pair = (client_id, original)
            number = _iban(original, "payer", client_id)
            source_accounts.add(pair)
            balance = source_balances.get(pair)
            if balance is not None:
                matched_balances.add(pair)
            payload["accounts"].append(number)
            accounts.append((client_id, number, balance))
        clients.append((client_id, _json(payload)))
    return clients, accounts, matched_balances, source_accounts


def _directory(body, client_ids):
    records = _records(body, "counterparties")
    directory = defaultdict(list)
    for index, row in enumerate(records, 1):
        directory[row["counterparty_id"]].append((index, row))

    source_links = _table(body, ("Клиент", "Контрагент"))
    rows, assigned, unresolved = [], set(), 0
    for client_value, ref in source_links:
        client_id = int(client_value)
        matches = directory.get(ref, [])
        identities = {(row["name"], row["unp"], row["bic"]) for _, row in matches}
        if client_id not in client_ids or len(identities) != 1:
            unresolved += 1
            continue
        for position, (index, recipient) in enumerate(matches, 1):
            payload = dict(recipient)
            if len(matches) > 1:
                payload["counterparty_id"] = f"{ref}-{position}"
            payload["account"] = _iban(payload["account"], "recipient", payload["unp"])
            rows.append((client_id, index, _json(payload)))
            assigned.add(index)
    return rows, len(records), len(source_links) - unresolved, unresolved, len(records) - len(assigned)


def _attributes(doc):
    attrs = {entry["enumName"]: entry["value"] for entry in doc["attributes"]}
    if len(attrs) != len(doc["attributes"]):
        raise ValueError("В архивном документе повторяется атрибут")
    return attrs


def _documents(source, client_ids, source_accounts):
    files = sorted((source / "Документы").glob("Документы клиента *.docx"))
    if not files:
        raise ValueError("В пакете не найдены файлы истории документов")
    rows, unmatched = [], 0
    minsk = ZoneInfo("Europe/Minsk")
    for path in files:
        client_id = int(path.stem.removeprefix("Документы клиента "))
        if client_id not in client_ids:
            raise ValueError("Файл истории принадлежит неизвестному профилю")
        for doc in _records(_body(path), "documents"):
            attrs = _attributes(doc)
            # Владелец истории задан файлом. Идентификаторы создателя хранятся отдельно.
            if (client_id, attrs.get(PAYER_ACCOUNT)) not in source_accounts:
                unmatched += 1
            if attrs.get(PAYER_ACCOUNT):
                attrs[PAYER_ACCOUNT] = _iban(attrs[PAYER_ACCOUNT], "payer", client_id)
            if attrs.get(RECIPIENT_ACCOUNT) and attrs.get(RECIPIENT_UNP):
                attrs[RECIPIENT_ACCOUNT] = _iban(
                    attrs[RECIPIENT_ACCOUNT], "recipient", attrs[RECIPIENT_UNP]
                )
            cents = _money_cents(attrs[AMOUNT])
            attrs[AMOUNT] = f"{cents // 100}.{cents % 100:02d}"
            attrs[DOC_DATE] = datetime.strptime(attrs[DOC_DATE], "%d.%m.%Y").date().isoformat()
            for field in TIMESTAMPS:
                if attrs.get(field):
                    value = datetime.strptime(attrs[field], "%d.%m.%Y %H:%M:%S")
                    attrs[field] = value.replace(tzinfo=minsk).isoformat()
            doc["attributes"] = [{"enumName": key, "value": value} for key, value in attrs.items()]
            rows.append((
                doc["id"], client_id, doc["docType"], doc["status"]["id"],
                attrs[DOC_DATE], int(doc["isFavorite"]), _json(doc),
            ))
    return rows, unmatched


def _extract(source):
    balance_rows = _table(
        _body(source / "Баланс" / "Балансы счетов.docx"), ("Клиент", "Счет", "Баланс")
    )
    balances = {(int(client), original): _money_cents(amount) for client, original, amount in balance_rows}
    if len(balances) != len(balance_rows):
        raise ValueError("В таблице балансов повторяется счёт клиента")
    clients, accounts, matched, source_accounts = _profiles(
        _body(source / "Клиенты" / "Клиенты список.docx"), balances
    )
    client_ids = {row[0] for row in clients}
    directory, directory_count, resolved, unresolved, unassigned = _directory(
        _body(source / "Контрагенты" / "Контрагенты список.docx"), client_ids
    )
    documents, unmatched_payers = _documents(source, client_ids, source_accounts)
    report = {
        "profiles": len(clients),
        "profiles_without_accounts": len(client_ids - {row[0] for row in accounts}),
        "profile_accounts": len(accounts),
        "balance_matches": len(matched),
        "unmatched_balances": len(balances.keys() - matched),
        "directory_entries": directory_count,
        "directory_links": resolved,
        "directory_scoped_entries": len(directory),
        "unresolved_directory_links": unresolved,
        "unassigned_directory_entries": unassigned,
        "documents": len(documents),
        "documents_without_payer_account": unmatched_payers,
    }
    return (clients, accounts, directory, documents), report


def import_archive(db: sqlite3.Connection, source: Path = DEFAULT_SOURCE) -> dict[str, int]:
    """Import once per database and preserve payment state on the same-source retry."""
    from . import bank

    if db.in_transaction:
        raise ValueError("Импорт запускается вне активной транзакции")
    try:
        rows, report = _extract(source)
    except (KeyError, TypeError, ArithmeticError):
        raise ValueError("Исходный банковский пакет не соответствует ожидаемой схеме") from None
    digest = hashlib.sha256(_json([rows, report]).encode()).hexdigest()
    bank.init(db)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS bank_archive_import "
            "(id INTEGER PRIMARY KEY CHECK(id = 1), digest TEXT NOT NULL)"
        )
        existing = db.execute("SELECT digest FROM bank_archive_import WHERE id = 1").fetchone()
        if existing is None:
            clients, accounts, directory, documents = rows
            db.executemany("INSERT INTO clients(id, payload) VALUES (?, ?)", clients)
            db.executemany(
                "INSERT INTO accounts(client_id, number, balance_cents) VALUES (?, ?, ?)", accounts
            )
            db.executemany(
                "INSERT INTO counterparties(client_id, id, payload) VALUES (?, ?, ?)", directory
            )
            db.executemany(
                "INSERT INTO documents(id, client_id, doc_type, status_id, doc_date, is_favorite, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                documents,
            )
            db.execute("INSERT INTO bank_archive_import(id, digest) VALUES (1, ?)", (digest,))
        elif existing[0] != digest:
            raise ValueError("Для изменённого банковского пакета укажите новый файл базы данных")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return report


def seed_forecast_demo(db: sqlite3.Connection, *, today=None):
    """Create an optional, separate profile with a marked synthetic monthly series."""
    from . import bank

    today = today or datetime.now(bank.MINSK).date()
    client = 2000099001
    name = "ИП Учебный прогноз (синтетическая история)"
    unp = "299900001"
    original = "BY00TSTX00000000000000000000"
    account = _iban(original, "forecast_demo", client)
    due_month = today.year * 12 + today.month - 1 + (today.day > 5)

    def day_of_month(month_index):
        year, month = divmod(month_index, 12)
        return date(year, month + 1, 5)

    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT payload FROM clients WHERE id=?", (client,)).fetchone()
        if existing:
            if json.loads(existing[0])["name"] != name:
                raise ValueError("ID учебного профиля занят. Используйте отдельную базу для прогноза.")
            first = date.fromisoformat(db.execute(
                "SELECT doc_date FROM documents WHERE client_id=? ORDER BY id LIMIT 1", (client,),
            ).fetchone()[0])
            due_month = first.year * 12 + first.month - 1 + 3
        else:
            payload = {"id": client, "name": name, "unp": unp, "accounts": [account], "type": {"nameShort": "ИП"}}
            db.execute("INSERT INTO clients VALUES (?, ?)", (client, _json(payload)))
            db.execute("INSERT INTO accounts(client_id, number, balance_cents) VALUES (?, ?, ?)",
                       (client, account, 200_000))
            snapshot = {
                "account": account, "amount_cents": 31_575,
                "purpose": "Учебная серия: ежемесячная аренда",
                "recipient_name": "ООО Учебная аренда", "recipient_unp": "299900002",
                "recipient_account": _iban(original, "forecast_demo", "299900002"),
                "recipient_bic": "TSTXBY2X",
            }
            for month_index in range(due_month - 3, due_month):
                executed = day_of_month(month_index)
                cursor = db.execute(
                    "INSERT INTO documents(client_id, doc_type, status_id, doc_date, is_favorite, payload)"
                    " VALUES (?, 'PAYDOCBY', 17041, ?, 0, '{}')",
                    (client, executed.isoformat()),
                )
                document_id = cursor.lastrowid
                attributes = bank.payment_attributes(snapshot, document_id, today=executed)
                attributes.extend([
                    {"enumName": "COMMON_COLUMNS_CUSTOMER_UNP", "value": unp},
                    {"enumName": bank.RECEIVED, "value": executed.isoformat()},
                    {"enumName": bank.EXECUTED, "value": executed.isoformat()},
                ])
                document = {
                    "id": document_id, "docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT",
                    "status": bank._status(17041, "Исполнен", "Success", "#21A038"),
                    "attributes": attributes, "isFavorite": False,
                }
                db.execute("UPDATE documents SET payload=? WHERE id=?", (_json(document), document_id))
    return {"client_id": client, "profile": name, "expected_date": day_of_month(due_month).isoformat()}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=os.environ.get("VADAROD_DB", ".var/demo.sqlite3"),
                        help="Путь к локальной базе стенда")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Каталог пакета DOCX")
    parser.add_argument("--forecast-demo", action="store_true", help="Добавить отдельный учебный профиль для прогноза")
    args = parser.parse_args()
    try:
        args.db.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(args.db, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            report = import_archive(db, args.source)
            if args.forecast_demo:
                report["forecast_demo"] = seed_forecast_demo(db)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Ошибка импорта: {error}\n")
    print(_json(report))


if __name__ == "__main__":
    main()
