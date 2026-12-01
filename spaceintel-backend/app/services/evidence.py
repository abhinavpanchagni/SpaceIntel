"""Extract answers from uploaded documents without inventing factual text."""
import re

NO_EVIDENCE = "I couldn't find a relevant passage in your uploaded documents to support an answer."
EVIDENCE_HEADING = "Document evidence:"
LEGACY_UNVERIFIED = "This earlier answer predates source verification. Ask again to see document passages."
STOPWORDS = {
    "a", "an", "and", "are", "about", "can", "did", "do", "does", "for", "from",
    "how", "in", "is", "it", "of", "on", "or", "the", "their", "this", "to",
    "was", "were", "what", "when", "where", "which", "who", "why", "with",
    "tell", "me", "summarize", "compare", "explain", "document", "documents",
}
MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"}
QUESTION_CUES = {
    "budget": {"budget", "cost", "price", "funding", "$", "₹"},
    "cost": {"budget", "cost", "price", "funding", "$", "₹"},
    "launch": {"launch", "launched", "liftoff"},
}
SYNONYMS = {"lunar": "moon", "landed": "land", "landing": "land",
            "launched": "launch", "launching": "launch"}


def _terms(value: str) -> set[str]:
    return {SYNONYMS.get(word, word) for word in re.findall(r"[\w]+", value.lower())
            if len(word) > 2 and word not in STOPWORDS}


def _passages(text: str):
    normalized = re.sub(r"\s+", " ", text).strip()
    for sentence in re.split(r"(?<=[.!?])\s+", normalized):
        sentence = sentence.strip()
        if 20 <= len(sentence) <= 800:
            yield sentence


def supported_passages(question: str, chunks: list, limit: int = 3) -> dict:
    """Return only literal passages selected from retrieved document chunks."""
    query_terms = _terms(question)
    if not query_terms or not chunks:
        return {"answer": NO_EVIDENCE, "sources": [], "fact_check": []}
    candidates = []
    seen = set()
    question_lower = question.lower()
    required_cues = [options for cue, options in QUESTION_CUES.items() if cue in query_terms]
    for rank, item in enumerate(chunks):
        chunk = item.get("chunk", item)
        text = chunk.get("text", "")
        for passage in _passages(text):
            key = passage.casefold()
            if key in seen:
                continue
            seen.add(key)
            passage_terms = _terms(passage)
            overlap = len(query_terms & passage_terms)
            if not overlap or overlap / len(query_terms) < 0.5:
                continue
            if any(not any(cue in passage.lower() for cue in options) for options in required_cues):
                continue
            score = overlap / max(len(query_terms), 1)
            score += overlap / max(len(passage_terms), 1) * 0.25
            score += 0.05 / (rank + 1)
            if "when" in question_lower and (re.search(r"\b(?:19|20)\d{2}\b", passage) or MONTHS & passage_terms):
                score += 0.25
            candidates.append((score, passage, chunk))
    candidates.sort(key=lambda row: row[0], reverse=True)
    selected = candidates[:limit]
    if not selected:
        return {"answer": NO_EVIDENCE, "sources": [], "fact_check": []}
    lines = []
    sources = []
    facts = []
    for _, passage, chunk in selected:
        filename = chunk.get("filename", "unknown.pdf")
        page = chunk.get("page_number", 1)
        lines.append(f"> {passage}\n\nSource: {filename}, page {page}")
        sources.append({"filename": filename, "page_number": page, "text": passage})
        facts.append({"claim": passage, "supported": True})
    return {"answer": EVIDENCE_HEADING + "\n\n" + "\n\n".join(lines),
            "sources": sources, "fact_check": facts}


def document_excerpts(chunks: list, limit: int = 5) -> dict:
    """Select literal opening passages for document summaries and comparisons."""
    passages = []
    for item in chunks:
        chunk = item.get("chunk", item)
        for passage in _passages(chunk.get("text", "")):
            passages.append((passage, chunk))
            if len(passages) >= limit:
                break
        if len(passages) >= limit:
            break
    if not passages:
        return {"answer": NO_EVIDENCE, "sources": [], "fact_check": []}
    sources = [{"filename": chunk.get("filename", "unknown.pdf"),
                "page_number": chunk.get("page_number", 1), "text": passage}
               for passage, chunk in passages]
    answer = EVIDENCE_HEADING + "\n\n" + "\n\n".join(
        f"> {source['text']}\n\nSource: {source['filename']}, page {source['page_number']}"
        for source in sources
    )
    return {"answer": answer, "sources": sources,
            "fact_check": [{"claim": source["text"], "supported": True} for source in sources]}


def safe_history_answer(answer: str) -> str:
    if answer == NO_EVIDENCE or answer.startswith(EVIDENCE_HEADING + "\n\n"):
        return answer
    return LEGACY_UNVERIFIED
