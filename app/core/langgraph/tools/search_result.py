# Tool: find lines in a tool result too big for the context (stored by the harness); added to every workflow automatically.
from langchain_core.tools import tool

from app.services.result_store import current_store


@tool
def search_result(result_id: str, text: str) -> str:
    """Search a stored tool result (one the harness said was too big, e.g. "r1") for lines containing text,
    case-insensitive. Returns how many lines match and the first 20, each with its line and chunk number."""
    try:
        return current_store.get().search(result_id, text)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
