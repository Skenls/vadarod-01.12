from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import payments
from chat_stub import classify_message

from backend.api import COOKIE, create_app
from backend.archive import import_archive
from backend.storage import connection


class DemoIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("backend.chat.classify_message", side_effect=classify_message))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            import_archive(db)
        self.app = create_app(self.path, settle_delay=60)
        self.http = self.enterContext(TestClient(self.app))

    def test_session_switch_and_logout_revoke_old_cookies(self):
        self.assertEqual(self.http.get("/api/session").status_code, 401)
        scoped_chat = {"message": "Сколько денег?", "client_id": 2000000020}
        self.assertEqual(self.http.post("/api/chat", json=scoped_chat).status_code, 401)
        response = self.http.post("/api/session", json={})
        self.assertEqual(response.status_code, 200)
        profile = response.json()["profile"]
        self.assertEqual(profile["id"], 2000000020)
        self.assertTrue(profile["is_ip"])
        self.assertNotIn("lawAddress", profile)
        self.assertEqual(len(response.json()["profiles"]), 10)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=strict", response.headers["Set-Cookie"])
        initial_cookie = self.http.cookies.get(COOKIE)
        reselected = self.http.post("/api/session", json={"client_id": profile["id"]})
        self.assertNotIn("Set-Cookie", reselected.headers)
        self.assertEqual(self.http.post("/api/session", json={"client_id": 1}).status_code, 404)
        self.assertEqual(self.http.get("/api/session").json()["profile"], profile)
        switched = self.http.post("/api/session", json={"client_id": 2000000024})
        self.assertEqual(switched.json()["profile"]["id"], 2000000024)
        self.assertNotEqual(self.http.cookies.get(COOKIE), initial_cookie)
        self.assertEqual(self.http.get("/api/accounts").json()["accounts"], [])
        self.assertEqual(self.http.get("/api/documents/20095193").status_code, 404)
        self.assertEqual(self.http.post("/api/chat", json=scoped_chat).status_code, 409)
        replay = self.enterContext(TestClient(self.app, cookies={COOKIE: initial_cookie}))
        self.assertEqual(replay.get("/api/session").status_code, 401)
        logout_cookie = self.http.cookies.get(COOKIE)
        self.assertTrue(self.http.post("/api/session/logout", json={}).json()["simulation"])
        self.assertEqual(self.http.get("/api/session").status_code, 401)
        replay.cookies.set(COOKIE, logout_cookie)
        self.assertEqual(replay.get("/api/session").status_code, 401)

    def test_accounts_live_and_documents_paginated(self):
        self.http.post("/api/session", json={}).raise_for_status()
        accounts = self.http.get("/api/accounts").json()["accounts"]
        self.assertEqual(len(accounts), 2)
        first = next(account for account in accounts if account["balance_cents"] == 1_983_000)
        self.assertEqual(first["currency"], "BYN")
        with connection(self.path, write=True) as db:
            db.execute("UPDATE accounts SET balance_cents=0 WHERE client_id=? AND number=?",
                       (2000000020, first["number"]))
        balances = {account["number"]: account["balance_cents"]
                    for account in self.http.get("/api/accounts").json()["accounts"]}
        self.assertEqual(balances[first["number"]], 0)

        page = self.http.get("/api/documents", params={"limit": 1}).json()
        self.assertEqual(page["next_offset"], 1)
        second = self.http.get("/api/documents", params={"limit": 1, "offset": 1}).json()
        self.assertNotEqual(page["documents"][0]["id"], second["documents"][0]["id"])
        all_docs = self.http.get("/api/documents", params={"limit": 100}).json()
        self.assertIsNone(all_docs["next_offset"])
        source = next(doc for doc in all_docs["documents"] if doc["id"] == 20095193)
        self.assertEqual(source["amount_cents"], 84_050)
        self.assertEqual(source["execution_date"], "2026-11-12")
        self.assertEqual(source["status_id"], 17041)
        self.assertNotIn("attributes", source)
        self.assertIn("attributes", self.http.get("/api/documents/20095193").json())
        self.assertEqual(self.http.get("/api/documents/20095193?view=demo").json(), source)

    def test_drafts_only_list_entries_from_current_session(self):
        self.http.post("/api/session", json={}).raise_for_status()
        clarify = self.http.post("/api/chat", json={"message": "Переведи денег"}).json()
        self.assertTrue(clarify["can_continue"])
        source = self.http.get("/api/documents/20095193").json()
        unp = next(field["value"] for field in source["attributes"]
                   if field["enumName"] == "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER")
        response = self.http.post("/api/chat", json={"message": f"Повтори последний платёж {unp}"})
        draft = response.json()["data"]["draft"]
        self.assertFalse(response.json()["can_continue"])
        challenge = self.http.post(f"/api/drafts/{draft['id']}/signature-challenge",
                                   json={"version": draft["version"]})
        self.assertEqual(challenge.status_code, 200)
        listed = self.http.get("/api/drafts").json()["drafts"]
        self.assertEqual([item["id"] for item in listed], [draft["id"]])
        self.assertNotIn("code", listed[0])

        isolated = self.enterContext(TestClient(self.app))
        isolated.post("/api/session", json={}).raise_for_status()
        self.assertEqual(isolated.get("/api/drafts").json()["drafts"], [])
        self.assertEqual(isolated.get(f"/api/drafts/{draft['id']}").status_code, 404)

        confirmed = self.http.post(f"/api/drafts/{draft['id']}/confirm", json={
            "version": draft["version"], "code": challenge.json()["code"],
        }).json()
        self.assertEqual(confirmed["bank_status"], 17020)
        with connection(self.path, write=True) as db:
            db.execute("UPDATE payment_drafts SET execute_at=0 WHERE id=?", (draft["id"],))
        payments.settle_due(self.path)
        docs = self.http.get("/api/documents", params={"limit": 100}).json()["documents"]
        document = next(item for item in docs if item["id"] == confirmed["document_id"])
        self.assertEqual(document["status_id"], 17041)
        self.assertRegex(document["document_date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(document["execution_date"], r"^\d{4}-\d{2}-\d{2}$")

    def test_dev_origin_must_use_same_loopback_host(self):
        http = self.enterContext(TestClient(self.app, base_url="http://localhost:8000"))
        origin = "http://localhost:8081"
        preflight = http.options("/api/session", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], origin)
        self.assertEqual(preflight.headers["Access-Control-Allow-Credentials"], "true")
        session = http.post("/api/session", json={}, headers={"Origin": origin})
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session.headers["Access-Control-Allow-Origin"], origin)
        for forbidden in ("http://127.0.0.1:8081", "http://localhost:8082", "https://outside.example"):
            result = http.post("/api/session", json={}, headers={"Origin": forbidden})
            self.assertEqual(result.status_code, 403)
