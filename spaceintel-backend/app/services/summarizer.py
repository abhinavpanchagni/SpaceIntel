from app.services.evidence import document_excerpts
from app.services.hybrid_search import get_all_chunks


def get_document_chunks(filename: str, user_id: str = None, limit: int = 50) -> list:
    if not user_id:
        return []
    return [chunk["text"] for chunk in get_all_chunks(user_id, filename)[:limit]]


def summarize_chunks(chunks: list, filename: str = "selected documents") -> str:
    return document_excerpts(chunks, limit=5)["answer"]


def summarize_document(filename: str, user_id: str = None, language: str = "en") -> dict:
    if not user_id:
        return {"error": "Authentication required."}
    chunks = get_all_chunks(user_id, filename)
    if not chunks:
        return {"error": "No content found for this document."}
    result = document_excerpts(chunks, limit=5)
    return {"filename": filename, "summary": result["answer"],
            "chunks_analyzed": len(chunks), "sources": result["sources"]}
