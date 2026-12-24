from langchain_core.tools import tool

from app.services.pii_vault import tokenise_text

from ..inbox import DIGEST, save_digest


@tool
def write_digest(content: str) -> str:
    """Write the final Markdown report, replacing the last one."""
    try:
        content = tokenise_text(content)
        save_digest(content)
        return f"Wrote {len(content)} characters to {DIGEST}"
    except OSError as exc:
        return f"Error: Cannot write digest ({type(exc).__name__})"
