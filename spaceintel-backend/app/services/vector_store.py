from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct, Filter, FilterSelector, FieldCondition, MatchValue
from app.core.config import settings
from app.services.document_ids import make_point_id

COLLECTION_NAME = "spaceintel"
VECTOR_SIZE = 384

client = QdrantClient(url=settings.QDRANT_URL)
_model = None

def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model

def document_filter(user_id: str, filename: str) -> Filter:
    return Filter(must=[
        FieldCondition(key="user_id", match=MatchValue(value=user_id)),
        FieldCondition(key="filename", match=MatchValue(value=filename)),
    ])


def delete_document_vectors(user_id: str, filename: str) -> None:
    ensure_collection()
    client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(filter=document_filter(user_id, filename)),
        wait=True,
    )

def ensure_collection():
    try:
        existing = [c.name for c in client.get_collections().collections]
        if COLLECTION_NAME not in existing:
            client.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE)
            )
    except Exception as e:
        raise RuntimeError(f"Qdrant not reachable at {settings.QDRANT_URL}: {e}")

def get_embeddings(texts: list) -> list:
    return get_model().encode(texts, show_progress_bar=True, convert_to_numpy=True).tolist()

def add_chunks_to_index(chunks: list) -> int:
    if not chunks:
        return 0
    ensure_collection()
    texts = [c["text"] for c in chunks]
    embeddings = get_embeddings(texts)

    points = [
        PointStruct(
            id=make_point_id(chunks[i]["user_id"], chunks[i]["filename"], chunks[i]["page_number"], chunks[i]["chunk_index"]),
            vector=embeddings[i],
            payload={
                "text": chunks[i]["text"],
                "page_number": chunks[i]["page_number"],
                "chunk_index": chunks[i]["chunk_index"],
                "filename": chunks[i].get("filename", "unknown.pdf"),
                "user_id": chunks[i].get("user_id", "global"),
            }
        )
        for i in range(len(chunks))
    ]

    delete_document_vectors(chunks[0]["user_id"], chunks[0]["filename"])
    client.upsert(collection_name=COLLECTION_NAME, points=points, wait=True)
    return client.count(collection_name=COLLECTION_NAME).count

def search_similar(query: str, top_k: int = 5, user_id: str = None, filename: str = None) -> list:
    if not user_id:
        return []
    ensure_collection()
    count = client.count(collection_name=COLLECTION_NAME).count
    if count == 0:
        return []

    query_vector = get_model().encode([query], convert_to_numpy=True).tolist()[0]

    conditions = [FieldCondition(key="user_id", match=MatchValue(value=user_id))]
    if filename:
        conditions.append(FieldCondition(key="filename", match=MatchValue(value=filename)))
    search_filter = Filter(must=conditions)

    results = client.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vector,
        limit=top_k,
        query_filter=search_filter
    ).points

    return [
        {
            "chunk": {
                "text": r.payload["text"],
                "page_number": r.payload["page_number"],
                "chunk_index": r.payload["chunk_index"],
                "filename": r.payload.get("filename", "unknown.pdf"),
                "user_id": r.payload.get("user_id", "global"),
            },
            "score": r.score
        }
        for r in results
    ]
