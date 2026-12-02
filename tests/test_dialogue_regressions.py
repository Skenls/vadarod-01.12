from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import archive, bank, chat
from backend.api import create_app


class DialogueRegressions(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        archive.import_archive(self.db)
        self.client = 2000000020
        self.today = date(2026, 12, 2)
        source = chat._decode(bank.document(self.db, self.client, 20095193), self.today)
        self.account = source["payer_account"]
        self.unp = source["unp"]

    def message(self, message, intent, previous=None):
        return chat.handle_chat(
            self.db, self.client, message, today=self.today, account=self.account,
            intent=intent, context=previous.get("context") if previous else None,
        )

    def test_purpose_and_amount_in_separate_turns(self):
        prior = self.message(f"Оплати для {self.unp}, назначение: НДС не облагается", "saved_recipient")
        self.assertIn("сумму", prior["message"])
        result = self.message("850 BYN", "unknown", prior)
        self.assertEqual(result["draft"]["amount_cents"], 85_000)
        self.assertEqual(result["draft"]["purpose"], "НДС не облагается")

    def test_recipient_after_purpose(self):
        prior = self.message("Оплати 850 BYN, назначение: Оплата по договору", "saved_recipient")
        result = self.message(f"для {self.unp}", "continue", prior)
        self.assertEqual(result["draft"]["recipient_unp"], self.unp)

    def test_colloquial_transfer_asks_only_for_purpose_then_keeps_amount(self):
        first = self.message("Давай на бета переводить 1500р", "saved_recipient")
        self.assertEqual(first["message"], "За что платёж?")
        result = self.message("Оплата услуг по договору № 45", "continue", first)
        self.assertEqual(result["state"], "preview", result)
        self.assertEqual(result["draft"]["recipient_name"], "ООО Бета")
        self.assertEqual(result["draft"]["amount_cents"], 150_000)
        self.assertEqual(result["draft"]["purpose"], "Оплата услуг по договору № 45")

    def test_saved_recipient_and_rubles_in_combined_followup(self):
        first = self.message("Переведи денег", "saved_recipient")
        result = self.message("Ооо бета, 100р, назначение: приколы", "saved_recipient", first)
        self.assertEqual(result["state"], "preview", result)
        self.assertEqual(result["draft"]["amount_cents"], 10_000)
        self.assertEqual(result["draft"]["purpose"], "приколы")

    def test_inline_purpose_without_label(self):
        result = self.message("Переведи 1500р Бете за услуги по договору № 45", "saved_recipient")
        self.assertEqual(result["state"], "preview", result)
        self.assertEqual(result["draft"]["amount_cents"], 150_000)
        self.assertEqual(result["draft"]["purpose"], "за услуги по договору № 45")
        for unsafe in (
            "Давай на Бета переводить 1500р завтра",
            "Переведи 1500р Бете за услуги, а потом 1000р",
            "Переведи 1500р Бете за услуги и 1000р Альфе",
        ):
            self.assertNotIn("draft", self.message(unsafe, "saved_recipient"))

    def test_digits_of_unp_do_not_become_payment_amount(self):
        prior = self.message("Переведи денег", "saved_recipient")
        result = self.message(self.unp, "unknown", prior)
        self.assertIn("сумму", result["message"])
        self.assertNotIn("получателя", result["message"])

    def test_amount_correction_replaces_previous_amount(self):
        prior = self.message(f"Повтори платёж {self.unp} на -850 BYN", "history")
        self.assertEqual(prior["state"], "clarification")
        result = self.message("850 BYN", "continue", prior)
        self.assertEqual(result["draft"]["amount_cents"], 85_000)

    def test_numeric_precision_correction_keeps_recipient_and_purpose(self):
        prior = self.message(f"Оплати 850,123 BYN для {self.unp}, назначение: Оплата по Договору", "saved_recipient")
        self.assertEqual(prior["state"], "clarification")
        result = self.message("850 BYN", "continue", prior)
        self.assertEqual(result["draft"]["amount_cents"], 85_000)
        self.assertEqual(result["draft"]["recipient_unp"], self.unp)
        self.assertEqual(result["draft"]["purpose"], "Оплата по Договору")

    def test_repeat_accepts_new_search_period_and_source_date(self):
        prior = self.message(f"Повтори платёж {self.unp} за январь 2020", "history")
        self.assertEqual(prior["state"], "not_found")
        result = self.message("за ноябрь 2026", "continue", prior)
        self.assertEqual(result["draft"]["source_document_id"], 20095193)
        exact = self.message(f"Повтори платёж {self.unp} от 12.11.2026", "history")
        self.assertEqual(exact["draft"]["source_document_id"], 20095193)
        future = self.message(f"Повтори платёж {self.unp} на 12.12.2026", "history")
        self.assertNotIn("draft", future)

    def test_repeat_allows_explicit_purpose_override(self):
        result = self.message(
            "Повтори последний платёж ООО Бета, но на 1000 рублей, назначение: оплата за услуги",
            "history",
        )
        self.assertEqual(result["state"], "preview")
        self.assertEqual(result["draft"]["amount_cents"], 100_000)
        self.assertEqual(result["draft"]["purpose"], "оплата за услуги")

    def test_repeat_matches_declined_recipient_and_source_date(self):
        matched = self.message("Повтори платёж Альфе за 12.11.2026", "history")
        self.assertEqual(matched["state"], "preview")
        self.assertEqual(matched["draft"]["source_document_id"], 20095193)
        empty = self.message("Повтори платёж Альфе за 01.12.2026", "history")
        self.assertEqual(empty["state"], "not_found")
        refined = self.message("за ноябрь 2026", "continue", empty)
        self.assertEqual(refined["state"], "preview")
        self.assertEqual(refined["draft"]["source_document_id"], 20095193)

    def test_search_period_without_counterparty(self):
        result = self.message("Найди платёж за ноябрь", "find_transactions")
        self.assertNotEqual(result["state"], "not_found")
        plural = self.message("Покажи все платежи за ноябрь", "find_transactions")
        self.assertNotEqual(plural["state"], "not_found")
        latest = self.message("Найди последний платёж", "find_transactions")
        self.assertEqual(latest["state"], "transactions")

    def test_client_without_accounts_explains_gap_without_error(self):
        for intent, prompt in (
            ("balance", "Сколько сейчас на счёте?"),
            ("forecast", "Хватит ли до конца месяца?"),
        ):
            with self.subTest(intent=intent):
                reply = chat.handle_chat(self.db, 2000000024, prompt, today=self.today, intent=intent)
                self.assertEqual(reply["state"], "no_accounts")
                self.assertNotIn("draft", reply)

    def test_multi_account_counterparty_disambiguation_t5(self):
        first = chat.handle_chat(
            self.db, 2000000030, "Оплати 500 BYN для ООО АСТРА, назначение: Оплата",
            today=self.today, intent="saved_recipient",
        )
        self.assertEqual(first["state"], "clarification")
        options = first["data"]["options"]
        self.assertEqual(len(options), 2)
        second = chat.handle_chat(
            self.db, 2000000030, "", today=self.today, context=first["context"], choice=options[0]["id"],
        )
        self.assertEqual(second["state"], "clarification")
        self.assertEqual(len(second["data"]["options"]), 4)
        funded_suffix = next(
            row[0][-4:]
            for row in self.db.execute(
                "SELECT number FROM accounts WHERE client_id=2000000030 AND balance_cents IS NOT NULL"
            )
        )
        account_choice = next(
            item["id"] for item in second["data"]["options"] if item["label"].endswith(funded_suffix)
        )
        final = chat.handle_chat(
            self.db, 2000000030, "", today=self.today, context=second["context"], choice=account_choice,
        )
        self.assertEqual(final["state"], "preview")
        self.assertEqual(final["draft"]["recipient_id"], options[0]["id"])


class DialogueHTTPRegressions(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / "demo.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            archive.import_archive(db)
            self.unp = chat._decode(bank.document(db, 2000000020, 20095193), date.today())["unp"]
        self.http = self.enterContext(TestClient(create_app(path)))
        self.http.post("/api/session", json={}).raise_for_status()

    def post_chat(self, message, intent, **fields):
        with patch("backend.chat.classify_message", return_value=intent):
            return self.http.post("/api/chat", json={"message": message, **fields})

    def test_explicit_cancellation_bypasses_model_and_unrelated_pending_trace(self):
        draft = self.post_chat(f"Повтори платёж {self.unp}", "history").json()["data"]["draft"]
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        code = self.http.post(f"{path}/signature-challenge", json=version).json()["code"]
        pending = self.post_chat("Переведи денег", "saved_recipient").json()
        cancelled = self.post_chat(
            "Нет", None, draft_id=draft["id"], draft_version=draft["version"],
            trace_id=pending["trace_id"], version=pending["version"],
        )
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["state"], "cancelled")
        self.assertEqual(self.http.post(f"{path}/confirm", json={**version, "code": code}).status_code, 409)

    def test_new_request_does_not_change_previous_clarification_trace(self):
        pending = self.post_chat("Переведи денег", "saved_recipient").json()
        previous_id = pending["trace_id"]
        current = self.post_chat(
            "Какой баланс?", "balance", trace_id=previous_id, version=pending["version"],
        ).json()
        self.assertNotEqual(current["trace_id"], previous_id)
        why = self.post_chat("Почему?", "explain", trace_id=previous_id).json()
        self.assertIn("сохранённого получателя", why["message"])
        self.assertNotIn("balance", [fact.get("intent") for fact in why["data"]["facts"]])

    def test_failed_model_request_has_a_separate_explanation(self):
        first = self.post_chat("Переведи денег", "saved_recipient").json()
        failure = self.post_chat("Сколько на счёте?", None)
        self.assertEqual(failure.status_code, 503)
        why = self.post_chat("Почему?", None).json()
        self.assertNotEqual(why["trace_id"], first["trace_id"])
        self.assertEqual(why["state"], "explanation")
        self.assertIn("Локальная модель не ответила", why["message"])

    def test_forecast_explanation_keeps_missing_plan_visible(self):
        accounts = self.http.get("/api/accounts").json()["accounts"]
        account = next(item["number"] for item in accounts if item["balance_cents"] == 1_983_000)
        result = self.post_chat("Хватит ли до конца месяца, если сегодня заплачу 850 BYN?", "forecast", account=account).json()
        self.assertEqual(result["state"], "forecast", result)
        why = self.post_chat("Почему?", "explain", trace_id=result["trace_id"]).json()
        self.assertEqual(why["state"], "explanation")
        self.assertIn("нет известных плановых списаний", why["message"])
        fact = next(fact for fact in why["data"]["facts"] if fact.get("event") == "forecast.calculated")
        self.assertEqual(fact["after_cents"], 1_898_000)
        self.assertEqual(fact["calendar_status"], "unavailable")

    def test_context_reply_preserves_amount_when_model_repeats_payment_intent(self):
        first = self.post_chat("Переведи денег", "saved_recipient").json()
        amount = self.post_chat("850 BYN", "unknown", trace_id=first["trace_id"], version=first["version"]).json()
        self.assertEqual(amount["trace_id"], first["trace_id"])
        completed = self.post_chat(
            f"для {self.unp}, назначение: Оплата по договору", "saved_recipient",
            trace_id=amount["trace_id"], version=amount["version"],
        ).json()
        self.assertEqual(completed["trace_id"], first["trace_id"])
        self.assertEqual(completed["state"], "clarification")
        choice = completed["data"]["options"][0]["id"]
        preview = self.http.post("/api/chat/choices", json={
            "trace_id": completed["trace_id"], "version": completed["version"], "choice": choice,
        }).json()
        self.assertEqual(preview["state"], "preview")
        self.assertEqual(preview["data"]["draft"]["payment"]["amount_cents"], 85_000)
        self.assertEqual(preview["data"]["draft"]["payment"]["purpose"], "Оплата по договору")
