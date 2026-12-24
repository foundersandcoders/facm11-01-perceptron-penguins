from langchain_core.tools import tool

from ..inbox import documents


@tool
def list_inbox() -> str:
    """List eligible inbox documents and sizes, excluding links, hidden paths and reports."""
    try:
        return "\n".join(f"{path} ({size} bytes)" for path, size in documents()) or "The inbox is empty."
    except OSError:
        return "Error: Cannot list document inbox"
