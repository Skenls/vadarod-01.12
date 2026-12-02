from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import chat
from chat_stub import classify_message

ACCOUNT = "BY87MOCK00000000000000000001"
PAYEE = "BY74TEST00000000000000000002"
TODAY = date(2026, 12, 1)


def payment(id_, name, unp, iban, executed, amount):
    values = {
        "PAYMENT_TYPE": "1",
        "COMMON_COLUMNS_CUSTOMER_ACCOUNT": ACCOUNT,
        "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE": "933",
        "COMMON_COLUMNS_DATE_EXECUTION": executed,
        "COMMON_COLUMNS_CONTRAGENT": name,
        "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER": unp,
        "COMMON_COLUMNS_CONTRAGENT_ACCOUNT": iban,
        "COMMON_COLUMNS_CONTRAGENT_BANK_BIC": "TESTBY2X",
        "COMMON_COLUMNS_AMOUNT": amount,
        "PAYMENT_PURPOSE": "Оплата по договору",
    }
    return {
        "id": id_,
        "attributes": [{"enumName": key, "value": value} for key, value in values.items()],
    }


class ChatTests(TestCase):
    def setUp(self):
        history = [
            payment("b", "ООО Тест", "111111111", PAYEE, "2026-11-12T10:20:30+03:00", "840.50"),
            payment("a", "ООО Образец", "222222222", PAYEE, "2026-11-18", "6750.80"),
        ]
        directory = [
            {"counterparty_id": "r1", "name": "ООО Тест", "unp": "111111111", "account": PAYEE, "bic": "TESTBY2X"},
            {"counterparty_id": "r2", "name": "ООО Образец", "unp": "222222222", "account": ACCOUNT, "bic": "TESTBY2X"},
        ]
        self.fake_bank = SimpleNamespace(
            profile=lambda db, client: {"name": "ИП Модель", "unp": "999999999", "accounts": [ACCOUNT, PAYEE]},
            balance=lambda db, client, number: {"balance": "19830.00", "currency": {"alphaCode": "BYN"}},
            account_state=lambda db, client, number: (1_983_000, 3),
            documents=lambda db, client, limit, offset, **kwargs: history[offset:offset + limit],
            counterparties=lambda db, client, unp=None, **kwargs: [item for item in directory if unp is None or item["unp"] == unp],
            BankError=chat.bank.BankError,
        )
        self.enterContext(patch.object(chat, "bank", self.fake_bank))

        def bank_read(operation):
            def read(*args, request_id, **kwargs):
                return getattr(self.fake_bank, operation)(*args, **kwargs)

            return read

        fake_gateway = SimpleNamespace(**{
            operation: bank_read(operation)
            for operation in ("profile", "balance", "counterparties", "documents")
        })
        self.enterContext(patch.object(chat.bank_gateway, "active_gateway", return_value=fake_gateway))

    def message(self, message, *, intent=None, **kwargs):
        pending = (kwargs.get("context") or {}).get("intent")
        return chat.handle_chat(
            None, "demo", message, today=TODAY, **kwargs,
            intent=intent or (classify_message(None, message, pending_intent=pending) if message else None),
        )

    def test_repeat_and_reversed_roles(self):
        result = self.message("Оставь 500, повтори платёж ООО Тест на 1 000 BYN")
        draft = result["draft"]
        self.assertEqual(draft["source_document_id"], "b")
        self.assertEqual(draft["amount_cents"], 100000)
        self.assertEqual(draft["reserve_cents"], 50000)
        self.assertEqual(draft["balance_revision"], 3)
        self.assertEqual(result["data"]["after_cents"], 1883000)
        self.assertNotIn(PAYEE, str(result["facts"]))

    def test_repeat_uses_newly_executed_simulator_payment(self):
        paid = payment("new", "ООО Тест", "111111111", PAYEE, "01.12.2026 22:50:41", "850.00")
        history = self.fake_bank.documents(None, "demo", 20, 0) + [paid]
        self.fake_bank.documents = lambda db, client, limit, offset, **kwargs: history[offset:offset + limit]
        result = self.message("Повтори последний платёж ООО Тест")
        self.assertEqual(result["draft"]["source_document_id"], "new")
        self.assertEqual(result["draft"]["amount_cents"], 85_000)

    def test_decimal_amounts_are_not_mistaken_for_dates(self):
        for amount in ("850.50", "850,50", "10.11"):
            with self.subTest(amount=amount):
                result = self.message(f"Повтори платёж ООО Тест на {amount} BYN")
                self.assertEqual(result["state"], "preview")

    def test_recipient_conflict_blocks_draft_and_masks_accounts(self):
        result = self.message("Повтори платёж ООО Образец")
        self.assertEqual(result["state"], "recipient_conflict")
        self.assertNotIn("draft", result)
        self.assertNotIn(PAYEE, str(result))
        self.assertNotIn(ACCOUNT, str(result))

    def test_clarification_gathers_amount_recipient_purpose_and_account(self):
        result = self.message("Переведи денег")
        self.assertEqual(result["state"], "clarification")
        result = self.message("850 BYN для ООО Тест, назначение: Оплата по договору", context=result["context"])
        self.assertEqual(result["state"], "clarification")
        choice = result["data"]["options"][0]["id"]
        result = self.message("", context=result["context"], choice=choice)
        self.assertEqual(result["draft"]["amount_cents"], 85000)
        self.assertEqual(result["draft"]["recipient_id"], "r1")

    def test_forecast_dated_expense_and_reuse(self):
        result = self.message(
            "Хватит ли до 8 декабря, если сегодня заплачу 850? Оставь 500. 4 декабря ещё 19 000",
            account=ACCOUNT,
        )
        self.assertEqual(result["state"], "forecast")
        self.assertEqual(result["data"]["after_cents"], 1898000)
        self.assertEqual(result["data"]["horizon_balance_cents"], -2000)
        self.assertEqual(result["data"]["reserve_shortfall_cents"], 52000)
        again = self.message("Хватит ли до конца декабря?", account=ACCOUNT, forecast_events={ACCOUNT: result["forecast_events"]})
        self.assertEqual(again["data"]["horizon_balance_cents"], 83000)
        self.assertNotIn("draft", result)

    def test_execution_period_and_pagination(self):
        result = self.message("Найди платёж ООО Тест с 12.11 по 12.11", page_size=1)
        item = result["data"]["transactions"][0]
        self.assertEqual(item["document_id"], "b")
        self.assertEqual(item["execution_date"], "2026-11-12")
        self.assertEqual(item["amount_cents"], 84050)
        self.assertEqual(result["actions"][0]["document_id"], "b")

    def test_unsafe_input_cannot_prepare_draft(self):
        for message in (
            "Повтори платёж ООО Тест на −850",
            "Повтори платёж ООО Тест на 10.123",
            "Повтори платёж ООО Тест на 850 USD",
            "Не повтори платёж ООО Тест",
            "Повтори завтра платёж ООО Тест",
            "Повтори платёж ООО Тест, если будет время",
            "Повтори платёж ООО Тест?",
            "Повтори платёж ООО Тест на 10 20 BYN",
            "Повтори платёж ООО Тест на минус 850",
            "Повтори платёж ООО Тест на восемьсот",
            "Повтори платёж ООО Тест с другого счёта",
            "Подскажи, как повторить платёж ООО Тест",
            "Повтори платёж ООО Тест на 850 или 950",
            "Да",
            "Нет",
        ):
            with self.subTest(message=message):
                self.assertNotIn("draft", self.message(message))


    def test_local_model_accepts_only_known_intents(self):
        requests = []
        answers = iter(("balance", "execute_payment"))

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, payload, self.headers.get("Authorization")))
                content = json.dumps({"intent": next(answers)})
                response = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
                query = "Каков объём средств в моём распоряжении"
                intent = chat.classify_message(url, query, model_name="local-test-model", model_key="local-test-token")
                read = self.message(query, account=ACCOUNT, intent=intent)
                rejected = chat.classify_message(url, "Код 1234")
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(read["state"], "balance")
        self.assertIn({"event": "intent.local_model", "intent": "balance"}, read["facts"])
        self.assertIsNone(rejected)
        self.assertNotIn("1234", requests[1][1]["messages"][1]["content"])
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0][0], "/v1/chat/completions")
        self.assertEqual(requests[0][1]["model"], "local-test-model")
        self.assertEqual(requests[0][2], "Bearer local-test-token")
        self.assertNotIn(ACCOUNT, str(requests))
