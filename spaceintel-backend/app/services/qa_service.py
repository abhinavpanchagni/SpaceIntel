from groq import Groq
from app.core.config import settings
from app.services.hybrid_search import hybrid_search
from app.services.reranker import rerank_chunks

client = Groq(api_key=settings.GROQ_API_KEY)

def is_space_related(question: str) -> bool:
    # Allow non-English questions through (Hindi, Tamil, Telugu etc.)
    non_ascii = sum(1 for c in question if ord(c) > 127)
    if non_ascii > 2:
        return True

    space_keywords = [
        "space", "satellite", "mission", "rocket", "launch", "orbit",
        "moon", "mars", "planet", "asteroid", "galaxy", "star", "solar",
        "nasa", "isro", "esa", "spacex", "astronaut", "spacecraft",
        "telescope", "cosmos", "universe", "astronomy", "aerospace",
        "chandrayaan", "gaganyaan", "pslv", "gslv", "lvm", "sslv",
        "lunar", "venus", "jupiter", "saturn", "earth observation",
        "propulsion", "payload", "reentry", "gravity", "atmosphere",
        "landing", "lander", "rover", "crater", "orbit", "probe",
        "its", "their", "this mission", "the mission", "it launched",
        "tell me more", "what about", "more about", "when was",
        "where did", "how did", "what happened", "explain", "describe"
    ]
    question_lower = question.lower()
    return any(keyword in question_lower for keyword in space_keywords)

def is_clean_text(text: str) -> bool:
    if not text.strip():
        return False
    readable = sum(1 for char in text if char.isprintable() or char in "\n\t")
    return readable / len(text) >= 0.9 and "\ufffd" not in text

def generate_answer(question: str, chunks: list, max_tokens: int = 1024) -> tuple[str, list]:
    relevant_chunks = [c for c in chunks if is_clean_text(c["chunk"]["text"])]
    if not relevant_chunks:
        return "No relevant documents found. Please upload space research documents first.", []

    context = "\n\n".join(
        f"[{c['chunk'].get('filename', 'unknown.pdf')}, Page {c['chunk']['page_number']}]: {c['chunk']['text']}"
        for c in relevant_chunks
    )
    prompt = f"""You are SpaceIntel, an AI assistant for space research documents.
Answer only from the document context. If the context does not support an answer, say so.

Context:
{context}

Question: {question}

Answer:"""
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=max_tokens,
    )
    sources = [
        {
            "page_number": c["chunk"]["page_number"],
            "text": c["chunk"]["text"][:200],
            "filename": c["chunk"].get("filename", "unknown.pdf"),
        }
        for c in relevant_chunks
    ]
    return response.choices[0].message.content or "", sources


def answer_question(question: str, top_k: int = 5, user_id: str = None) -> dict:
    if not is_space_related(question):
        return {
            "answer": "SpaceIntel is restricted to space research topics only. Please ask questions related to space missions, satellites, or aerospace.",
            "sources": []
        }

    if not user_id:
        return {"answer": "Authentication required.", "sources": []}

    raw_chunks = hybrid_search(question, top_k=max(top_k, 10), user_id=user_id)
    relevant_chunks = rerank_chunks(question, raw_chunks, top_k=5)

    if not relevant_chunks:
        return {
            "answer": "No relevant documents found. Please upload space research documents first.",
            "sources": []
        }

    answer, sources = generate_answer(question, relevant_chunks)
    return {"answer": answer, "sources": sources}
