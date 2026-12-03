# Tool: list every document in the inbox with its size; rakesh_doc_intel's own, so it only ever sees doc_intel_inbox/.
from langchain_core.tools import tool

from ..inbox import DIGEST, INBOX


@tool
def list_inbox() -> str:
    """List every document in the inbox, in all subfolders, as 'path (bytes)' lines."""
    try:
        files = [
            p for p in sorted(INBOX.rglob("*"))
            if p.is_file() and not p.name.startswith(".") and p.name != DIGEST
        ]
        if not files:
            return "The inbox is empty."
        return "\n".join(f"{p.relative_to(INBOX)} ({p.stat().st_size} bytes)" for p in files)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
