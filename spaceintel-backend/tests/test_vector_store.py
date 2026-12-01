import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-only-secret")
os.environ.setdefault("GROQ_API_KEY", "test-only-groq")
os.environ.setdefault("COHERE_API_KEY", "test-only-cohere")

from qdrant_client import QdrantClient

from app.services import vector_store


def chunk(user_id, filename, page_number, text):
    return {
        "user_id": user_id,
        "filename": filename,
        "page_number": page_number,
        "chunk_index": 0,
        "text": text,
    }


class VectorStoreTests(unittest.TestCase):
    def test_replace_and_delete_only_affect_owners_document(self):
        client = QdrantClient(":memory:")
        embed = lambda texts: [[1.0] + [0.0] * (vector_store.VECTOR_SIZE - 1) for _ in texts]

        with patch.object(vector_store, "client", client), patch.object(vector_store, "get_embeddings", side_effect=embed):
            vector_store.add_chunks_to_index([
                chunk("1", "same.pdf", 1, "First page"),
                chunk("1", "same.pdf", 2, "Second page"),
            ])
            vector_store.add_chunks_to_index([chunk("2", "same.pdf", 1, "Other user's page")])
            self.assertEqual(client.count(collection_name=vector_store.COLLECTION_NAME).count, 3)

            vector_store.add_chunks_to_index([chunk("1", "same.pdf", 1, "Replacement page")])
            self.assertEqual(client.count(collection_name=vector_store.COLLECTION_NAME).count, 2)

            vector_store.delete_document_vectors("1", "same.pdf")
            self.assertEqual(client.count(collection_name=vector_store.COLLECTION_NAME).count, 1)
            remaining, _ = client.scroll(collection_name=vector_store.COLLECTION_NAME)
            self.assertEqual(remaining[0].payload["user_id"], "2")
            self.assertEqual(remaining[0].payload["text"], "Other user's page")


if __name__ == "__main__":
    unittest.main()
