import os
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-only-secret")

from app.services import vector_store


class VectorStoreTests(unittest.TestCase):
    def test_index_and_search_keep_user_and_filename_filters(self):
        chunks = [{"user_id": "7", "filename": "moon.pdf", "page_number": 1,
                   "chunk_index": 0, "text": "The lunar lander touched down."}]
        with patch.object(vector_store, "_request") as request:
            self.assertEqual(vector_store.add_chunks_to_index(chunks), 1)
            delete_call, upsert_call = request.call_args_list
            self.assertEqual(delete_call.args[:2], ("DELETE", "/delete"))
            self.assertEqual(delete_call.args[2]["filter"], "user_id = '7' AND filename = 'moon.pdf'")
            self.assertEqual(upsert_call.args[:2], ("POST", "/upsert-data"))
            self.assertEqual(upsert_call.args[2][0]["metadata"]["user_id"], "7")
            self.assertEqual(upsert_call.args[2][0]["data"], chunks[0]["text"])

            request.return_value = [{"data": chunks[0]["text"], "metadata": upsert_call.args[2][0]["metadata"],
                                     "score": 0.9}]
            results = vector_store.search_similar("lunar landing", user_id="7", filename="moon.pdf")
            self.assertEqual(results[0]["chunk"]["text"], chunks[0]["text"])
            self.assertEqual(request.call_args.args[2]["filter"], "user_id = '7' AND filename = 'moon.pdf'")
            self.assertEqual(vector_store.search_similar("lunar landing", user_id=None), [])


if __name__ == "__main__":
    unittest.main()
