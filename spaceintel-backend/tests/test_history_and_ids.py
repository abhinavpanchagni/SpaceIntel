import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-only-secret")
os.environ.setdefault("GROQ_API_KEY", "test-only-groq")
os.environ.setdefault("COHERE_API_KEY", "test-only-cohere")

from app.core.database import Base, engine
from app.models.chat_history import ChatHistory
from app.services import memory
from app.services.document_ids import make_point_id


class FakeRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, _ttl, value):
        self.values[key] = value

    def delete(self, key):
        self.values.pop(key, None)


class HistoryAndIdsTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        memory.redis_client = FakeRedis()

    def test_document_point_ids_include_user_page_and_chunk(self):
        base = make_point_id("1", "same.pdf", 1, 0)
        self.assertNotEqual(base, make_point_id("2", "same.pdf", 1, 0))
        self.assertNotEqual(base, make_point_id("1", "same.pdf", 2, 0))
        self.assertNotEqual(base, make_point_id("1", "same.pdf", 1, 1))
        self.assertEqual(base, make_point_id("1", "same.pdf", 1, 0))

    def test_history_keeps_latest_turns_and_isolates_users(self):
        for number in range(8):
            self.assertTrue(memory.save_turn("1", f"question {number}", f"answer {number}", "session-a"))
        self.assertTrue(memory.save_turn("2", "secret question", "secret answer", "session-a"))

        history = memory.get_history("1", "session-a")
        self.assertEqual([turn["question"] for turn in history], [f"question {number}" for number in range(2, 8)])
        self.assertEqual(len(memory.get_session_messages("1", "session-a")), 8)
        self.assertEqual(len(memory.get_session_messages("2", "session-a")), 1)
        self.assertEqual(memory.get_sessions("1")[0]["title"], "question 0")

        memory.rename_session("1", "session-a", "Research notes")
        self.assertTrue(memory.save_turn("1", "later question", "later answer", "session-a"))
        self.assertEqual(memory.get_sessions("1")[0]["title"], "Research notes")
        memory.clear_history("1", "session-a")
        self.assertEqual(memory.get_session_messages("1", "session-a"), [])
        self.assertEqual(len(memory.get_session_messages("2", "session-a")), 1)


if __name__ == "__main__":
    unittest.main()
