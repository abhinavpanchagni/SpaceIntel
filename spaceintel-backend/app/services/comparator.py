from app.services.evidence import document_excerpts, supported_passages
from app.services.hybrid_search import get_all_chunks


def get_document_chunks(filename: str, user_id: str = None, limit: int = 20) -> list:
    if not user_id:
        return []
    return [chunk["text"] for chunk in get_all_chunks(user_id, filename)[:limit]]


def compare_chunks(query: str, chunks: list) -> str:
    return supported_passages(query, chunks, limit=4)["answer"]


def compare_documents(filename1: str, filename2: str, user_id: str = None, language: str = "en") -> dict:
    if not user_id:
        return {"error": "Authentication required."}
    chunks1 = get_all_chunks(user_id, filename1)
    chunks2 = get_all_chunks(user_id, filename2)
    if not chunks1 or not chunks2:
        return {"error": "One or both documents have no content."}
    first = document_excerpts(chunks1, limit=3)
    second = document_excerpts(chunks2, limit=3)
    return {"filename1": filename1, "filename2": filename2,
            "comparison": f"{filename1}\n\n{first['answer']}\n\n{filename2}\n\n{second['answer']}",
            "sources": first["sources"] + second["sources"]}
