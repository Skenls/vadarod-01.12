import base64
import json
import sqlite3
import unittest
from datetime import date
from uuid import uuid4

from backend import bank


def iban(bban):
    digits = "".join(str(ord(char) - 55) if char.isalpha() else char for char in bban + "BY00")
    return f"BY{98 - int(digits) % 97:02d}{bban}"


class BankTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        bank.init(self.db)
        self.db.execute("BEGIN IMMEDIATE")
        self.account = iban("MOCK00000000000000000001")
        self.recipient = iban("MOCK00000000000000000002")
        for client_id in (1, 2):
            self.db.execute(
                "INSERT INTO clients VALUES (?, ?)",
                (client_id, json.dumps({"id": client_id, "unp": "123456789", "accounts": [self.account]})),
            )
            self.db.execute(
                "INSERT INTO accounts(client_id, number, balance_cents) VALUES (?, ?, ?)",
                (client_id, self.account, 1983000 * client_id),
            )
        directory_entry = {
            "counterparty_id": "CP-001", "unp": "234567890", "account": self.recipient,
            "bic": "MOCKBY2X", "name": "ООО Астра", "bank": "Стенд",
        }
        self.db.execute("INSERT INTO counterparties VALUES (1, 1, ?)", (json.dumps(directory_entry),))
        self.snapshot = {
            "account": self.account, "amount_cents": 85000, "reserve_cents": 50000,
            "recipient_unp": directory_entry["unp"], "recipient_account": self.recipient,
            "recipient_bic": directory_entry["bic"], "recipient_name": directory_entry["name"],
            "recipient_bank_name": directory_entry["bank"], "purpose": "Оплата",
            "balance_revision": 0,
        }
        self.day = date(2026, 12, 1)
        self.create_key, self.sign_key, self.authorization_id = (str(uuid4()) for _ in range(3))
        self.assertion = base64.b64encode(b"simulation-approval-assertion-1234").decode()
        self.create_body = {"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT", "customerCreatorId": 15}
        self.sign_body = {"signerId": 15, "signType": "OTP_SMS", "signature": self.assertion}

    def create(self):
        bank.authorize(
            self.db, 1, self.authorization_id, create_key=self.create_key, sign_key=self.sign_key,
            snapshot=self.snapshot, today=self.day, assertion=self.assertion,
        )
        return bank.create(
            self.db, 1, self.create_body, self.create_key, authorization_id=self.authorization_id,
        )["id"]

    def accept(self, document_id):
        attributes = bank.payment_attributes(self.snapshot, document_id, today=self.day)
        doc = bank.patch(self.db, 1, document_id, attributes, authorization_id=self.authorization_id)
        self.assertEqual(doc["status"]["id"], 17010)
        doc = bank.sign(
            self.db, 1, document_id, self.sign_body, self.sign_key, authorization_id=self.authorization_id,
        )
        self.assertEqual(doc["status"]["id"], 17020)

    def test_scoped_reads(self):
        self.assertEqual(bank.balance(self.db, 1, self.account)["balance"], "19830.00")
        self.assertEqual(bank.balance(self.db, 2, self.account)["balance"], "39660.00")
        self.assertEqual(bank.counterparties(self.db, 1, name="астра")[0]["account"], self.recipient)
        self.assertEqual(bank.counterparties(self.db, 2, unp="234567890"), [])
        with self.assertRaises(bank.BankError) as error:
            bank.balance(self.db, 1, "BY00" + self.account[4:])
        self.assertEqual(error.exception.status, 400)

    def test_payment_text_at_the_limit_and_oversized_recipient_name(self):
        snapshot = {**self.snapshot, "purpose": "а" * 210, "recipient_name": "я" * 140}
        bank.validate_payment_fields(snapshot)
        with self.assertRaises(bank.BankError) as error:
            bank.validate_payment_fields({**snapshot, "recipient_name": "я" * 141})
        self.assertEqual(error.exception.code, "INVALID_RECIPIENT_NAME")

    def test_approval_is_required_and_fields_cannot_change(self):
        with self.assertRaises(bank.BankError) as error:
            bank.create(self.db, 1, self.create_body, self.create_key, authorization_id=self.authorization_id)
        self.assertEqual(error.exception.status, 403)
        document_id = self.create()
        attributes = [{"enumName": "COMMON_COLUMNS_AMOUNT", "value": "851.00"}]
        with self.assertRaises(bank.BankError) as error:
            bank.patch(self.db, 1, document_id, attributes, authorization_id=self.authorization_id)
        self.assertEqual(error.exception.status, 409)
        self.assertIsNone(bank.document(self.db, 1, document_id)["status"]["id"])

    def test_accept_and_execute_are_idempotent(self):
        document_id = self.create()
        self.assertEqual(self.create(), document_id)
        with self.assertRaises(bank.BankError) as error:
            bank.create(self.db, 1, {**self.create_body, "customerCreatorId": 16}, self.create_key,
                        authorization_id=self.authorization_id)
        self.assertEqual(error.exception.status, 409)
        self.accept(document_id)
        self.assertEqual(bank.account_state(self.db, 1, self.account)[0], 1898000)
        self.assertEqual(bank.documents(self.db, 1, status_id=17020)[0]["id"], document_id)
        self.assertEqual(bank.documents(self.db, 2), [])
        for _ in range(2):
            self.assertEqual(bank.settle(self.db, 1, document_id)["status"]["id"], 17041)
        self.assertEqual(bank.account_state(self.db, 1, self.account)[0], 1898000)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM movements").fetchone()[0], 1)
        self.assertEqual(
            bank.sign(self.db, 1, document_id, self.sign_body, self.sign_key,
                      authorization_id=self.authorization_id)["status"]["id"],
            17020,
        )
        self.assertEqual(bank.document(self.db, 1, document_id)["status"]["id"], 17041)

    def test_failed_movement_preserves_reserved_document_for_retry(self):
        document_id = self.create()
        self.accept(document_id)
        self.db.execute("""
            CREATE TRIGGER reject_movement BEFORE UPDATE OF status_id ON documents
            WHEN NEW.status_id = 17041
            BEGIN SELECT RAISE(ABORT, 'simulated database failure'); END
        """)
        self.db.execute("SAVEPOINT bank_settle")
        with self.assertRaises(sqlite3.IntegrityError):
            bank.settle(self.db, 1, document_id)
        self.db.execute("ROLLBACK TO bank_settle")
        self.db.execute("RELEASE bank_settle")
        self.assertEqual(bank.document(self.db, 1, document_id)["status"]["id"], 17020)
        self.assertEqual(bank.account_state(self.db, 1, self.account)[0], 1898000)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM movements").fetchone()[0], 0)
        self.db.execute("DROP TRIGGER reject_movement")
        self.assertEqual(bank.settle(self.db, 1, document_id)["status"]["id"], 17041)

    def test_decline_releases_reserve(self):
        document_id = self.create()
        self.accept(document_id)
        for _ in range(2):
            self.assertEqual(bank.settle(self.db, 1, document_id, declined=True)["status"]["name"], "Отклонен")
        self.assertEqual(bank.account_state(self.db, 1, self.account)[0], 1983000)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM movements").fetchone()[0], 0)
