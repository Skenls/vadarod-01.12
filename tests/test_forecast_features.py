import json
import sqlite3
import unittest
from datetime import date
from unittest.mock import patch

from backend import bank, chat
from backend.archive import import_archive


CLIENT = 2000000020
TODAY = date(2026, 12, 1)
PROMPT = ("Хватит ли до 8 декабря, если сегодня заплачу 850? Оставь 500. "
          "4 декабря расход 17 900; 6 декабря поступление 1000; 8 декабря расход 1300.")


class ForecastActionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        import_archive(self.db)
        document = bank.document(self.db, CLIENT, 20095193)
        self.account = next(field["value"] for field in document["attributes"] if field["enumName"] == bank.ACCOUNT)
        self.forecast = chat.handle_chat(
            self.db, CLIENT, PROMPT, today=TODAY, account=self.account, intent="forecast",
        )

    def apply(self, operation, *, previous=None, **fields):
        previous = previous or self.forecast
        return chat.handle_chat(
            self.db, CLIENT, "", today=TODAY,
            context=previous["context"], forecast_events={self.account: previous["forecast_events"]},
            forecast_action={"operation": operation, **fields},
        )

    def test_edit_and_remove_recalculate_and_do_not_restore_old_message_entries(self):
        first = self.forecast["data"].get("plan_events", [])
        self.assertEqual(len(first), 3)
        edited = self.apply("update", event_id=first[0]["id"], date="2026-12-05", amount_cents=1_780_000)
        self.assertEqual(edited["data"]["plan_events"][0]["id"], first[0]["id"])
        self.assertEqual(edited["data"]["plan_events"][0]["date"], "2026-12-05")
        self.assertEqual(edited["data"]["max_payment_cents"], 23_000)
        removed = self.apply("remove", previous=edited, event_id=first[2]["id"])
        self.assertEqual(len(removed["forecast_events"]), 2)
        self.assertEqual(removed["data"]["max_payment_cents"], 153_000)
        self.assertNotIn("draft", removed)

    def test_compare_uses_same_plan_and_separates_expected_receipt(self):
        self.assertIn("context", self.forecast)
        self.assertEqual(self.forecast["data"]["today"], TODAY.isoformat())
        result = self.apply("compare", date="2026-12-07", amount_cents=85_000)
        comparison = result["data"]["comparison"]
        self.assertEqual(comparison["today"]["first_reserve_shortfall_date"], "2026-12-08")
        self.assertEqual(comparison["later"]["first_reserve_shortfall_date"], "2026-12-08")
        self.assertEqual(comparison["today"]["horizon_balance_cents"], -22_000)
        self.assertEqual(comparison["later"]["horizon_balance_cents"], -22_000)
        self.assertEqual(comparison["conditional_later"]["horizon_balance_cents"], 78_000)
        future_payment = next(row for row in comparison["later"]["trajectory"] if row["kind"] == "new_payment")
        self.assertEqual(future_payment["date"], "2026-12-07")
        self.assertNotIn("draft", result)

    def test_prepare_uses_fresh_balance_and_an_explicit_amount(self):
        recipients = self.forecast["data"].get("forecast_recipients", [])
        self.assertTrue(recipients)
        fields = {"recipient_id": recipients[0]["id"], "amount_cents": 13_000, "purpose": "Оплата поставки"}
        self.db.execute("UPDATE accounts SET balance_cents=1973000 WHERE number=?", (self.account,))
        blocked = self.apply("prepare", **fields)
        self.assertEqual(blocked["state"], "forecast")
        self.assertEqual(blocked["data"]["max_payment_cents"], 3_000)
        self.assertNotIn("draft", blocked)
        self.assertIn("Изменились", blocked["message"])

        updated_fields = {**fields, "amount_cents": 3_000}
        prepared = self.apply("prepare", previous=blocked, **updated_fields)
        self.assertEqual(prepared["state"], "preview", prepared)
        self.assertEqual(prepared["draft"]["amount_cents"], 3_000)
        self.assertEqual(prepared["draft"]["balance_cents"], 1_973_000)
        self.assertEqual(prepared["draft"]["reserve_cents"], 50_000)
        self.assertTrue(any(fact["event"] == "forecast.prepare" for fact in prepared["facts"]))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 30)

    def test_prepare_with_changes_to_plan_rechecks_and_blocks_stale_limit(self):
        edited = self.apply("update", event_id=self.forecast["data"]["plan_events"][0]["id"],
                            date="2026-12-04", amount_cents=1_800_000)
        prior_with_new_plan = {**self.forecast, "forecast_events": edited["forecast_events"]}
        recipient = self.forecast["data"]["forecast_recipients"][0]["id"]
        blocked = self.apply("prepare", previous=prior_with_new_plan, recipient_id=recipient,
                             amount_cents=13_000, purpose="Оплата поставки")
        self.assertEqual(blocked["data"]["max_payment_cents"], 3_000)
        self.assertIn("строки плана", blocked["message"])
        self.assertNotIn("draft", blocked)

    def test_stale_plan_card_cannot_remove_row_updated_from_another_trace(self):
        event = self.forecast["data"]["plan_events"][0]
        edited = self.apply("update", event_id=event["id"], date="2026-12-05", amount_cents=1_780_000)
        stale = {**self.forecast, "forecast_events": edited["forecast_events"]}
        result = self.apply("remove", previous=stale, event_id=event["id"])
        self.assertIn("Строка изменилась", result["message"])
        self.assertEqual(result["data"]["plan_events"][0]["amount_cents"], 1_780_000)

    def test_changed_directory_requires_new_explicit_recipient_selection(self):
        recipient = self.forecast["data"]["forecast_recipients"][0]["id"]
        row_id, payload = self.db.execute(
            "SELECT id, payload FROM counterparties WHERE client_id=? ORDER BY id LIMIT 1", (CLIENT,),
        ).fetchone()
        details = json.loads(payload)
        self.assertEqual(details["counterparty_id"], recipient)
        details["name"] += " (новое наименование)"
        self.db.execute("UPDATE counterparties SET payload=? WHERE client_id=? AND id=?",
                        (json.dumps(details), CLIENT, row_id))
        stale = self.apply("prepare", recipient_id=recipient, amount_cents=13_000, purpose="Оплата поставки")
        self.assertIn("Реквизиты получателя изменились", stale["message"])
        self.assertNotIn("draft", stale)
        updated = self.apply("prepare", previous=stale, recipient_id=recipient,
                             amount_cents=13_000, purpose="Оплата поставки")
        self.assertEqual(updated["draft"]["recipient_name"], details["name"])

    def test_bank_read_retry_retains_structured_prepare_fields(self):
        recipient = self.forecast["data"]["forecast_recipients"][0]["id"]
        for operation in ("profile", "documents", "balance"):
            with self.subTest(operation=operation):
                with patch.object(bank, operation, side_effect=bank.BankError(503, "BANK_DOWN", "Ошибка")):
                    unavailable = self.apply("prepare", recipient_id=recipient, amount_cents=13_000,
                                             purpose="Оплата поставки")
                self.assertEqual(unavailable["state"], "bank_error")
                ready = chat.handle_chat(
                    self.db, CLIENT, "", today=TODAY, context=unavailable["context"], choice="retry",
                    forecast_events={self.account: self.forecast["forecast_events"]},
                )
                self.assertEqual(ready["state"], "preview")
                self.assertEqual(ready["draft"]["amount_cents"], 13_000)

    def test_unknown_ceiling_does_not_count_expected_receipt_or_schedule_future_payment(self):
        forecast = chat.handle_chat(
            self.db, CLIENT, "Прогноз до 8 декабря. Оставь 500. 6 декабря поступит 1000.",
            today=TODAY, account=self.account, intent="forecast",
        )
        self.assertIsNone(forecast["data"]["max_payment_cents"])
        self.assertEqual(forecast["data"]["conditional"]["horizon_balance_cents"], 2_083_000)
        args = {
            "recipient_id": forecast["data"]["forecast_recipients"][0]["id"],
            "amount_cents": 1_940_000, "purpose": "Оплата поставки",
        }
        blocked = self.apply("prepare", previous=forecast, **args)
        self.assertNotIn("draft", blocked)
        self.assertIn("Предел на период неизвестен", blocked["message"])
        args["amount_cents"] = 1_900_000
        future = self.apply("prepare", previous=forecast, date="2026-12-06", **args)
        self.assertNotIn("draft", future)
        affordable_today = self.apply("prepare", previous=forecast, **args)
        self.assertNotIn("draft", affordable_today)

    def test_comparison_delays_reserve_shortfall_and_keeps_same_end_balance(self):
        forecast = chat.handle_chat(
            self.db, CLIENT,
            "Прогноз до 8 декабря. Оставь 900. 4 декабря расход 18900; 6 декабря поступит 1000.",
            today=TODAY, account=self.account, intent="forecast",
        )
        result = self.apply("compare", previous=forecast, date="2026-12-07", amount_cents=53_000)
        comparison = result["data"]["comparison"]
        self.assertEqual(comparison["today"]["first_reserve_shortfall_date"], "2026-12-04")
        self.assertEqual(comparison["later"]["first_reserve_shortfall_date"], "2026-12-07")
        self.assertIsNone(comparison["conditional_later"]["first_reserve_shortfall_date"])
        self.assertEqual(comparison["today"]["horizon_balance_cents"], comparison["later"]["horizon_balance_cents"])
