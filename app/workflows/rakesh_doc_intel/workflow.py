# Rakesh doc intel workflow: triages doc_intel_inbox/, runs each document through its own handler, then links findings into a digest. Uses only its own tools.
from app.core.langgraph import Workflow
from app.schemas.graph import RAK_doc_intel_state

from .inbox import DIGEST, INBOX
from .tools import TOOLS

# What each handler pulls out of a document into its record's `extracted` field.
HANDLERS = {
    "incident": "id, severity, started_at, resolved_at, duration_minutes, affected_service, vendor, root_cause, impact",
    "invoice": "invoice_number, vendor, period, amount, currency, due_date, line_items",
    "log": "service, time_range, error_count, first_error_at, last_error_at, top_errors",
    "contract": "parties, effective_date, end_date, sla_terms, service_credits, notice_periods",
    "unknown": "anything useful, or leave it empty",
}
HANDLER_LINES = "\n".join(f"- {name}: {fields}" for name, fields in HANDLERS.items())

WORKFLOW = Workflow(
    name="rakesh_doc_intel",
    state_schema=RAK_doc_intel_state,
    tools=TOOLS,
    prompt=(
        f"You are a document intelligence agent for the inbox {INBOX}/.\n\n"
        "1. Triage: call list_inbox, then read_document each file. Pick its handler and call "
        "record_document with status 'classified'. If a file can't be read, record it with "
        "status 'failed', handler 'unknown' and the error, classified by its name and extension.\n"
        "2. Handle: for each classified document, call record_document again with status "
        "'processed' and the fields its handler extracts:\n"
        f"{HANDLER_LINES}\n"
        "3. Intel: compare the processed documents with each other. Look for the same vendor, "
        "times that overlap, contract terms that an incident breaks, and money that is owed "
        "or can be claimed back. Show the arithmetic.\n"
        f"4. Call write_digest with a Markdown report ({DIGEST}): a table of every document "
        "(path, handler, status, summary), then 'Findings' linking documents together, then "
        "'Recommended actions'.\n\n"
        "Call tools for several files at once where you can. Finish with a short summary of the findings."
    ),
    initial_state={
        "inbox_path": str(INBOX),
        "documents": {},
        "errors": [],
    },
    recursion_limit=60,  # two record_document passes per file plus reads need more than the default 20 node visits
)
