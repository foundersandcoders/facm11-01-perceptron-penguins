# Tool: write the run's intel digest to doc_intel_inbox/_digest.md; the only file rakesh_doc_intel ever writes.
from langchain_core.tools import tool

from ..inbox import DIGEST, inbox_file


@tool
def write_digest(content: str) -> str:
    """Write the final intel digest (Markdown) to the inbox, replacing the last one."""
    try:
        inbox_file(DIGEST).write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {DIGEST}"

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
