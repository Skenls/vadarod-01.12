import json
import sqlite3
import unittest
from datetime import date

from backend import archive, bank, chat
from backend.archive import import_archive


CLIENT = 2000000020
TODAY = date(2026, 12, 1)
PROMPT = "Хватит ли до 8 декабря, если сегодня заплачу 850? Оставь 500."


class ForecastHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        import_archive(self.db)
        template = bank.document(self.db, CLIENT, 20095193)
        attrs = {item["enumName"]: item["value"] for item in template["attributes"]}
        self.account = attrs[bank.ACCOUNT]
        self.unp = "123456789"
        self.history_ids = [
            self.insert_document(21000001, "2026-09-04"),
            self.insert_document(21000002, "2026-10-04"),
            self.insert_document(21000003, "2026-11-05"),
        ]

    def insert_document(self, document_id, day, *, status=17041, **updates):
        document = bank.document(self.db, CLIENT, 20095193)
        document["id"] = document_id
        document["status"]["id"] = status
        values = {item["enumName"]: item["value"] for item in document["attributes"]}
        values.update({
            bank.DOC_DATE: day,
            bank.EXECUTED: day if status == 17041 else None,
            bank.AMOUNT: "315.75",
            "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER": self.unp,
            "PAYMENT_PURPOSE": "Учебная серия: аренда",
            **updates,
        })
        document["attributes"] = [{"enumName": key, "value": value} for key, value in values.items()]
        self.db.execute(
            "INSERT INTO documents VALUES (?, ?, 'PAYDOCBY', ?, ?, 0, ?)",
            (document_id, CLIENT, status, day, json.dumps(document)),
        )
        return document_id

    def send(self, message=PROMPT, **options):
        return chat.handle_chat(
            self.db, CLIENT, message, today=TODAY, account=self.account,
            intent="forecast" if message else None, **options,
        )

    def test_requires_confirmation_and_preserves_auditable_sources(self):
        preview = self.send()
        self.assertEqual(preview["state"], "forecast")
        self.assertIsNone(preview["data"]["conditional"])
        self.assertEqual(preview["data"]["known_expenses_cents"], 0)
        self.assertEqual(preview["data"]["recurring_status"], "proposed")
        estimate, = preview["data"]["recurring_estimates"]
        self.assertEqual(estimate["date"], "2026-12-04")
        self.assertEqual(estimate["amount_cents"], 31_575)
        self.assertEqual([source["document_id"] for source in estimate["source_documents"]], self.history_ids)

        confirmed = self.send("", context=preview["context"], choice="include_recurring")
        self.assertEqual(confirmed["data"]["recurring_status"], "included")
        self.assertEqual(confirmed["data"]["conditional"]["horizon_balance_cents"], 1_866_425)
        self.assertEqual(confirmed["data"]["base_horizon_balance_cents"], 1_898_000)
        self.assertIsNone(confirmed["forecast_events"])
        calculation = next(fact for fact in confirmed["facts"] if fact["event"] == "forecast.calculated")
        self.assertEqual(calculation["recurring_estimates"], [estimate])
        self.assertNotIn("pending", confirmed["context"])

        skipped = self.send("", context=preview["context"], choice="skip_recurring")
        self.assertIsNone(skipped["data"]["conditional"])
        self.assertNotIn("pending", skipped["context"])

    def test_skip_recurrence_already_covered_by_calendar_or_explicit_repeat(self):
        planned = self.send(PROMPT + " 5 декабря расход 315,75.")
        self.assertNotIn("recurring_estimates", planned["data"])
        self.assertEqual(planned["data"]["known_expenses_cents"], 31_575)
        repeated = self.send(f"Прогноз до 8 декабря, если повторю платёж {self.unp} 4 декабря")
        self.assertNotIn("recurring_estimates", repeated["data"])
        self.assertEqual(repeated["data"]["conditional"]["trajectory"][-1]["source"], "assumed_repeat")

    def test_current_reservation_suppresses_duplicate_estimate(self):
        document_id = self.insert_document(21000004, "2026-12-01", status=17020)
        self.db.execute("INSERT INTO reservations VALUES (?, ?, ?, ?)", (document_id, CLIENT, self.account, 31_575))
        forecast = self.send()
        self.assertEqual(forecast["data"]["balance_cents"], 1_951_425)
        self.assertNotIn("recurring_estimates", forecast["data"])

    def test_choice_does_not_apply_an_estimate_that_changed_since_preview(self):
        preview = self.send()
        self.insert_document(21000004, "2026-12-01")
        result = self.send("", context=preview["context"], choice="include_recurring")
        self.assertIsNone(result["data"]["conditional"])
        self.assertNotIn("recurring_estimates", result["data"])
        self.assertIn("Данные для оценки изменились", result["message"])

    def test_scope_and_expired_series(self):
        for today, prompt in (
            (TODAY, "Прогноз до 2 декабря"),
            (date(2026, 12, 5), "Прогноз до 8 декабря"),
        ):
            with self.subTest(today=today):
                result = chat.handle_chat(
                    self.db, CLIENT, prompt, today=today, account=self.account, intent="forecast",
                )
                self.assertNotIn("recurring_estimates", result["data"])

        self.db.execute("DELETE FROM documents WHERE id=?", (self.history_ids[1],))
        self.assertNotIn("recurring_estimates", self.send()["data"])

    def test_demo_seed_keeps_original_profile_and_works_late_in_month(self):
        self.db.commit()
        today = date(2026, 12, 31)
        seeded = archive.seed_forecast_demo(self.db, today=today)
        self.assertEqual(archive.seed_forecast_demo(self.db, today=today), seeded)
        self.assertEqual(len(bank.documents(self.db, CLIENT)), 9)

        forecast = chat.handle_chat(
            self.db, seeded["client_id"], f"Прогноз до {seeded['expected_date']}",
            today=today, intent="forecast",
        )
        self.assertEqual(forecast["data"]["recurring_status"], "proposed")
        self.assertEqual(forecast["data"]["recurring_estimates"][0]["date"], "2027-01-05")
