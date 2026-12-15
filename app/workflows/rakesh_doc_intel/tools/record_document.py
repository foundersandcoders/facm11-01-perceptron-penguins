# Tool: save one DocumentRecord into RAK_doc_intel_state.documents; returns a Command because ToolNode only writes messages otherwise.
from pathlib import Path
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from pydantic import ValidationError

from app.schemas.graph import DocHandler, DocStatus
from app.services.pii_vault import current_vault

from ..inbox import open_document
from ..schemas import SCHEMAS


@tool
def record_document(
    tool_call_id: Annotated[str, InjectedToolCallId],  # filled in by LangGraph, hidden from Claude
    path: str,
    status: DocStatus,
    content_type: str,
    summary: str,
    handler: DocHandler,
    extracted: dict | None = None,
    error: str | None = None,
) -> Command | str:
    """Save what you found about one document. Call again for the same path to update it
    (e.g. status 'classified' after triage, then 'processed' with the handler's extracted fields).
    Use status 'failed' with an error when a document can't be read."""
    try:
        with open_document(path) as (_, size):
            extension = Path(path).suffix
        if status == "processed" and handler in SCHEMAS:
            try:
                model = SCHEMAS[handler].model_validate(extracted or {})
                extracted = model.model_dump(mode="json", exclude_none=True)
            except ValidationError as exc:
                problems = [
                    ".".join(map(str, item["loc"])) + " " + item["msg"]
                    for item in exc.errors(include_input=False)
                ]
                return "Error: Invalid extraction. " + "; ".join(problems)
        elif status != "processed":
            extracted = {}
        record = {
            "path": path,
            "extension": extension,
            "size_bytes": size,
            "status": status,
            "content_type": content_type,
            "summary": summary,
            "handler": handler,
            "extracted": extracted or {},
            "error": error,
        }
        # The shared tool wrapper restores arguments but cannot mask a LangGraph Command.
        if vault := current_vault.get():
            record = vault.tokenise(record)
            path = record["path"]
        message = ToolMessage(f"Recorded {path} as {status} ({handler})", tool_call_id=tool_call_id)
        return Command(update={"documents": {path: record}, "messages": [message]})

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
