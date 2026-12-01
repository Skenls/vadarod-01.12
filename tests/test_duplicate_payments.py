from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import bank
from backend.api import create_app
from backend.archive import import_archive
from backend.storage import connection, encode
from chat_stub import classify_message


class DuplicatePaymentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("backend.chat.classify_message", side_effect=classify_message))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "demo.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            import_archive(db)
            source = bank.document(db, 2000000020, 20095193)
        attributes = {field["enumName"]: field["value"] for field in source["attributes"]}
        self.account = attributes[bank.ACCOUNT]
        self.unp = attributes["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
        self.http = self.enterContext(TestClient(create_app(self.path, settle_delay=60)))
        self.http.post("/api/session", json={}).raise_for_status()

    def draft(self, purpose="Оплата услуг по договору"):
        response = self.http.post("/api/chat", json={
            "message": f"Подготовь платёж {self.unp} на 845 BYN, назначение: {purpose}",
            "account": self.account,
        }).raise_for_status().json()
        self.assertEqual(response["state"], "preview", response)
        return response["data"]["draft"]

    def challenge(self, draft, **body):
        return self.http.post(f"/api/drafts/{draft['id']}/signature-challenge",
                              json={"version": draft["version"], **body}).raise_for_status().json()

    def confirm(self, draft, code):
        return self.http.post(f"/api/drafts/{draft['id']}/confirm",
                              json={"version": draft["version"], "code": code})

    def test_warning_requires_explicit_acknowledgment_for_another_document(self):
        first = self.draft()
        first_code = self.challenge(first)["code"]
        accepted = self.confirm(first, first_code).raise_for_status().json()
        document_id = accepted["document_id"]
        repeated_confirmation = self.confirm(first, first_code).raise_for_status().json()
        self.assertEqual(repeated_confirmation["document_id"], document_id)

        second = self.draft("ОПЛАТА   услуг по договору")
        warning = self.challenge(second)
        self.assertNotIn("code", warning)
        self.assertEqual(warning["duplicate"]["document_id"], document_id)
        self.assertEqual(warning["duplicate"]["status_id"], 17020)
        self.assertEqual(warning["duplicate"]["document_date"],
                         self.http.get(f"/api/documents/{document_id}?view=demo").json()["document_date"])
        self.assertEqual(self.challenge(second, acknowledged_document_id=document_id + 1), warning)
        unchanged = self.http.get(f"/api/drafts/{second['id']}").json()
        self.assertEqual(unchanged["stage"], "awaiting_confirmation")
        self.assertIsNone(unchanged["document_id"])
        self.assertEqual(self.confirm(second, first_code).status_code, 409)

        code = self.challenge(second, acknowledged_document_id=document_id)["code"]
        self.assertNotEqual(self.confirm(second, code).raise_for_status().json()["document_id"], document_id)
        events = self.http.get(f"/api/traces/{second['trace_id']}").json()["events"]
        self.assertTrue(any(event["event"] == "payment.duplicate_acknowledged"
                            and event["document_id"] == document_id for event in events))

    def test_matching_document_appearing_after_otp_invalidates_the_challenge(self):
        first, second = self.draft(), self.draft()
        first_code, second_code = self.challenge(first)["code"], self.challenge(second)["code"]
        accepted = self.confirm(first, first_code).raise_for_status().json()
        stopped = self.confirm(second, second_code)
        self.assertEqual(stopped.status_code, 409, stopped.text)
        resumed = self.http.get(f"/api/drafts/{second['id']}").json()
        self.assertEqual(resumed["stage"], "awaiting_confirmation")
        self.assertIsNone(resumed["document_id"])
        self.assertEqual(self.challenge(second)["duplicate"]["document_id"], accepted["document_id"])

    def test_executed_match_is_recent_and_distinct_purpose_is_eligible_for_otp(self):
        first = self.draft()
        accepted = self.confirm(first, self.challenge(first)["code"]).raise_for_status().json()
        document_id = accepted["document_id"]
        today = datetime.now(bank.MINSK).date()
        old = today - timedelta(days=7)
        with connection(self.path, write=True) as db:
            executed = bank.settle(db, 2000000020, document_id)
            db.execute("UPDATE documents SET doc_date=? WHERE id=?", (old.isoformat(), document_id))
        warning = self.challenge(self.draft())
        self.assertIn("duplicate", warning.keys())
        self.assertEqual(warning["duplicate"]["status_id"], 17041)
        self.assertEqual(warning["duplicate"]["status_date"], today.isoformat())
        self.assertEqual(warning["duplicate"]["document_date"], old.isoformat())
        self.assertIn("code", self.challenge(self.draft("Оплата другой услуги")))
        for field in executed["attributes"]:
            if field["enumName"] == bank.EXECUTED:
                field["value"] = old.isoformat()
        with connection(self.path, write=True) as db:
            db.execute("UPDATE documents SET payload=? WHERE id=?", (encode(executed), document_id))
        self.assertIn("code", self.challenge(self.draft()))

    def test_rejected_payment_does_not_trigger_duplicate_warning(self):
        first = self.draft()
        accepted = self.confirm(first, self.challenge(first)["code"]).raise_for_status().json()
        with connection(self.path, write=True) as db:
            bank.settle(db, 2000000020, accepted["document_id"], declined=True)
        self.assertIn("code", self.challenge(self.draft()))
