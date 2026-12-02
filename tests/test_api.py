import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from fastapi.testclient import TestClient

from chat_stub import classify_message

from backend.api import create_app


class APIBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db.sqlite3"
        self.http = self.enterContext(TestClient(create_app(self.path)))

    def test_health_and_missing_import(self):
        self.assertEqual(self.http.get("/healthz").status_code, 200)
        with patch("backend.chat.classify_message", return_value="balance"):
            result = self.http.post("/api/chat", json={"message": "Сколько денег?"})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json()["detail"], "Загрузите локальный банковский архив")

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

    def test_existing_database_gains_duplicate_acknowledgment_column(self):
        from backend.storage import connection, initialize

        with connection(self.path, write=True) as db:
            db.execute("ALTER TABLE payment_drafts DROP COLUMN otp_duplicate_document_id")
        initialize(self.path)
        initialize(self.path)
        with connection(self.path) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(payment_drafts)")}
        self.assertIn("otp_duplicate_document_id", columns)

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

    def test_header_session_fallback_and_logout(self):
        from contextlib import closing
        import sqlite3
        from backend.archive import import_archive

        with closing(sqlite3.connect(self.path)) as db:
            import_archive(db)
        client = self.enterContext(TestClient(create_app(self.path)))
        started = client.post("/api/session", json={})
        self.assertEqual(started.status_code, 200)
        token = started.headers.get("X-Demo-Session")
        self.assertTrue(token)
        client.cookies.clear()

        self.assertEqual(client.get("/api/accounts").status_code, 401)
        self.assertEqual(client.get("/api/accounts", headers={"X-Demo-Session": token}).status_code, 200)
        self.assertEqual(client.post("/api/session/logout", json={}, headers={"X-Demo-Session": token}).status_code, 200)
        self.assertEqual(client.get("/api/accounts", headers={"X-Demo-Session": token}).status_code, 401)


class ArchiveFlowTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("backend.chat.classify_message", side_effect=classify_message))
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

    def test_forecast_action_requires_its_session_trace_and_version(self):
        prompt = "Хватит ли денег, если сегодня заплачу 850? Оставь 500."
        number = self.attrs[20095193]["COMMON_COLUMNS_CUSTOMER_ACCOUNT"]
        forecast = self.http.post("/api/chat", json={"message": prompt, "account": number}).json()
        self.assertEqual(forecast["state"], "forecast")
        action = {"trace_id": forecast["trace_id"], "version": forecast["version"], "operation": "compare"}
        path = "/api/chat/forecast-action"
        self.assertEqual(self.http.post(path, json={**action, "version": action["version"] + 1}).status_code, 409)
        self.assertEqual(self.http.post(path, json={**action, "amount_cents": True}).status_code, 422)
        with TestClient(self.app) as other:
            self.assertEqual(other.post("/api/session", json={}).status_code, 200)
            self.assertEqual(other.post(path, json=action).status_code, 404)

    def test_chat_model_controls_even_familiar_requests(self):
        with patch("backend.chat.classify_message", return_value="unknown"):
            result = self.http.post("/api/chat", json={"message": "Сколько денег?"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["state"], "clarification")
        self.assertFalse(result.json()["data"])

    def test_chat_fails_when_model_is_unavailable(self):
        with patch("backend.chat.classify_message", return_value=None):
            result = self.http.post("/api/chat", json={"message": "Сколько денег?"})
        self.assertEqual(result.status_code, 503)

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

    def test_expired_code_wrong_version_and_changed_balance_block_bank_write(self):
        from backend.storage import connection

        draft = self.preview(20095193)["data"]["draft"]
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        wrong_version = self.http.post(f"{path}/confirm", json={"version": draft["version"] + 1, "code": code})
        self.assertEqual(wrong_version.status_code, 409)
        with connection(self.path, write=True) as db:
            db.execute("UPDATE payment_drafts SET otp_expires_at=0 WHERE id=?", (draft["id"],))
        expired = self.http.post(f"{path}/confirm", json={**version, "code": code})
        self.assertEqual(expired.status_code, 409)
        self.assertIn("истёк", expired.json()["detail"])
        renewed = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        with connection(self.path, write=True) as db:
            db.execute("UPDATE accounts SET balance_cents=balance_cents-1, revision=revision+1 WHERE number=?",
                       (draft["payment"]["account"],))
        stale = self.http.post(f"{path}/confirm", json={**version, "code": renewed})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.http.get(path).json()["stage"], "stale")
        self.assertEqual(len(self.http.get("/api/documents?limit=100").json()["documents"]), 6)

    def test_confirm_and_cancel_have_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        draft = self.preview(20095193)["data"]["draft"]
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        start = Barrier(2)

        def post(action, body):
            start.wait(timeout=5)
            return self.http.post(f"{path}/{action}", json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            confirmation = pool.submit(post, "confirm", {**version, "code": code})
            cancellation = pool.submit(post, "cancel", version)
            signed, cancelled = confirmation.result().status_code, cancellation.result().status_code
        self.assertIn((signed, cancelled), {(200, 409), (409, 200)})
        stage = self.http.get(path).json()["stage"]
        self.assertEqual(stage, "accepted" if signed == 200 else "cancelled")
        self.assertEqual(len(self.http.get("/api/documents?limit=100").json()["documents"]),
                         7 if signed == 200 else 6)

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

    def test_chat_cancels_only_the_targeted_pending_card_and_invalidates_otp(self):
        first = self.preview(20095193)["data"]["draft"]
        second = self.preview(20095193)["data"]["draft"]
        path = f"/api/drafts/{first['id']}"
        version = {"version": first["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        target = {"draft_id": first["id"], "draft_version": first["version"]}
        answer = self.http.post("/api/chat", json={"message": "Нет, отмени.", **target}).json()
        self.assertEqual(answer["state"], "cancelled")
        self.assertEqual(answer["data"]["draft"]["id"], first["id"])
        self.assertEqual(self.http.get(f"/api/drafts/{second['id']}").json()["stage"], "awaiting_confirmation")
        self.assertEqual(self.http.post(f"{path}/confirm", json={**version, "code": code}).status_code, 409)
        trace = self.http.get(f"/api/traces/{first['trace_id']}").json()
        self.assertIn("draft.cancelled", [event["event"] for event in trace["events"]])
        self.assertFalse(any(event["event"].startswith("bank.")
                             and event.get("operation") in {"create", "patch", "sign"}
                             for event in trace["events"]))

    def test_preview_rejects_long_payment_purpose_before_sms(self):
        unp = self.attrs[20095193]["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
        message = f"Оплати 850 BYN для {unp}, назначение: " + "а" * 211
        account = self.attrs[20095193]["COMMON_COLUMNS_CUSTOMER_ACCOUNT"]
        result = self.http.post("/api/chat", json={"message": message, "account": account}).json()
        self.assertEqual(result["state"], "invalid_payment", result)
        self.assertIn("210", result["message"])
        self.assertNotIn("draft", result["data"])

    def test_empty_search_continues_with_new_period(self):
        unp = self.attrs[20095193]["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
        empty = self.http.post("/api/chat", json={"message": f"Найди платёж {unp} за 01.01.2000"}).json()
        self.assertEqual(empty["state"], "not_found")
        self.assertTrue(empty["can_continue"])
        with patch("backend.chat.classify_message", return_value="unknown"):
            result = self.http.post("/api/chat", json={
                "message": "за ноябрь 2026", "trace_id": empty["trace_id"], "version": empty["version"],
            }).json()
        self.assertEqual(result["trace_id"], empty["trace_id"])
        self.assertEqual(result["state"], "transactions", result)

    def test_balance_retry_reuses_payment_context(self):
        from backend import bank

        with patch.object(bank, "balance", side_effect=bank.BankError(502, "DEMO_READ", "failure")):
            result = self.preview(20095193)
        self.assertEqual(result["state"], "bank_error")
        self.assertTrue(result["can_continue"])
        self.assertEqual(result["data"]["options"][0]["id"], "retry")
        retried = self.http.post("/api/chat/choices", json={
            "trace_id": result["trace_id"], "version": result["version"], "choice": "retry",
        }).json()
        self.assertEqual(retried["state"], "preview", retried)
        self.assertEqual(retried["trace_id"], result["trace_id"])

    def test_counterparty_check_reads_the_local_directory_by_unp(self):
        unp = self.attrs[20095193]["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]
        with patch("backend.chat.classify_message", return_value="check_recipient"):
            question = self.http.post("/api/chat", json={"message": "Проверь контрагента по УНП"}).json()
        self.assertTrue(question["can_continue"])
        with patch("backend.chat.classify_message", return_value="unknown"):
            result = self.http.post("/api/chat", json={
                "message": unp, "trace_id": question["trace_id"], "version": question["version"],
            }).json()
        self.assertEqual(result["state"], "counterparty_check", result)
        self.assertEqual(result["data"]["recipient"]["unp"], unp)
        self.assertNotIn("draft", result["data"])

    def test_chat_explains_the_failed_read_and_preserves_bank_error_code(self):
        from unittest.mock import patch
        from backend import bank

        for operation, status, message, source in (
            ("documents", 500, "Найди последний платёж", "история документов"),
            ("balance", 502, "Сколько денег?", "остаток счёта"),
            ("balance", 504, "Сколько денег?", "остаток счёта"),
        ):
            with self.subTest(operation=operation, status=status):
                account = self.attrs[20095193][bank.ACCOUNT]
                with patch.object(bank, operation, side_effect=bank.BankError(status, "DEMO_READ", "failure")):
                    reply = self.http.post("/api/chat", json={"message": message, "account": account}).json()
                self.assertEqual(reply["state"], "bank_error")
                self.assertIn(source, reply["message"])
                self.assertNotIn("draft", reply["data"])
                why = self.http.post("/api/chat", json={"message": "Почему?"}).json()
                self.assertEqual(why["trace_id"], reply["trace_id"])
                self.assertIn({"event": "bank.result", "operation": operation,
                               "http_status": status, "code": "DEMO_READ"}, why["data"]["facts"])

    def test_chat_reports_payer_status_without_claiming_beneficiary_credit(self):
        from backend import payments
        from backend.storage import connection

        message = {"message": "Деньги уже у получателя?"}
        no_payment = self.http.post("/api/chat", json=message).json()
        self.assertIn("карточк", no_payment["message"])
        result = self.preview(20095193)
        draft = result["data"]["draft"]
        draft_path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        challenge = self.http.post(f"{draft_path}/signature-challenge", json=version).json()
        accepted = self.http.post(f"{draft_path}/confirm", json={**version, "code": challenge["code"]}).json()
        self.http.post("/api/chat", json={"message": "Да"}).raise_for_status()

        status = self.http.post("/api/chat", json=message).json()
        self.assertEqual(status["state"], "payment_status", status)
        self.assertEqual(status["trace_id"], result["trace_id"])
        self.assertIn("исполнение ещё не подтверждено", status["message"])
        self.assertIn("ручной разбор", status["message"])
        self.assertIn("5–10 минут", status["message"])
        self.assertIn("Документах", status["message"])
        summary = status["data"]["payment_status"]
        self.assertEqual(summary["bank_status"], 17020)
        self.assertEqual(summary["source"], "mock_sign")
        self.assertEqual(summary["beneficiary_credit"], "unknown")
        self.assertEqual(summary["document_id"], accepted["document_id"])
        self.assertEqual(accepted["payment_status"], summary)

        with connection(self.path, write=True) as db:
            db.execute("UPDATE payment_drafts SET execute_at=0 WHERE id=?", (draft["id"],))
        payments.settle_due(self.path)
        scoped = {**message, "trace_id": result["trace_id"]}
        status = self.http.post("/api/chat", json=scoped).json()
        self.assertIn("на стороне плательщика", status["message"])
        self.assertIn("зачислении получателю", status["message"])
        self.assertIn("сверку", status["message"])
        summary = status["data"]["payment_status"]
        self.assertEqual(summary["bank_status"], 17041)
        self.assertEqual(summary["source"], "payer_document")
        self.assertEqual(summary["beneficiary_credit"], "unknown")
        explanation = self.http.post("/api/chat", json={"message": "Почему?"}).json()
        self.assertEqual(explanation["data"]["payment_status"], summary)

        other = self.enterContext(TestClient(self.app))
        other.post("/api/session", json={}).raise_for_status()
        self.assertEqual(other.post("/api/chat", json=scoped).status_code, 404)

    def test_settlement_observes_bank_decline_without_reporting_execution(self):
        from backend import payments
        from backend.storage import connection

        result = self.preview(20095193)
        draft = result["data"]["draft"]
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        accepted = self.http.post(f"{path}/confirm", json={**version, "code": code}).json()
        with connection(self.path, write=True) as db:
            db.execute("UPDATE payment_drafts SET execute_at=0 WHERE id=?", (draft["id"],))
        payments.settle_due(self.path, declined=True)
        status = self.http.post("/api/chat", json={"message": "Какой статус платежа?"}).json()
        self.assertEqual(status["state"], "payment_status", status)
        summary = status["data"]["payment_status"]
        self.assertEqual(summary["stage"], "declined")
        self.assertEqual(summary["source"], "payer_document")
        self.assertIsNone(summary["bank_status"])
        self.assertIn("отклонён", status["message"])
        document_id = accepted["document_id"]
        source = self.http.get(f"/api/documents/{document_id}").json()
        reason = source["status"]["businessDescription"]
        self.assertTrue(reason)
        document = self.http.get(f"/api/documents/{document_id}?view=demo").json()
        self.assertTrue(document["declined"])
        self.assertEqual(document["business_description"], reason)
        filtered = self.http.get("/api/documents", params={"declined": True, "limit": 1}).json()
        self.assertEqual(filtered["documents"], [document])
        self.assertIsNone(filtered["next_offset"])
        self.assertEqual(summary["business_description"], reason)
        self.assertIn(reason, status["message"])
        self.assertIn("Сверьте реквизиты", status["message"])
        restored = self.http.get(path).json()
        self.assertEqual(restored["payment_status"], summary)
        self.assertEqual(restored["business_description"], reason)
        repeated = self.http.post(f"{path}/confirm", json={**version, "code": code}).json()
        self.assertEqual(repeated["document_id"], document_id)
        self.assertEqual(repeated["stage"], "declined")
        with connection(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM movements").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)
        trace = self.http.get(f"/api/traces/{result['trace_id']}").json()
        self.assertEqual(trace["payment_status"], summary)
        self.assertTrue(any(event["event"] == "sign.accepted" and event["bank_status"] == 17020
                            and event["document_id"] == document_id for event in trace["events"]))
        self.assertTrue(any(event["event"] == "payment.declined" and event["document_id"] == accepted["document_id"]
                            for event in trace["events"]))

    def test_second_signature_response_does_not_schedule_execution(self):
        from unittest.mock import patch
        from backend import bank
        from backend.storage import connection

        result = self.preview(20095193)
        draft = result["data"]["draft"]
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        with patch.object(bank, "sign", return_value={"status": {"id": 17015}}):
            accepted = self.http.post(f"{path}/confirm", json={**version, "code": code}).json()
        self.assertEqual(accepted["stage"], "awaiting_second_signature")
        self.assertEqual(accepted["bank_status"], 17015)
        with connection(self.path) as db:
            self.assertIsNone(db.execute("SELECT execute_at FROM payment_drafts WHERE id=?",
                                         (draft["id"],)).fetchone()[0])
        status = self.http.post("/api/chat", json={"message": "Дошёл ли платёж?"}).json()
        self.assertIn("вторую подпись", status["message"])
