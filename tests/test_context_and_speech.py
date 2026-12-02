import base64
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from backend import archive, speech
from backend.api import create_app


class ContextReasoningAndSpeechTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "demo.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as db:
            db.row_factory = sqlite3.Row
            archive.import_archive(db)

    def _start_http_mock(self, handler_cls):
        server = HTTPServer(("127.0.0.1", 0), handler_cls)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_llm_receives_early_history_and_performs_recall_and_modify_chain(self):
        llm_requests = []

        class LLMHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                llm_requests.append(payload)
                schema_name = payload["response_format"]["json_schema"]["name"]
                user_msg = payload["messages"][1]["content"].casefold()
                if schema_name == "context_reasoning":
                    if "какая сумма" in user_msg:
                        content = json.dumps({
                            "mode": "recall",
                            "target_turns": [1],
                            "operation": "recall",
                            "reasoning_steps": [
                                "Шаг 1: В окне контекста найдено сообщение №1 о поиске платежа для ООО Альфа.",
                                "Шаг 2: Из проверенных серверных данных этого хода извлечены сумма 840,50 BYN и назначение.",
                            ],
                        })
                    else:
                        content = json.dumps({
                            "mode": "modify",
                            "target_turns": [2],
                            "operation": "saved_recipient",
                            "reasoning_steps": [
                                "Шаг 1: Пользователь обращается к платежу ООО Бета из начала переписки (сообщение №2).",
                                "Шаг 2: Сохраняем получателя ООО Бета и применяем новые сумму 600 BYN и назначение.",
                            ],
                        })
                else:
                    if "найди платёж" in user_msg:
                        intent = "find_transactions"
                    elif "оплати" in user_msg:
                        intent = "saved_recipient"
                    elif "сколько сейчас" in user_msg:
                        intent = "balance"
                    elif "какая сумма" in user_msg:
                        intent = "unknown"
                    else:
                        intent = "history"
                    content = json.dumps({"intent": intent})
                raw = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        port = self._start_http_mock(LLMHandler)
        env = {
            "OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1",
            "OPENAI_MODEL": "Qwen3.5-4B",
            "LLAMA_CTX_SIZE": "32768",
            "LLAMA_CONTEXT_MEMORY_MB": "2048",
            "LLAMA_MAX_TOKENS": "512",
        }
        with patch.dict(os.environ, env, clear=False), TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            account = client.get("/api/accounts").json()["accounts"][0]["number"]

            # Turn 1: historical search at the start of the chat.
            t1 = client.post("/api/chat", json={"message": "Найди платёж ООО Альфа", "account": account}).json()
            self.assertEqual(t1["state"], "transactions")

            # Turn 2: saved recipient payment prepared early in the chat.
            t2 = client.post(
                "/api/chat",
                json={"message": "Оплати 1000 BYN для ООО Бета, назначение: Аванс по договору № 45", "account": account},
            ).json()
            self.assertEqual(t2["state"], "preview")
            self.assertEqual(t2["data"]["draft"]["payment"]["amount_cents"], 100_000)

            # Turn 3: unrelated balance check later in the chat.
            t3 = client.post("/api/chat", json={"message": "Сколько сейчас на счёте?", "account": account}).json()
            self.assertEqual(t3["state"], "balance")

            # Turn 4: ask about Turn 1 from the start of chat (recall + reasoning chain).
            t4 = client.post("/api/chat", json={"message": "Какая сумма и назначение были в первом платеже?"}).json()
            self.assertEqual(t4["state"], "context_recall")
            self.assertIn("840,50 BYN", t4["message"])
            self.assertIn("20095193", t4["message"])
            chain4 = t4["data"]["reasoning_chain"]
            self.assertEqual(chain4["referenced_turns"], [1])
            self.assertEqual(chain4["context_window_tokens"], 32768)
            self.assertEqual(chain4["context_memory_mb"], 2048)
            self.assertEqual(chain4["source"], "llm_context")
            self.assertTrue(len(chain4["steps"]) >= 2)
            trace4 = client.get(f"/api/traces/{t4['trace_id']}").json()
            self.assertNotIn("Найди платёж ООО Альфа", json.dumps(trace4, ensure_ascii=False))

            # Turn 5: modify early Beta payment without repeating recipient details.
            t5 = client.post(
                "/api/chat",
                json={
                    "message": "Вернись к платежу ООО Бета из начала чата, но измени сумму на 600 BYN, назначение: Оплата по акту № 7",
                    "account": account,
                },
            ).json()
            self.assertEqual(t5["state"], "preview", t5)
            draft5 = t5["data"]["draft"]["payment"]
            self.assertEqual(draft5["recipient_name"], "ООО Бета")
            self.assertEqual(draft5["amount_cents"], 60_000)
            self.assertEqual(draft5["purpose"], "Оплата по акту № 7")
            chain5 = t5["data"]["reasoning_chain"]
            self.assertEqual(chain5["referenced_turns"], [2])
            self.assertTrue(any("600,00 BYN" in item for item in chain5["changes"]))

        # Verify LLM prompt actually carried Message #1 onward inside its expanded context window.
        reasoning_prompts = [req["messages"][0]["content"] for req in llm_requests
                             if req["response_format"]["json_schema"]["name"] == "context_reasoning"]
        self.assertTrue(reasoning_prompts)
        self.assertIn("[Сообщение #1]", reasoning_prompts[-1])
        self.assertIn("840,50 BYN", reasoning_prompts[-1])

    def test_context_modify_recalculates_early_forecast(self):
        today = datetime.now(ZoneInfo("Europe/Minsk")).date()
        end = (today + timedelta(days=5)).isoformat()
        with TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            account = client.get("/api/documents/20095193?view=demo").json()["payer_account"]
            with patch("backend.chat.classify_message", return_value="forecast"):
                f1 = client.post(
                    "/api/chat",
                    json={"message": f"Хватит ли до {end}, если сегодня заплачу 850? Оставь 500.", "account": account},
                ).json()
                self.assertEqual(f1["data"]["after_cents"], 1_898_000)

            with patch("backend.chat.classify_message", return_value="balance"):
                client.post("/api/chat", json={"message": "Сколько на счёте?", "account": account})

            with patch("backend.chat.classify_message", return_value="context_modify"):
                f2 = client.post(
                    "/api/chat",
                    json={"message": "Пересчитай первый прогноз из начала чата на расход 1200 и резерв 300"},
                ).json()
            self.assertEqual(f2["state"], "forecast", f2)
            self.assertEqual(f2["data"]["amount_cents"], 120_000)
            self.assertEqual(f2["data"]["reserve_cents"], 30_000)
            self.assertEqual(f2["data"]["after_cents"], 1_863_000)
            self.assertEqual(f2["data"]["horizon"], end)
            self.assertEqual(f2["data"]["reasoning_chain"]["referenced_turns"], [1])

    def test_speech_transcribe_endpoint_and_ssrf_guard(self):
        captured = []

        class WhisperHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                body = self.rfile.read(length)
                captured.append((self.path, self.headers.get("Content-Type"), body))
                raw = json.dumps({
                    "text": "Повтори платёж ООО Альфа на 850 рублей",
                    "language": "ru",
                    "duration": 2.4,
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        port = self._start_http_mock(WhisperHandler)

        with TestClient(create_app(self.db_path)) as unauth:
            res = unauth.post("/api/speech/transcribe", files={"file": ("voice.webm", b"WEBM", "audio/webm")})
            self.assertEqual(res.status_code, 401)

        with patch.dict(os.environ, {"WHISPER_BASE_URL": f"http://127.0.0.1:{port}/v1"}, clear=False), \
                TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            res = client.post("/api/speech/transcribe", files={"file": ("voice.webm", b"FAKEAUDIO", "audio/webm")})
            self.assertEqual(res.status_code, 200, res.text)
            payload = res.json()
            self.assertEqual(payload["text"], "Повтори платёж ООО Альфа на 850 рублей")
            self.assertEqual(payload["language"], "ru")
            self.assertTrue(payload["simulation"])
            self.assertEqual(captured[0][0], "/v1/audio/transcriptions")
            self.assertIn(b"FAKEAUDIO", captured[0][2])

            res_json = client.post(
                "/api/speech/transcribe",
                json={
                    "audio_base64": base64.b64encode(b"FAKEJSONAUDIO").decode(),
                    "filename": "voice.m4a",
                    "content_type": "audio/m4a",
                },
            )
            self.assertEqual(res_json.status_code, 200, res_json.text)
            self.assertEqual(res_json.json()["text"], "Повтори платёж ООО Альфа на 850 рублей")
            self.assertIn(b"FAKEJSONAUDIO", captured[1][2])

        with self.assertRaises(speech.SpeechUnavailableError):
            speech.transcribe_audio("https://evil.example.com/v1", b"AUDIO")

    def test_repeat_fourth_payment_from_list_and_active_draft_context(self):
        llm_requests = []

        class LLMHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                llm_requests.append(payload)
                schema_name = payload["response_format"]["json_schema"]["name"]
                user_msg = payload["messages"][-1]["content"].casefold()
                if schema_name == "context_reasoning":
                    content = json.dumps({
                        "mode": "modify",
                        "target_turns": [1],
                        "operation": "history",
                        "target_item_index": 4,
                        "target_document_id": 20095194,
                        "reasoning_steps": [
                            "В первом сообщении показан список из 5 платежей.",
                            "Четвёртый платёж в списке — документ №20095194 (ООО Бета).",
                        ],
                    })
                elif schema_name == "chat_read":
                    content = json.dumps({
                        "answer": "Для одного платежа можно подготовить только одну карточку, но я могу посчитать оба списания.",
                        "document_ids": [],
                    })
                elif "четвертый платеж" in user_msg:
                    content = json.dumps({"intent": "history"})
                elif "сколько денег" in user_msg:
                    content = json.dumps({"intent": "forecast"})
                else:
                    content = json.dumps({"intent": "free"})
                raw = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        port = self._start_http_mock(LLMHandler)
        env = {"OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1", "OPENAI_MODEL": "Qwen3.5-4B"}
        with patch.dict(os.environ, env, clear=False), TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            account = client.get("/api/accounts").json()["accounts"][0]["number"]

            listed = client.post("/api/chat", json={"message": "Покажи мои последние транзакции"}).json()
            self.assertEqual(listed["state"], "transactions")
            self.assertEqual(len(listed["data"]["transactions"]), 5)
            fourth_id = listed["data"]["transactions"][3]["document_id"]
            self.assertEqual(fourth_id, 20095194)

            repeated = client.post("/api/chat", json={"message": "Повтори четвертый платеж из списка."}).json()
            self.assertEqual(repeated["state"], "preview", repeated)
            draft = repeated["data"]["draft"]["payment"]
            self.assertEqual(draft["source_document_id"], 20095194)
            self.assertEqual(draft["amount_cents"], 340_000)

            # Classifier and chat_read receive both numbered list history and open draft context.
            forecast = client.post(
                "/api/chat",
                json={
                    "message": "Сколько денег у меня останется, если я переведу на альфу 10 рублей?",
                    "account": account,
                    "draft_id": repeated["data"]["draft"]["id"],
                    "draft_version": repeated["data"]["draft"]["version"],
                },
            ).json()
            self.assertEqual(forecast["state"], "forecast", forecast)
            self.assertEqual(forecast["data"]["amount_cents"], 1000)
            self.assertEqual(forecast["data"]["after_cents"], forecast["data"]["balance_cents"] - 1000)

            non_standard = client.post(
                "/api/chat",
                json={"message": "Сделай сразу два платежа: 100 на Альфу и 200 на Бету"},
            ).json()
            self.assertEqual(non_standard["state"], "assistant_answer")
            self.assertIn("одну карточку", non_standard["message"])

        classify_prompts = [
            req["messages"][0]["content"] for req in llm_requests
            if req["response_format"]["json_schema"]["name"] == "chat_intent"
        ]
        self.assertTrue(any("4) док №20095194" in prompt for prompt in classify_prompts))
        self.assertTrue(any("Открытая карточка платежа в интерфейсе" in prompt for prompt in classify_prompts))

    def test_llm_resolves_non_standard_repeat_by_purpose_without_template_error(self):
        class LLMHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                schema_name = payload["response_format"]["json_schema"]["name"]
                if schema_name == "resolve_history_doc":
                    content = json.dumps({"document_id": 20095197, "amount_byn": None, "purpose": None})
                else:
                    content = json.dumps({"intent": "history"})
                raw = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        port = self._start_http_mock(LLMHandler)
        env = {"OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1", "OPENAI_MODEL": "Qwen3.5-4B"}
        with patch.dict(os.environ, env, clear=False), TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            reply = client.post("/api/chat", json={"message": "Повтори платеж за оборудование"}).json()
            self.assertEqual(reply["state"], "recipient_conflict", reply)
            self.assertEqual(reply["data"]["source_document_id"], 20095197)

    def test_natural_colloquial_transfer_commands_prepare_preview(self):
        with TestClient(create_app(self.db_path)) as client:
            self.assertEqual(client.post("/api/session", json={"client_id": 2000000020}).status_code, 200)
            account = client.get("/api/accounts").json()["accounts"][0]["number"]
            with patch("backend.chat.classify_message", return_value="saved_recipient"):
                reply = client.post(
                    "/api/chat",
                    json={"message": "Сделай перевод Бете 100р за аренду офиса", "account": account},
                ).json()
            self.assertEqual(reply["state"], "preview", reply)
            self.assertEqual(reply["data"]["draft"]["payment"]["amount_cents"], 10_000)
            self.assertEqual(reply["data"]["draft"]["payment"]["purpose"], "за аренду офиса")
