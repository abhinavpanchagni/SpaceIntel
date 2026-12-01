"""Hosted embeddings and per-user vector search via Upstash Vector."""
import requests

from app.core.config import settings
from app.services.document_ids import make_point_id


def _request(method: str, path: str, payload=None):
    if not settings.UPSTASH_VECTOR_REST_URL or not settings.UPSTASH_VECTOR_REST_TOKEN:
        raise RuntimeError("Vector index is not configured")
    response = requests.request(
        method, settings.UPSTASH_VECTOR_REST_URL.rstrip("/") + path,
        headers={"Authorization": "Bearer " + settings.UPSTASH_VECTOR_REST_TOKEN},
        json=payload, timeout=45,
    )
    response.raise_for_status()
    return response.json().get("result")


def vector_health() -> bool:
    return isinstance(_request("GET", "/info"), dict)


def _filter(user_id: str, filename: str = None) -> str:
    expression = f"user_id = '{user_id}'"
    if filename:
        escaped = filename.replace("'", "''")
        expression += f" AND filename = '{escaped}'"
    return expression


def delete_document_vectors(user_id: str, filename: str) -> None:
    _request("DELETE", "/delete", {"filter": _filter(user_id, filename)})


def add_chunks_to_index(chunks: list) -> int:
    if not chunks:
        return 0
    delete_document_vectors(chunks[0]["user_id"], chunks[0]["filename"])
    for start in range(0, len(chunks), 100):
        batch = chunks[start:start + 100]
        _request("POST", "/upsert-data", [
            {"id": str(make_point_id(c["user_id"], c["filename"], c["page_number"], c["chunk_index"])),
             "data": c["text"],
             "metadata": {"user_id": c["user_id"], "filename": c["filename"],
                          "page_number": c["page_number"], "chunk_index": c["chunk_index"]}}
            for c in batch
        ])
    return len(chunks)


def search_similar(query: str, top_k: int = 5, user_id: str = None, filename: str = None) -> list:
    if not user_id:
        return []
    results = _request("POST", "/query-data", {
        "data": query, "topK": top_k, "filter": _filter(user_id, filename),
        "includeMetadata": True, "includeData": True,
    }) or []
    return [
        {"chunk": {"text": r.get("data") or "", "page_number": r["metadata"]["page_number"],
                   "chunk_index": r["metadata"]["chunk_index"], "filename": r["metadata"]["filename"],
                   "user_id": r["metadata"]["user_id"]}, "score": r["score"]}
        for r in results
    ]
