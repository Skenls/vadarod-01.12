import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import create_app


class APIBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db.sqlite3"
        self.http = self.enterContext(TestClient(create_app(self.path)))

    def test_health_and_missing_import(self):
        self.assertEqual(self.http.get("/healthz").status_code, 200)
        result = self.http.post("/api/chat", json={"message": "Сколько денег?"})
        self.assertEqual(result.status_code, 503)

    def test_foreign_origin_and_host(self):
        payload = {"message": "Сколько денег?"}
        self.assertEqual(self.http.post(
            "/api/chat", json=payload, headers={"Origin": "https://outside.example"}
        ).status_code, 403)
        self.assertEqual(self.http.get(
            "/healthz", headers={"Host": "outside.example"}
        ).status_code, 400)

    def test_otp_is_removed_from_validation_errors(self):
        response = self.http.post("/api/drafts/024004c6-d964-44ae-bddd-60ac55910723/confirm", json={"version": 1, "code": "secret"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret", response.text)

    def test_allowed_ip_restricts_and_allows_web_and_api(self):
        import os
        from unittest.mock import patch
        from backend.web import create_web_app

        with patch.dict(os.environ, {"ALLOWED_IP": "10.20.30.40,192.168.1.0/24"}, clear=False):
            restricted_web = self.enterContext(TestClient(create_web_app()))
            self.assertEqual(restricted_web.get("/").status_code, 403)
            self.assertEqual(restricted_web.get("/healthz").status_code, 403)

            allowed_exact = self.enterContext(TestClient(create_web_app(), client=("10.20.30.40", 50000)))
            self.assertEqual(allowed_exact.get("/").status_code, 200)
            self.assertEqual(allowed_exact.get("/healthz").status_code, 200)

            allowed_cidr = self.enterContext(TestClient(create_web_app(), client=("192.168.1.55", 50000)))
            self.assertEqual(allowed_cidr.get("/").status_code, 200)

        with patch.dict(os.environ, {"allowed_ip": "all"}, clear=False):
            open_web = self.enterContext(TestClient(create_web_app(), client=("203.0.113.10", 50000)))
            self.assertEqual(open_web.get("/", headers={"Host": "203.0.113.1:8000"}).status_code, 200)
            self.assertEqual(open_web.get("/healthz", headers={"Host": "203.0.113.1:8000"}).status_code, 200)


class ArchiveFlowTests(unittest.TestCase):
    def setUp(self):
        from contextlib import closing
        import sqlite3

        from backend.archive import import_archive

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            import_archive(db)
        self.app = create_app(self.path, settle_delay=60)
        self.http = self.enterContext(TestClient(self.app))
        from backend.storage import connection
        from backend import bank
        with connection(self.path) as db:
            self.attrs = {}
            for doc_id in (20095193, 20095197):
                doc = bank.document(db, 2000000020, doc_id)
                self.attrs[doc_id] = {field["enumName"]: field["value"] for field in doc["attributes"]}

    def preview(self, doc_id):
        unp = self.attrs[doc_id]["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
        response = self.http.post("/api/chat", json={"message": f"Повтори последний платёж {unp}, но на 850 BYN. Оставь 500"})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_confirm_resume_and_settle_once(self):
        from unittest.mock import patch
        from backend import bank, payments
        from backend.storage import connection

        result = self.preview(20095193)
        self.assertEqual(result["state"], "preview", result["message"])
        draft = result["data"]["draft"]
        self.assertEqual(draft["payment"]["amount_cents"], 85_000)
        self.assertEqual(draft["payment"]["balance_cents"], 1_983_000)
        self.assertEqual(draft["payment"]["reserve_cents"], 50_000)
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        self.assertEqual(self.http.post("/api/chat", json={"message": "да"}).json()["state"],
                         "confirmation_required")
        challenge = self.http.post(f"{path}/signature-challenge", json=version)
        self.assertEqual(challenge.status_code, 200)
        code = challenge.json()["code"]
        wrong_code = f"{(int(code) + 1) % 10000:04d}"
        self.assertEqual(self.http.post(f"{path}/confirm", json={**version, "code": wrong_code}).status_code, 422)
        with connection(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 30)
        confirmation = {**version, "code": code}

        with patch.object(bank, "patch", side_effect=bank.BankError(500, "DEMO", "failure")):
            self.assertEqual(self.http.post(f"{path}/confirm", json=confirmation).status_code, 503)
        intermediate = self.http.get(path).json()
        self.assertEqual(intermediate["stage"], "created")
        accepted = self.http.post(f"{path}/confirm", json=version).json()
        self.assertEqual(accepted["bank_status"], 17020, accepted)
        self.assertEqual(accepted["document_id"], intermediate["document_id"])
        self.assertEqual(self.http.post(f"{path}/confirm", json=confirmation).json()["document_id"],
                         accepted["document_id"])

        with connection(self.path, write=True) as db:
            db.execute("UPDATE payment_drafts SET execute_at=0 WHERE id=?", (draft["id"],))
        payments.settle_due(self.path)
        payments.settle_due(self.path)
        self.assertEqual(self.http.get(path).json()["bank_status"], 17041)
        with connection(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 31)
            balance, _ = bank.account_state(db, 2000000020, draft["payment"]["account"])
            self.assertEqual(balance, 1_898_000)
        trace = self.http.get(f"/api/traces/{result['trace_id']}").json()
        self.assertEqual(sum(event["event"] == "payment.executed" for event in trace["events"]), 1)
        self.assertIn(500, [event.get("status") for event in trace["events"]])
        self.assertNotIn(draft["payment"]["recipient_account"], str(trace))

    def test_conflict_and_session_isolation(self):
        result = self.preview(20095197)
        self.assertEqual(result["state"], "recipient_conflict", result["message"])
        self.assertNotIn("draft", result["data"])
        explanation = self.http.post("/api/chat", json={"message": "Почему ты так решил?"}).json()
        self.assertEqual(explanation["trace_id"], result["trace_id"])

        other = self.enterContext(TestClient(self.app))
        other.post("/api/chat", json={"message": "Остаток"})
        self.assertEqual(other.get(f"/api/traces/{result['trace_id']}").status_code, 404)
        self.assertEqual(self.http.get(f"/api/traces/{result['trace_id']}").status_code, 200)
