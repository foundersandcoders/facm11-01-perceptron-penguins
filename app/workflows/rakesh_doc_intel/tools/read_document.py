# Tool: read one text document from the inbox; rakesh_doc_intel's own, confined to doc_intel_inbox/.
from langchain_core.tools import tool

from ..inbox import inbox_file


@tool
def read_document(path: str) -> str:
    """Read a text document, by its path relative to the inbox (as list_inbox shows it)."""
    try:
        return inbox_file(path).read_text(encoding="utf-8")

    except UnicodeDecodeError:  # shortcut: no PDF/image/Office parser yet, add one when real binaries arrive
        return f"Error: {path} is binary, not text; it can't be read yet."
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
