import json
import sqlite3
import unittest
from datetime import date
from unittest.mock import patch

from backend import bank, chat
from backend.archive import import_archive


CLIENT = 2000000020
TODAY = date(2026, 12, 1)
PROMPT = "Хватит ли до 8 декабря, если сегодня заплачу 850? Оставь 500."
CALENDAR = " 4 декабря расход 17 900; 8 декабря расход 1 300."


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        import_archive(self.db)
        document = bank.document(self.db, CLIENT, 20095193)
        attrs = {item["enumName"]: item["value"] for item in document["attributes"]}
        self.account = attrs["COMMON_COLUMNS_CUSTOMER_ACCOUNT"]
        self.unp = attrs["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]

    def message(self, message, events=None, *, intent="forecast", **options):
        return chat.handle_chat(
            self.db, CLIENT, message, today=TODAY, account=self.account,
            intent=intent if message else None, forecast_events={self.account: events}, **options,
        )

    def test_expense_trajectory_and_maximum_payment(self):
        result = self.message(PROMPT + CALENDAR)
        data = result["data"]
        self.assertEqual(result["state"], "forecast", result)
        self.assertEqual(
            [(row["date"], row["balance_cents"]) for row in data["trajectory"]],
            [("2026-12-01", 1_983_000), ("2026-12-01", 1_898_000),
             ("2026-12-04", 108_000), ("2026-12-08", -22_000)],
        )
        self.assertEqual(data["first_zero_shortfall_date"], "2026-12-08")
        self.assertEqual(data["first_reserve_shortfall_date"], "2026-12-08")
        self.assertEqual(data["zero_shortfall_cents"], 22_000)
        self.assertEqual(data["reserve_shortfall_cents"], 72_000)
        self.assertEqual(data["baseline_minimum_cents"], 63_000)
        self.assertEqual(data["max_payment_cents"], 13_000)
        self.assertIsNone(data["conditional"])

    def test_receipt_only_affects_conditional_trajectory(self):
        plans = self.message(PROMPT + CALENDAR)["forecast_events"]
        result = self.message(PROMPT + " 6 декабря ожидаю поступление 1 000.", plans)
        data = result["data"]
        self.assertEqual(data["horizon_balance_cents"], -22_000)
        self.assertEqual(data["max_payment_cents"], 13_000)
        conditional = data["conditional"]
        self.assertEqual(
            [(row["date"], row["balance_cents"]) for row in conditional["trajectory"][2:]],
            [("2026-12-04", 108_000), ("2026-12-06", 208_000), ("2026-12-08", 78_000)],
        )
        self.assertEqual(conditional["minimum_balance_cents"], 78_000)

    def test_payment_equal_to_maximum_and_explicit_new_command(self):
        result = self.message(PROMPT.replace("850", "130") + CALENDAR)
        self.assertEqual(result["data"]["horizon_balance_cents"], 50_000)
        self.assertIsNone(result["data"]["first_reserve_shortfall_date"])
        self.assertNotIn("draft", result)
        self.db.execute("UPDATE accounts SET balance_cents=1973000 WHERE number=?", (self.account,))
        preview = self.message(f"Повтори последний платёж {self.unp} на 130 BYN", intent="history")
        self.assertEqual(preview["draft"]["balance_cents"], 1_973_000)
        self.assertEqual(preview["draft"]["amount_cents"], 13_000)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 30)

    def test_shortfalls_use_the_first_distinct_dates_and_expenses_go_first(self):
        result = self.message(
            PROMPT + " 4 декабря расход 18 600; 8 декабря поступление 1 300; 8 декабря расход 1 300."
        )
        data = result["data"]
        self.assertEqual(data["first_reserve_shortfall_date"], "2026-12-04")
        self.assertEqual(data["first_zero_shortfall_date"], "2026-12-08")
        self.assertEqual(data["max_payment_cents"], 0)
        self.assertEqual(data["baseline_zero_shortfall_cents"], 7000)
        self.assertEqual(data["baseline_reserve_shortfall_cents"], 57000)
        conditional = data["conditional"]
        self.assertEqual([(row["kind"], row["balance_cents"]) for row in conditional["trajectory"][-2:]],
                         [("expense", -92_000), ("receipt", 38_000)])
        self.assertEqual(conditional["first_zero_shortfall_date"], "2026-12-08")

    def test_missing_calendar_does_not_assert_a_horizon_limit(self):
        data = self.message(PROMPT)["data"]
        self.assertEqual(data["after_cents"], 1_898_000)
        self.assertEqual(data["calendar_status"], "unavailable")
        self.assertIsNone(data["max_payment_cents"])
        self.assertEqual(self.message(PROMPT, [])["data"]["calendar_status"], "empty")

    def test_duplicate_payment_role_requires_choice_and_calendar_row_counts_once(self):
        plans = self.message("Прогноз до 8 декабря. 4 декабря расход 850.")["forecast_events"]
        result = self.message(PROMPT + " 4 декабря расход 850.", plans)
        self.assertEqual(result["state"], "clarification", result)
        updated = self.message("", plans, context=result["context"], choice="scheduled")
        self.assertEqual(updated["data"]["known_expenses_cents"], 85_000)
        self.assertEqual(updated["data"]["horizon_balance_cents"], 1_898_000)
        self.assertEqual(len(updated["forecast_events"]), 1)

    def test_past_linked_and_reserved_expenses_are_not_added_again(self):
        plans = [
            {"date": "2026-12-04", "amount_cents": 84_050, "source": "demo", "document_id": 20095193},
            {"date": "2026-12-06", "amount_cents": 10_000, "source": "demo", "included_in_available": True},
            {"date": "2026-11-30", "amount_cents": 20_000, "source": "demo"},
            {"date": "2026-12-09", "amount_cents": 30_000, "source": "demo"},
            {"date": "2026-12-08", "amount_cents": 40_000, "source": "demo", "hold_link_unknown": True},
        ]
        data = self.message(PROMPT, plans)["data"]
        self.assertEqual(data["known_expenses_cents"], 40_000)
        self.assertTrue(data["hold_link_unknown"])

    def test_a_live_reservation_is_not_counted_again_and_unlinked_rows_are_flagged(self):
        document_id = 20095193
        document = bank.document(self.db, CLIENT, document_id)
        document["status"]["id"] = 17020
        self.db.execute("UPDATE documents SET status_id=17020, payload=? WHERE id=?",
                        (json.dumps(document), document_id))
        self.db.execute("INSERT INTO reservations VALUES (?, ?, ?, ?)",
                        (document_id, CLIENT, self.account, 84_050))
        plans = [
            {"date": "2026-12-04", "amount_cents": 84_050, "source": "demo", "document_id": document_id},
            {"date": "2026-12-08", "amount_cents": 40_000, "source": "demo"},
        ]
        data = self.message(PROMPT, plans)["data"]
        self.assertEqual(data["balance_cents"], 1_898_950)
        self.assertEqual(data["known_expenses_cents"], 40_000)
        self.assertTrue(data["hold_link_unknown"])

    def test_assumed_repeat_only_changes_conditional_trajectory(self):
        result = self.message(f"Прогноз до 8 декабря, если повторю платёж {self.unp} 4 декабря")
        data = result["data"]
        self.assertEqual(data["trajectory"][-1]["balance_cents"], 1_983_000)
        self.assertEqual(data["conditional"]["horizon_balance_cents"], 1_898_950)
        self.assertEqual(data["conditional"]["trajectory"][-1]["document_id"], 20095193)
        self.assertEqual(data["horizon_balance_cents"], 1_983_000)
        self.assertEqual(data["known_expenses_cents"], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 30)

    def test_forecast_clarifies_currency_negation_and_missing_amount(self):
        examples = (
            ("Прогноз до 8 декабря, если заплачу 850 USD", "BYN"),
            ("Прогноз до 8 декабря, если заплачу 850 юаней", "BYN"),
            ("Прогноз до 8 декабря. 4 декабря расход 850 EUR", "BYN"),
            ("Прогноз до 8 декабря, если не заплачу 850", "без"),
            ("Прогноз до 8 декабря, если не нужно заплатить 850 BYN", "без"),
            ("Прогноз до 8 декабря, если заплачу тысячу", "цифрами"),
        )
        for prompt, expected in examples:
            with self.subTest(prompt=prompt):
                result = self.message(prompt)
                self.assertEqual(result["state"], "clarification", result)
                self.assertIn(expected, result["message"])

    def test_tomorrows_expense_is_projected_on_tomorrow(self):
        result = self.message("Прогноз до 8 декабря, если завтра заплачу 850.")
        data = result["data"]
        self.assertEqual(data["payment_day"], "2026-12-02")
        self.assertEqual(data["trajectory"][1]["date"], "2026-12-02")
        self.assertEqual(data["trajectory"][1]["balance_cents"], 1_898_000)
        self.assertIn("02.12.2026", result["message"])

    def test_explicit_expense_date_is_not_part_of_the_amount(self):
        data = self.message(
            "Прогноз до 8 декабря, если заплачу 850 6 декабря. 4 декабря расход 100."
        )["data"]
        self.assertEqual(data["amount_cents"], 85_000)
        self.assertEqual(data["payment_day"], "2026-12-06")
        self.assertEqual(data["after_cents"], 1_888_000)

    def test_explicit_condition_with_date_never_creates_a_plan_event(self):
        examples = (
            "Прогноз до 14 декабря, если заплачу 850 BYN к 12 декабря",
            "Прогноз до 14 декабря, если 12 декабря заплачу 850 BYN",
            "Прогноз до 14 декабря, если к 12 декабря заплачу 850 BYN",
        )
        for prompt in examples:
            with self.subTest(prompt=prompt):
                result = self.message(prompt)
                self.assertEqual(result["state"], "forecast", result)
                self.assertEqual(result["data"]["payment_day"], "2026-12-12")
                self.assertEqual(result["data"]["amount_cents"], 85_000)
                self.assertEqual(result["data"]["plan_events"], [])
                self.assertIsNone(result["forecast_events"])

    def test_conditional_shortfall_does_not_change_base_metrics(self):
        result = self.message(
            f"Прогноз до 8 декабря. 4 декабря расход 19 500. Если повторю платёж {self.unp} 4 декабря."
        )
        data = result["data"]
        self.assertEqual(data["horizon_balance_cents"], 33_000)
        self.assertEqual(data["zero_shortfall_cents"], 0)
        self.assertEqual(data["known_expenses_cents"], 1_950_000)
        self.assertEqual(data["conditional"]["horizon_balance_cents"], -51_050)
        self.assertEqual(data["conditional"]["zero_shortfall_cents"], 51_050)

    def test_assumed_repeat_matching_a_plan_event_requires_a_choice(self):
        result = self.message(
            f"Прогноз до 8 декабря. 4 декабря расход 840,50. Если повторю платёж {self.unp} 4 декабря."
        )
        self.assertEqual(result["state"], "clarification", result)
        same = self.message("", context=result["context"], choice="same")
        self.assertEqual(same["data"]["horizon_balance_cents"], 1_898_950)
        self.assertIsNone(same["data"]["conditional"])
        separate = self.message("", context=result["context"], choice="additional")
        self.assertEqual(separate["data"]["conditional"]["horizon_balance_cents"], 1_814_900)

    def test_history_failure_still_projects_balance_and_explicit_plan(self):
        with patch.object(bank, "documents", side_effect=bank.BankError(500, "BANK_DOWN", "Ошибка")):
            result = self.message(PROMPT + " 4 декабря расход 100.")
        data = result["data"]
        self.assertEqual(result["state"], "forecast", result)
        self.assertTrue(data["history_unavailable"])
        self.assertEqual(data["after_cents"], 1_898_000)
        self.assertEqual(data["horizon_balance_cents"], 1_888_000)
        self.assertIsNone(data["max_payment_cents"])
        self.assertIn("истори", result["message"].casefold())
        failure = next(fact for fact in result["facts"] if fact.get("http_status") == 500)
        self.assertEqual(failure["operation"], "documents")
