# Tool: read one chunk of a tool result too big for the context (stored by the harness); added to every workflow automatically.
from langchain_core.tools import tool

from app.services.result_store import current_store


@tool
def read_result(result_id: str, chunk: int) -> str:
    """Read one chunk of a stored tool result (one the harness said was too big, e.g. "r1"), with line numbers.
    Chunks are numbered from 1; search_result says which chunk a line is in."""
    try:
        store = current_store.get()
        if store is None:
            return "Error: no stored results in this run."
        return store.read(result_id, chunk)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
