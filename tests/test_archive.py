import json
import sqlite3
import unittest

from backend.archive import import_archive


CLIENT = 2000000020
P1 = 20095193
P2 = 20095197


class ArchiveImportTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.report = import_archive(self.db)

    def test_import_counts_reconcile_with_source(self):
        self.assertEqual(self.report["profiles"], 10)
        self.assertEqual(self.report["profiles_without_accounts"], 2)
        self.assertEqual(self.report["profile_accounts"], 15)
        self.assertEqual(self.report["documents"], 30)
        self.assertEqual(self.report["balance_matches"], 12)
        self.assertEqual(self.report["unmatched_balances"], 3)
        self.assertEqual(self.report["documents_without_payer_account"], 6)
        self.assertEqual(self.report["directory_links"], 13)
        self.assertEqual(self.report["unresolved_directory_links"], 2)
        self.assertEqual(self.report["directory_scoped_entries"], 15)
        self.assertEqual(self.report["unassigned_directory_entries"], 0)

    def test_profile_keeps_required_address_and_omits_optional_contact_details(self):
        (payload,) = self.db.execute(
            "SELECT payload FROM clients WHERE id = ?", (CLIENT,)
        ).fetchone()
        profile = json.loads(payload)
        self.assertIn("address", profile["lawAddress"])
        self.assertNotIn("contacts", profile)

    def test_archive_preserves_match_and_conflict_with_scoped_directory(self):
        directory = [
            json.loads(payload)
            for (payload,) in self.db.execute(
                "SELECT payload FROM counterparties WHERE client_id = ?", (CLIENT,)
            )
        ]
        for doc_id, expected_amount, expected_day, expected_match in (
            (P1, "840.50", "2026-11-12", True),
            (P2, "6750.80", "2026-11-18", False),
        ):
            with self.subTest(doc_id=doc_id):
                (payload,) = self.db.execute(
                    "SELECT payload FROM documents WHERE client_id = ? AND id = ?",
                    (CLIENT, doc_id),
                ).fetchone()
                doc = json.loads(payload)
                attrs = {entry["enumName"]: entry["value"] for entry in doc["attributes"]}
                self.assertEqual(attrs["COMMON_COLUMNS_AMOUNT"], expected_amount)
                self.assertEqual(attrs["COMMON_COLUMNS_DOC_DATE"], expected_day)
                self.assertEqual(attrs["COMMON_COLUMNS_DATE_EXECUTION"][:10], expected_day)
                self.assertEqual(doc["status"]["id"], 17041)
                candidates = [
                    recipient for recipient in directory
                    if recipient["unp"] == attrs["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
                ]
                self.assertEqual(len(candidates), 1)
                self.assertEqual(candidates[0]["bic"], attrs["COMMON_COLUMNS_CONTRAGENT_BANK_BIC"])
                self.assertEqual(
                    candidates[0]["account"] == attrs["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"],
                    expected_match,
                )
                payer = attrs["COMMON_COLUMNS_CUSTOMER_ACCOUNT"]
                (balance,) = self.db.execute(
                    "SELECT balance_cents FROM accounts WHERE client_id = ? AND number = ?",
                    (CLIENT, payer),
                ).fetchone()
                if expected_match:
                    self.assertEqual(balance, 1983000)

    def test_normalized_account_numbers_are_valid_and_directory_choices_are_unique(self):
        from backend.bank import _valid_iban

        accounts = self.db.execute("SELECT number FROM accounts").fetchall()
        recipients = self.db.execute("SELECT client_id, payload FROM counterparties").fetchall()
        keys = set()
        for (number,) in accounts:
            self.assertTrue(_valid_iban(number))
        for client_id, payload in recipients:
            recipient = json.loads(payload)
            self.assertTrue(_valid_iban(recipient["account"]))
            key = (client_id, recipient["counterparty_id"])
            self.assertNotIn(key, keys)
            keys.add(key)

    def test_repeated_import_preserves_runtime_balance(self):
        with self.db:
            self.db.execute(
                "UPDATE accounts SET balance_cents = 1 WHERE client_id = ? AND balance_cents = ?",
                (CLIENT, 1983000),
            )
        self.assertEqual(import_archive(self.db), self.report)
        (count,) = self.db.execute(
            "SELECT count(*) FROM accounts WHERE client_id = ? AND balance_cents = 1", (CLIENT,)
        ).fetchone()
        self.assertEqual(count, 1)
