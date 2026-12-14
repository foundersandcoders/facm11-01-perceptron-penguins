"""Write a masked digest to a fixed destination outside the model's control."""
import os
from pathlib import Path

from langchain_core.tools import tool

from app.core.config import settings
from app.services.pii_vault import tokenise_text

from ..inbox import DIGEST, inbox_file


@tool
def write_digest(content: str) -> str:
    """Write the final Markdown report, replacing the last one."""
    try:
        content = tokenise_text(content)
        if os.getenv("DOC_INTEL_DIGEST_IN_TRACES") == "true":
            folder = Path(settings.tracelog_dir) / "rakesh_doc_intel"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / DIGEST
        else:
            target = inbox_file(DIGEST)
        if target.is_symlink():
            return "Error: Invalid digest destination"
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {DIGEST}"
    except OSError as exc:
        return f"Error: Cannot write digest ({type(exc).__name__})"
    except ValueError as exc:
        return f"Error: {exc}"
