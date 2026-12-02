import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from backend import archive
from backend.api import create_app

CLIENT = 2000000020
SOURCE = 20095193


class BankGatewayTests(unittest.TestCase):
    def start(self, failure):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db_path = root / "demo.sqlite3"
        db = sqlite3.connect(db_path)
        try:
            archive.import_archive(db)
        finally:
            db.close()
        with patch.dict(os.environ, {"VADAROD_DEMO_BANK_FAILURE": failure}):
            app = create_app(db_path, settle_delay=60)
        self.enterContext(patch("backend.chat.classify_message", return_value="history"))
        self.http = self.enterContext(TestClient(app))
        profile = self.http.post("/api/session", json={"client_id": CLIENT})
        profile.raise_for_status()
        document = self.http.get(f"/api/documents/{SOURCE}?view=demo").json()
        self.command = f"Повтори последний платёж {document['recipient_unp']} на 850 BYN"

    def preview(self):
        reply = self.http.post("/api/chat", json={"message": self.command})
        reply.raise_for_status()
        return reply.json()

    def events(self, reply):
        return self.http.get(f"/api/traces/{reply['trace_id']}").json()["events"]

    def test_read_uses_bank_http_contract_and_logs_correlation(self):
        self.start("")
        reply = self.preview()
        self.assertEqual(reply["state"], "preview", reply)
        calls = {}
        for event in self.events(reply):
            if event["event"] == "bank.call":
                UUID(event["request_id"])
                calls[event["request_id"]] = event["operation"]
            if event["event"] == "bank.result":
                self.assertEqual(calls[event["request_id"]], event["operation"])
                self.assertEqual(event["http_status"], 200)
        self.assertEqual(set(calls.values()), {"profile", "documents", "counterparties", "balance"})
        resource = f"/api/v1/clients/{CLIENT}/documents"
        self.assertEqual(self.http.get(resource).status_code, 422)
        self.assertEqual(self.http.get(resource, headers={"X-Request-ID": str(uuid4())}).status_code, 200)

    def test_patch_500_reports_the_document_and_retry_reuses_it(self):
        self.start("patch")
        reply = self.preview()
        draft = reply["data"]["draft"]
        resource = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        challenge = self.http.post(f"{resource}/signature-challenge", json=version)
        code = challenge.json()["code"]
        failed = self.http.post(f"{resource}/confirm", json={**version, "code": code})
        self.assertEqual(failed.status_code, 503)
        self.assertIn("заполнение", failed.json()["detail"])
        document_id = self.http.get(resource).json()["document_id"]
        failure, = [
            event for event in self.events(reply)
            if event["event"] == "bank.result" and event.get("code") == "DEMO_BANK_FAILURE"
        ]
        self.assertEqual(failure["operation"], "patch")
        self.assertEqual(failure["status"], 500)
        self.assertEqual(failure["document_id"], document_id)
        UUID(failure["request_id"])
        resumed = self.http.post(f"{resource}/confirm", json=version)
        self.assertEqual(resumed.json()["document_id"], document_id)
        self.assertEqual(resumed.json()["bank_status"], 17020)
        writes = [event for event in self.events(reply) if event["event"] == "bank.result"
                  and event["operation"] in {"create", "patch", "sign"}]
        self.assertEqual([event["status"] for event in writes], [201, 500, 200, 200])
        self.assertEqual({event["document_id"] for event in writes}, {document_id})

    def test_balance_500_retry_reuses_trace_and_cannot_create_a_bank_document(self):
        self.start("balance")
        reply = self.preview()
        self.assertEqual(reply["state"], "bank_error")
        failure, = [
            event for event in self.events(reply)
            if event["event"] == "bank.result" and event.get("code") == "DEMO_BANK_FAILURE"
        ]
        self.assertEqual(failure["http_status"], 500)
        self.assertEqual(failure["operation"], "balance")
        UUID(failure["request_id"])
        retried = self.http.post("/api/chat/choices", json={
            "trace_id": reply["trace_id"], "version": reply["version"], "choice": "retry",
        }).json()
        self.assertEqual(retried["state"], "preview", retried)
        self.assertEqual(retried["trace_id"], reply["trace_id"])
        self.assertEqual(len(self.http.get("/api/documents?limit=100").json()["documents"]), 6)

    def test_recovery_after_response_loss_at_each_bank_write(self):
        from backend.bank_gateway import BankGateway

        for operation, stage in (("create", "confirmed"), ("patch", "created"), ("sign", "filled")):
            with self.subTest(operation=operation):
                self.start("")
                reply = self.preview()
                draft = reply["data"]["draft"]
                resource = f"/api/drafts/{draft['id']}"
                version = {"version": draft["version"]}
                challenge = self.http.post(f"{resource}/signature-challenge", json=version)
                code = challenge.json()["code"]
                original = getattr(BankGateway, operation)
                arguments = []

                def lose_first_response(gateway, *args, **kwargs):
                    arguments.append(args[1:])  # Compare idempotency key and payload without comparing connections.
                    result = original(gateway, *args, **kwargs)
                    if len(arguments) == 1:
                        raise OSError("Учебная потеря ответа ASGI")
                    return result

                with patch.object(BankGateway, operation, lose_first_response):
                    failed = self.http.post(f"{resource}/confirm", json={**version, "code": code})
                    self.assertEqual(failed.status_code, 503)
                    intermediate = self.http.get(resource).json()
                    self.assertEqual(intermediate["stage"], stage)
                    resumed = self.http.post(f"{resource}/confirm", json=version).json()
                self.assertEqual(len(arguments), 2)
                self.assertEqual(*arguments)
                self.assertEqual(resumed["bank_status"], 17020)
                if intermediate["document_id"] is not None:
                    self.assertEqual(resumed["document_id"], intermediate["document_id"])
                self.assertEqual(len(self.http.get("/api/documents?limit=100").json()["documents"]), 7)
