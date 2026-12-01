"""Run chat acceptance against a local backend with a fresh organizer archive."""

import json
import os
import unittest
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from time import monotonic, sleep
from zoneinfo import ZoneInfo


LIVE_PORT = os.environ.get("VADAROD_LIVE_PORT")
INITIAL_BALANCE = 1_983_000


@unittest.skipUnless(LIVE_PORT, "Set VADAROD_LIVE_PORT for an isolated local backend")
class LiveChatTests(unittest.TestCase):
    def setUp(self):
        self.http = HTTPConnection("127.0.0.1", int(LIVE_PORT), timeout=40)
        self.addCleanup(self.http.close)
        self.cookie = None
        session = self.request("/api/session", {"client_id": 2000000020})
        self.assertTrue(session["simulation"])
        self.assertEqual(len(self.documents()), 6, "Start with a freshly imported database")
        self.p1 = self.request("/api/documents/20095193?view=demo")
        self.account = self.p1["payer_account"]
        self.assertEqual(self.balance(), INITIAL_BALANCE, "Start with a freshly imported database")

    def request(self, path, body=None, *, status=200):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if self.cookie:
            headers["Cookie"] = self.cookie
        self.http.request("GET" if body is None else "POST", path,
                          body=json.dumps(body) if body is not None else None, headers=headers)
        response = self.http.getresponse()
        raw = response.read()
        self.assertEqual(response.status, status, path)
        if cookie := response.getheader("Set-Cookie"):
            self.cookie = SimpleCookie(cookie)["vadarod_demo"].OutputString(attrs=[])
        return json.loads(raw)

    def documents(self):
        return self.request("/api/documents?limit=100")["documents"]

    def balance(self):
        accounts = self.request("/api/accounts")["accounts"]
        return next(account["balance_cents"] for account in accounts if account["number"] == self.account)

    def chat(self, message, **context):
        return self.request("/api/chat", {"message": message, **context})

    def trace(self, reply):
        return self.request(f"/api/traces/{reply['trace_id']}")

    def forecast_dates(self):
        today = datetime.now(ZoneInfo("Europe/Minsk")).date()
        return tuple((today + timedelta(days=offset)).isoformat() for offset in (3, 5, 7))

    def test_balance_via_live_model_t1(self):
        choice = self.chat("Сколько сейчас на счёте?")
        self.assertEqual(choice["state"], "clarification")
        self.assertEqual(len(choice["data"]["options"]), 2)
        self.assertIn({"event": "intent.local_model", "intent": "balance"}, self.trace(choice)["facts"])
        result = self.chat("Каков объём средств в моём распоряжении?", account=self.account)
        self.assertEqual(result["state"], "balance", result["message"])
        self.assertEqual(result["data"]["balance_cents"], INITIAL_BALANCE)
        self.assertTrue(result["data"]["observed_at"])
        self.assertIn({"event": "intent.local_model", "intent": "balance"}, self.trace(result)["facts"])

    def test_clarify_and_reject_negative_t2(self):
        incomplete = self.chat("Переведи денег")
        self.assertEqual(incomplete["state"], "clarification")
        self.assertTrue(incomplete["can_continue"])
        details = self.chat("850 BYN", trace_id=incomplete["trace_id"], version=incomplete["version"])
        self.assertEqual(details["state"], "clarification")
        self.assertEqual(details["trace_id"], incomplete["trace_id"])
        self.assertIn("получателя", details["message"])
        self.assertIn({"event": "intent.local_model", "intent": "continue"}, self.trace(details)["facts"])
        negative = self.chat(f"Повтори платёж {self.p1['recipient_unp']} на −850 BYN")
        self.assertEqual(negative["state"], "clarification")
        self.assertIn("больше нуля", negative["message"])
        self.assertEqual(len(self.documents()), 6)
        self.assertEqual(self.request("/api/drafts")["drafts"], [])

    def test_conflicting_recipient_t6_t14(self):
        p2 = self.request("/api/documents/20095197?view=demo")
        result = self.chat(f"Повтори последний платёж {p2['recipient_unp']}")
        self.assertEqual(result["state"], "recipient_conflict", result["message"])
        self.assertNotIn("draft", result["data"])
        self.assertEqual(result["data"]["source_document_id"], p2["id"])
        self.assertTrue(result["data"]["historical_account"].startswith("••••"))
        self.assertTrue(result["data"]["directory"])
        self.assertTrue(all(entry["account"].startswith("••••") for entry in result["data"]["directory"]))
        why = self.chat("Почему ты так решил?")
        self.assertEqual(why["state"], "explanation")
        self.assertEqual(why["trace_id"], result["trace_id"])
        self.assertTrue(any(fact["event"] == "recipient.conflict" for fact in why["data"]["facts"]))
        self.assertEqual(len(self.documents()), 6)
        self.assertEqual(self.balance(), INITIAL_BALANCE)

    def test_counterparty_check_and_cancel_via_live_model(self):
        question = self.chat("Проверь контрагента по УНП")
        self.assertTrue(question["can_continue"], question)
        checked = self.chat(self.p1["recipient_unp"], trace_id=question["trace_id"], version=question["version"])
        self.assertEqual(checked["state"], "counterparty_check", checked)
        self.assertEqual(checked["data"]["recipient"]["unp"], self.p1["recipient_unp"])
        draft = self.chat(f"Повтори последний платёж {self.p1['recipient_unp']}")["data"]["draft"]
        reply = self.chat("Нет, отмени.", draft_id=draft["id"], draft_version=draft["version"])
        self.assertEqual(reply["state"], "cancelled", reply)
        self.assertEqual(reply["data"]["draft"]["stage"], "cancelled")
        self.assertEqual(len(self.documents()), 6)

    def test_find_history_and_empty_period_t4(self):
        result = self.chat(f"Найди платёж {self.p1['recipient_name']} с 12.11.2026 по 12.11.2026")
        self.assertEqual(result["state"], "transactions", result["message"])
        transaction, = result["data"]["transactions"]
        self.assertEqual(transaction["execution_date"], "2026-11-12")
        self.assertEqual(transaction["amount_cents"], 84_050)
        self.assertEqual(transaction["purpose"], self.p1["purpose"])
        self.assertIn({"type": "open_document", "document_id": self.p1["id"]}, result["actions"])
        empty = self.chat(f"Найди платёж {self.p1['recipient_name']} за 01.01.2000")
        self.assertEqual(empty["state"], "not_found")
        self.assertIn("период", empty["message"])
        refined = self.chat("за ноябрь 2026", trace_id=empty["trace_id"], version=empty["version"])
        self.assertEqual(refined["trace_id"], empty["trace_id"])
        self.assertEqual(refined["state"], "transactions", refined)
        self.assertEqual(refined["data"]["transactions"][0]["document_id"], self.p1["id"])

    def test_forecast_missing_and_known_expenses_t11_t12(self):
        expense, _, end = self.forecast_dates()
        prompt = f"Хватит ли до {end}, если сегодня заплачу 850? Оставь 500."
        unknown = self.chat(prompt, account=self.account)
        self.assertEqual(unknown["state"], "forecast", unknown["message"])
        self.assertEqual(unknown["data"]["after_cents"], 1_898_000)
        self.assertEqual(unknown["data"]["calendar_status"], "unavailable")
        self.assertIsNone(unknown["data"]["max_payment_cents"])
        known = self.chat(f"{prompt} {expense} ещё 19 000", account=self.account)
        self.assertEqual(known["data"]["horizon_balance_cents"], -2_000)
        self.assertEqual(known["data"]["reserve_shortfall_cents"], 52_000)
        again = self.chat(f"Хватит ли до {end}?", account=self.account)
        self.assertEqual(again["data"]["horizon_balance_cents"], 83_000)
        why = self.chat("Почему ты так решил?")
        self.assertEqual(why["trace_id"], again["trace_id"])
        calculation = next(fact for fact in why["data"]["facts"] if fact["event"] == "forecast.calculated")
        self.assertEqual(calculation["horizon_balance_cents"], 83_000)
        self.assertNotIn("draft", known["data"])
        self.assertEqual(len(self.documents()), 6)

    def test_forecast_with_expected_receipt_t17_t18(self):
        expense, receipt, end = self.forecast_dates()
        reply = self.chat(
            f"Хватит ли до {end}, если сегодня заплачу 850? Оставь 500. "
            f"{expense} расход 17 900. {end} расход 1 300. {receipt} ожидаю поступление 1 000",
            account=self.account,
        )
        self.assertEqual(reply["state"], "forecast", reply["message"])
        data = reply["data"]
        self.assertEqual(data["first_zero_shortfall_date"], end)
        self.assertEqual(data["horizon_balance_cents"], -22_000)
        self.assertEqual(data["max_payment_cents"], 13_000)
        self.assertEqual(data["conditional"]["horizon_balance_cents"], 78_000)
        self.assertNotIn("draft", data)

        def action(current, operation, **fields):
            return self.request("/api/chat/forecast-action", {
                "trace_id": current["trace_id"], "version": current["version"],
                "operation": operation, **fields,
            })

        compared = action(reply, "compare", date=receipt, amount_cents=85_000)
        self.assertIn("comparison", compared["data"])
        expense_entry = next(item for item in compared["data"]["plan_events"] if item["date"] == expense)
        updated = action(compared, "update", event_id=expense_entry["id"], date=expense, amount_cents=1_780_000)
        self.assertEqual(updated["data"]["max_payment_cents"], 23_000)
        last_entry = next(item for item in updated["data"]["plan_events"] if item["date"] == end)
        removed = action(updated, "remove", event_id=last_entry["id"])
        self.assertEqual(removed["data"]["max_payment_cents"], 153_000)
        recipient = removed["data"]["forecast_recipients"][0]
        prepared = action(removed, "prepare", amount_cents=13_000, recipient_id=recipient["id"],
                          purpose="Оплата поставки")
        self.assertEqual(prepared["state"], "preview", prepared["message"])
        self.assertEqual(prepared["trace_id"], reply["trace_id"])
        draft = prepared["data"]["draft"]
        self.assertEqual(draft["payment"]["amount_cents"], 13_000)
        self.request(f"/api/drafts/{draft['id']}/cancel", {"version": draft["version"]})
        self.assertEqual(len(self.documents()), 6)

    def test_payment_confirmation_and_status_t3_t7_t9_t14_t16(self):
        reply = self.chat(f"Повтори последний платёж {self.p1['recipient_unp']}, но на 850 BYN. Оставь 500")
        self.assertEqual(reply["state"], "preview", reply["message"])
        draft = reply["data"]["draft"]
        self.assertEqual(draft["payment"]["source_document_id"], self.p1["id"])
        self.assertEqual(draft["payment"]["amount_cents"], 85_000)
        self.assertEqual(draft["payment"]["reserve_cents"], 50_000)
        self.assertEqual(reply["data"]["after_cents"], 1_898_000)
        path = f"/api/drafts/{draft['id']}"
        version = {"version": draft["version"]}
        self.assertEqual(self.chat("да")["state"], "confirmation_required")
        code = self.request(f"{path}/signature-challenge", version)["code"]
        self.assertEqual(len(self.documents()), 6)
        wrong_code = f"{(int(code) + 1) % 10000:04d}"
        self.request(f"{path}/confirm", {**version, "code": wrong_code}, status=422)
        self.assertEqual(len(self.documents()), 6)
        self.assertEqual(self.balance(), INITIAL_BALANCE)

        confirmation = {**version, "code": code}
        accepted = self.request(f"{path}/confirm", confirmation)
        self.assertEqual(accepted["bank_status"], 17020)
        document_id = accepted["document_id"]
        self.check_payment_question(reply, document_id, 17020, "mock_sign")
        self.assertEqual(self.balance(), 1_898_000)
        self.assertEqual(self.request(f"{path}/confirm", confirmation)["document_id"], document_id)

        deadline = monotonic() + 30
        while self.request(path)["bank_status"] != 17041 and monotonic() < deadline:
            sleep(0.1)
        self.assertEqual(self.request(path)["bank_status"], 17041)
        self.check_payment_question(reply, document_id, 17041, "payer_document")
        self.assertEqual(self.balance(), 1_898_000)
        self.assertEqual(len(self.documents()), 7)
        why = self.chat("Почему ты так решил?")
        self.assertEqual(why["state"], "explanation")
        self.assertEqual(why["trace_id"], reply["trace_id"])
        self.assertEqual(why["data"]["payment_status"]["bank_status"], 17041)
        events = why["data"]["events"]
        writes = [(event["operation"], event["document_id"]) for event in events
                  if event["event"] == "bank.result" and event["operation"] in {"create", "patch", "sign"}]
        self.assertEqual(writes, [(name, document_id) for name in ("create", "patch", "sign")])
        self.assertEqual(sum(event["event"] == "payment.executed" for event in events), 1)
        self.assertFalse(draft["payment"]["recipient_account"] in json.dumps(why["data"]))

        repeated = self.chat(f"Повтори последний платёж {self.p1['recipient_unp']}, но на 850 BYN. Оставь 500")
        second_draft = repeated["data"]["draft"]
        self.assertEqual(second_draft["payment"]["source_document_id"], document_id)
        second_path = f"/api/drafts/{second_draft['id']}"
        second_version = {"version": second_draft["version"]}
        warning = self.request(f"{second_path}/signature-challenge", second_version)
        self.assertEqual(warning["duplicate"]["document_id"], document_id)
        self.assertNotIn("code", warning)
        self.request(f"{second_path}/cancel", second_version)
        self.assertEqual(len(self.documents()), 7)

    def check_payment_question(self, original, document_id, status, source):
        reply = self.chat("Деньги уже у получателя?")
        self.assertEqual(reply["state"], "payment_status", reply["message"])
        self.assertEqual(reply["trace_id"], original["trace_id"])
        payment = reply["data"]["payment_status"]
        self.assertEqual(payment["document_id"], document_id)
        self.assertEqual(payment["bank_status"], status)
        self.assertEqual(payment["source"], source)
        self.assertEqual(payment["beneficiary_credit"], "unknown")
        self.assertIn("зачислен", reply["message"].casefold())
