from rank_bm25 import BM25Okapi
from app.services.query_rewriter import rewrite_query
from app.services.vector_store import search_similar, client, COLLECTION_NAME
from qdrant_client.models import Filter, FieldCondition, MatchValue
import numpy as np

def get_all_chunks(user_id: str, filename: str = None) -> list:
    if not user_id:
        return []
    try:
        conditions = [FieldCondition(key="user_id", match=MatchValue(value=user_id))]
        if filename:
            conditions.append(FieldCondition(key="filename", match=MatchValue(value=filename)))
        points = []
        offset = None
        while True:
            batch, offset = client.scroll(
                collection_name=COLLECTION_NAME,
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
                scroll_filter=Filter(must=conditions),
            )
            points.extend(batch)
            if offset is None:
                break
        return [
            {
                "text": r.payload["text"],
                "page_number": r.payload["page_number"],
                "chunk_index": r.payload["chunk_index"],
                "filename": r.payload.get("filename", "unknown.pdf"),
                "user_id": r.payload.get("user_id", "global"),
            }
            for r in points
        ]
    except Exception:
        return []

def bm25_search(query: str, chunks: list, top_k: int = 10) -> list:
    if not chunks:
        return []
    tokenized_corpus = [c["text"].lower().split() for c in chunks]
    bm25 = BM25Okapi(tokenized_corpus)
    tokenized_query = query.lower().split()
    scores = bm25.get_scores(tokenized_query)
    top_indices = np.argsort(scores)[::-1][:top_k]
    return [
        {"chunk": chunks[i], "score": float(scores[i]), "rank": rank}
        for rank, i in enumerate(top_indices)
    ]

def reciprocal_rank_fusion(dense_results: list, bm25_results: list, k: int = 60) -> list:
    scores = {}

    def chunk_key(item):
        chunk = item["chunk"]
        return (chunk.get("user_id"), chunk.get("filename"), chunk.get("page_number"), chunk.get("chunk_index"))

    for rank, item in enumerate(dense_results):
        key = chunk_key(item)
        scores[key] = scores.get(key, {"chunk": item["chunk"], "score": 0})
        scores[key]["score"] += 1 / (k + rank + 1)

    for rank, item in enumerate(bm25_results):
        key = chunk_key(item)
        if key not in scores:
            scores[key] = {"chunk": item["chunk"], "score": 0}
        scores[key]["score"] += 1 / (k + rank + 1)

    return sorted(scores.values(), key=lambda x: x["score"], reverse=True)

def hybrid_search(query: str, top_k: int = 5, user_id: str = None, filename: str = None) -> list:
    # Only fetch chunks belonging to this user
    if not user_id:
        return []
    chunks = get_all_chunks(user_id=user_id, filename=filename)
    if not chunks:
        return []

    queries = rewrite_query(query)

    all_dense = []
    all_bm25 = []

    for q in queries:
        all_dense.extend(search_similar(q, top_k=top_k, user_id=user_id, filename=filename))
        all_bm25.extend(bm25_search(q, chunks, top_k=5))

    # Deduplicate
    def chunk_key(item):
        chunk = item["chunk"]
        return (chunk.get("user_id"), chunk.get("filename"), chunk.get("page_number"), chunk.get("chunk_index"))

    seen = set()
    dense_unique = []
    for item in all_dense:
        key = chunk_key(item)
        if key not in seen:
            seen.add(key)
            dense_unique.append(item)

    seen = set()
    bm25_unique = []
    for item in all_bm25:
        key = chunk_key(item)
        if key not in seen:
            seen.add(key)
            bm25_unique.append(item)

    fused = reciprocal_rank_fusion(dense_unique, bm25_unique)
    return fused[:top_k]
