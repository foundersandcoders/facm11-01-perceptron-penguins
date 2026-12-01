# Small keyword retrieval over the Markdown notes in KNOWLEDGE_DIR, so the log investigator gets background without an embeddings service.
from pathlib import Path

from app.core.config import settings


def load_chunks() -> list[dict]:
    """Split every .md file in KNOWLEDGE_DIR into one chunk per '## ' section."""
    chunks = []

    for path in sorted(Path(settings.knowledge_dir).glob("*.md")):
        sections = path.read_text(encoding="utf-8").split("\n## ")

        for section in sections[1:]:  # sections[0] is the '# title' and intro
            title, _, content = section.partition("\n")
            chunks.append({"source": path.name, "section": title.strip(), "content": content.strip()})

    return chunks


def _words(text: str) -> set[str]:
    """Lowercase words with surrounding punctuation stripped, so 'NameNode,' matches 'namenode'."""
    return {w.strip(".,:;()[]{}'\"`*-").lower() for w in text.split()} - {""}


def retrieve(query: str, top_k: int = 3) -> list[dict]:
    """The top_k sections sharing the most words with query; sections with no shared words are left out."""
    query_words = _words(query)
    scored = []

    for chunk in load_chunks():
        score = len(query_words & _words(chunk["section"] + " " + chunk["content"]))
        if score:
            scored.append({"score": score, **chunk})

    scored.sort(key=lambda c: c["score"], reverse=True)
    return scored[:top_k]
