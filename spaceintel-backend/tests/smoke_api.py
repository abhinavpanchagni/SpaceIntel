"""Run with: python tests/smoke_api.py (uses a temporary SQLite database)."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ApiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database_path = Path(__file__).resolve().parents[1] / f"audit_api_{uuid4().hex}.db"
        os.environ["DATABASE_URL"] = f"sqlite:///./{cls.database_path.name}"
        os.environ["SECRET_KEY"] = "test-only-secret"
        os.environ["GROQ_API_KEY"] = "test-only-groq"
        os.environ["COHERE_API_KEY"] = "test-only-cohere"

        from app.main import app
        from app.routes import documents

        cls.manifest_path = Path(__file__).resolve().parent / f".smoke_manifest_{uuid4().hex}.json"
        documents.MANIFEST_FILE = str(cls.manifest_path)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        from app.core.database import engine

        engine.dispose()
        cls.database_path.unlink(missing_ok=True)
        cls.manifest_path.unlink(missing_ok=True)

    def test_auth_documents_history_and_report(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/documents/list").status_code, 401)
        self.assertEqual(self.client.post("/documents/export-report", json={"messages": []}).status_code, 401)

        registered = self.client.post("/auth/register", json={
            "email": "smoke@example.com", "username": "smoke", "password": "securepass",
        })
        self.assertEqual(registered.status_code, 200, registered.text)
        logged_in = self.client.post("/auth/login", json={
            "email": "smoke@example.com", "password": "securepass",
        })
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        headers = {"Authorization": f"Bearer {logged_in.json()['access_token']}"}

        self.assertEqual(self.client.get("/documents/list", headers=headers).json(), [])
        self.assertEqual(self.client.get("/history/sessions", headers=headers).json(), {"sessions": []})
        invalid_upload = self.client.post("/documents/upload", headers=headers, files={
            "file": ("../bad.pdf", b"not a pdf", "application/pdf"),
        })
        self.assertEqual(invalid_upload.status_code, 400)

        from app.routes import documents

        filename = f"smoke-{uuid4().hex}.pdf"
        file_path = Path(documents.UPLOAD_DIR) / f"1_{filename}"
        try:
            with patch.object(documents, "extract_text_from_pdf", return_value={
                "pages": [{"page_number": 1, "text": "A satellite orbits Earth."}],
                "total_pages": 1,
                "metadata": {"agency": "NASA", "year": "2026"},
            }), patch.object(documents, "chunk_text", return_value=[{
                "text": "A satellite orbits Earth.", "page_number": 1, "chunk_index": 0,
            }]), patch.object(documents, "add_chunks_to_index") as indexed, \
                    patch.object(documents, "delete_document_vectors") as removed:
                upload = self.client.post("/documents/upload", headers=headers, files={
                    "file": (filename, b"%PDF-1.4\n%%EOF", "application/pdf"),
                })
                self.assertEqual(upload.status_code, 200, upload.text)
                indexed.assert_called_once()
                self.assertEqual(len(self.client.get("/documents/list", headers=headers).json()), 1)
                pdf = self.client.get(f"/documents/pdf/{filename}", headers=headers)
                self.assertEqual(pdf.status_code, 200, pdf.text)
                self.assertTrue(pdf.content.startswith(b"%PDF"))
                deleted = self.client.delete(f"/documents/delete/{filename}", headers=headers)
                self.assertEqual(deleted.status_code, 200, deleted.text)
                removed.assert_called_once_with("1", filename)
                self.assertEqual(self.client.get("/documents/list", headers=headers).json(), [])
        finally:
            file_path.unlink(missing_ok=True)
        self.assertEqual(self.client.post("/documents/compare", headers=headers, json={
            "filename1": "a.pdf", "filename2": "b.pdf",
        }).status_code, 404)
        guarded = self.client.post("/query/ask", headers=headers, json={"question": "Who won the match?"})
        self.assertEqual(guarded.status_code, 200, guarded.text)
        self.assertEqual(guarded.json()["category"], "GUARDRAIL")
        translated = self.client.post("/news/translate", json={
            "language": "en", "articles": [{"id": "one", "title": "Launch", "summary": "A mission."}],
        })
        self.assertEqual(translated.status_code, 200, translated.text)
        self.assertEqual(translated.json()["items"][0]["title"], "Launch")

        report = self.client.post("/documents/export-report", headers=headers, json={
            "messages": [{"role": "user", "content": "What is a satellite?"},
                         {"role": "bot", "content": "A spacecraft in orbit."}],
        })
        self.assertEqual(report.status_code, 200, report.text)
        self.assertTrue(report.content.startswith(b"%PDF"))

    def test_websocket_rejects_anonymous_search(self):
        with self.client.websocket_connect("/ws/ask") as websocket:
            websocket.send_json({"question": "Tell me about space missions"})
            response = websocket.receive_json()
            self.assertEqual(response["type"], "error")
            with self.assertRaises(WebSocketDisconnect) as closed:
                websocket.receive_text()
            self.assertEqual(closed.exception.code, 1008)

    def test_query_agent_modes(self):
        from app.services import agent, hybrid_search, reranker, qa_service, summarizer, comparator

        self.client.post("/auth/register", json={
            "email": "agent-smoke@example.com", "username": "agent-smoke", "password": "securepass",
        })
        login = self.client.post("/auth/login", json={
            "email": "agent-smoke@example.com", "password": "securepass",
        })
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        chunks = [{"chunk": {
            "text": "The satellite was launched into orbit.",
            "page_number": 1, "chunk_index": 0, "filename": "doc.pdf", "user_id": "2",
        }, "score": 1.0}]
        answer = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Document answer"))])

        with patch.object(hybrid_search, "hybrid_search", return_value=chunks) as search, \
                patch.object(reranker, "rerank_chunks", return_value=chunks), \
                patch.object(qa_service, "client") as qa_client, \
                patch.object(summarizer, "llm") as summary_llm, \
                patch.object(comparator, "llm") as comparison_llm, \
                patch.object(agent, "llm") as agent_llm:
            qa_client.chat.completions.create.return_value = answer
            summary_llm.invoke.return_value = SimpleNamespace(content="Document summary")
            comparison_llm.invoke.return_value = SimpleNamespace(content="Document comparison")
            for category, expected in [
                ("SIMPLE", "Document answer"),
                ("SUMMARY", "Document summary"),
                ("COMPARISON", "Document comparison"),
            ]:
                with self.subTest(category=category):
                    agent_llm.invoke.return_value = SimpleNamespace(content=category)
                    response = self.client.post("/query/ask", headers=headers, json={
                        "question": "Explain this space mission", "filename": "doc.pdf",
                    })
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["answer"], expected)
            self.assertTrue(all(call.kwargs.get("filename") == "doc.pdf" for call in search.call_args_list))

    def test_authenticated_websocket_stream(self):
        from app.routes import stream

        self.client.post("/auth/register", json={
            "email": "websocket-smoke@example.com", "username": "websocket-smoke", "password": "securepass",
        })
        login = self.client.post("/auth/login", json={
            "email": "websocket-smoke@example.com", "password": "securepass",
        })
        self.assertEqual(login.status_code, 200, login.text)
        token = login.json()["access_token"]
        chunks = [{"chunk": {
            "text": "This satellite studies Earth from orbit.",
            "page_number": 1, "chunk_index": 0, "filename": "doc.pdf", "user_id": "3",
        }, "score": 1.0}]
        model_chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Answer text"))])
        strategy = {"top_k": 3, "rerank_k": 3, "max_tokens": 512, "label": "Quick Answer", "category": "SIMPLE"}

        with patch.object(stream, "get_history", return_value=[]), \
                patch.object(stream, "check_rate_limit", return_value=True), \
                patch.object(stream, "get_cached_response", return_value=None), \
                patch.object(stream, "classify_node", return_value={"strategy": strategy}), \
                patch.object(stream, "hybrid_search", return_value=chunks) as search, \
                patch.object(stream, "rerank_chunks", return_value=chunks), \
                patch.object(stream, "client") as model_client, \
                patch.object(stream, "save_turn") as save, \
                patch.object(stream, "fact_check_answer", return_value=[]), \
                patch.object(stream, "set_cached_response"):
            model_client.chat.completions.create.return_value = iter([model_chunk])
            with self.client.websocket_connect("/ws/ask") as websocket:
                websocket.send_json({
                    "question": "Explain this space satellite", "token": token,
                    "filename": "doc.pdf", "language": "en",
                })
                self.assertEqual(websocket.receive_json()["type"], "strategy")
                message = websocket.receive_json()
                self.assertEqual((message["type"], message["content"]), ("token", "Answer text"))
                done = websocket.receive_json()
                self.assertEqual(done["type"], "done")
                self.assertEqual(done["sources"][0]["filename"], "doc.pdf")
                self.assertTrue(done["session_id"])
            self.assertEqual(search.call_args.kwargs["filename"], "doc.pdf")
            save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
