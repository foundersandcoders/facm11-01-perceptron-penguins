# The inbox folder and a path check shared by rakesh_doc_intel's own tools, so none of them can touch files outside it.
from pathlib import Path

INBOX = Path("doc_intel_inbox")  # relative to the repo root, where the app runs from
DIGEST = "_digest.md"  # written by write_digest; skipped by list_inbox so a rerun doesn't read its own output


def inbox_file(path: str) -> Path:
    """Resolve a path relative to the inbox; raise if it points outside it."""
    target = (INBOX / path).resolve()
    if not target.is_relative_to(INBOX.resolve()):
        raise ValueError(f"{path} is outside {INBOX}/")
    return target
