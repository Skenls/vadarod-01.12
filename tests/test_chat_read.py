from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import archive, chat
from backend.api import create_app


class ChatReadTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        path = Path(directory) / "demo.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            archive.import_archive(db)
        self.client = self.enterContext(TestClient(create_app(path)))
        self.client.post("/api/session", json={"client_id": 2000000020}).raise_for_status()

    def ask(self, message):
        response = self.client.post("/api/chat", json={"message": message})
        response.raise_for_status()
        return response.json()

    def test_mask_does_not_remove_the_year_from_an_archive_query(self):
        self.assertEqual(
            chat._mask_llm_text("В июне 2020 года, код 1234."),
            "В июне 2020 года, код <число>.",
        )

    @patch("backend.chat.classify_message", return_value=None)
    def test_transaction_lists_work_without_the_model(self, classifier):
        for phrase, ids in (
            ("покажи мои транзакции", list(range(20095197, 20095191, -1))),
            ("покажи мои последние транзакции", list(range(20095197, 20095192, -1))),
        ):
            with self.subTest(phrase=phrase):
                result = self.ask(phrase)
                self.assertEqual(result["state"], "transactions")
                self.assertEqual([row["document_id"] for row in result["data"]["transactions"]], ids)
                self.assertEqual([action["document_id"] for action in result["actions"]], ids)
                self.assertEqual(result["data"]["transactions"][0]["amount_cents"], 675080)
        classifier.assert_not_called()
        self.assertEqual(self.client.get("/api/drafts").json()["drafts"], [])

    @patch("backend.chat.classify_message", side_effect=["free", "archive"])
    @patch("backend.chat._call_local_llm")
    def test_free_answer_uses_scoped_documents_and_history(self, model, _classifier):
        model.side_effect = [
            {"answer": "Привет!"},
            None,
            {"sql": "SELECT document_id, recipient_name, amount_cents FROM documents WHERE document_id = 20095193"},
            {"answer": "Платёж был отправлен ООО Альфа.", "document_ids": [20095193, 1]},
        ]
        self.assertEqual(self.ask("Привет")["message"], "Привет!")
        result = self.ask("А кому я отправлял деньги?")
        self.assertIn("ООО Альфа", result["message"])
        self.assertEqual(result["actions"], [{"type": "open_document", "document_id": 20095193}])
        self.assertEqual(result["data"]["reasoning_chain"]["source"], "llm_read")
        self.assertEqual(model.call_args_list[1].args[1]["response_format"]["json_schema"]["schema"]["required"], ["sql"])
        self.assertIn("Привет", str(model.call_args_list[1]))
        self.assertIn("одним SELECT", str(model.call_args_list[2]))
        self.assertIn("ООО Альфа", str(model.call_args_list[3]))
        self.assertIn("840,50 BYN", str(model.call_args_list[3]))
        self.assertEqual(self.client.get("/api/drafts").json()["drafts"], [])

    @patch("backend.chat.classify_message", return_value="archive")
    @patch("backend.chat._call_local_llm")
    def test_sql_cannot_write_or_read_session_data(self, model, _classifier):
        model.side_effect = [
            {"sql": "DELETE FROM documents"},
            {"sql": "SELECT * FROM demo_sessions"},
            {"sql": "ATTACH DATABASE ':memory:' AS other"},
            {"sql": "SELECT count(*) AS n, sum(amount_cents) AS total_cents FROM documents"},
            {"answer": "В архиве шесть документов. Всего 18 391,30 BYN."},
        ]
        result = self.ask("Сколько записей у меня в архиве?")
        self.assertIn("шесть", result["message"])
        self.assertIn("error", str(model.call_args_list[1]))
        self.assertIn("error", str(model.call_args_list[2]))
        self.assertIn("error", str(model.call_args_list[3]))
        self.assertIn("6", str(model.call_args_list[4]))
        self.assertIn("18 391,30 BYN", str(model.call_args_list[4]))
        self.assertEqual(len(self.client.get("/api/documents").json()["documents"]), 6)
