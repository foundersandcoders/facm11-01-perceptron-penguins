# Tool: save one DocumentRecord into RAK_doc_intel_state.documents; returns a Command because ToolNode only writes messages otherwise.
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from app.schemas.graph import DocHandler, DocStatus

from ..inbox import inbox_file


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
        file = inbox_file(path)
        record = {
            "path": path,
            "extension": file.suffix,
            "size_bytes": file.stat().st_size,  # also checks the file exists
            "status": status,
            "content_type": content_type,
            "summary": summary,
            "handler": handler,
            "extracted": extracted or {},
            "error": error,
        }
        message = ToolMessage(f"Recorded {path} as {status} ({handler})", tool_call_id=tool_call_id)
        return Command(update={"documents": {path: record}, "messages": [message]})

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
