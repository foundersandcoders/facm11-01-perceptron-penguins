# Graph state schemas workflows choose from; every one extends AgentState so the shared loop always finds messages.
import operator
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """The state passed between nodes, from START to END."""

    # This reducer appends new messages instead of replacing old ones.
    messages: Annotated[list[BaseMessage], add_messages]


class ZimState(AgentState):
    """AgentState plus the evidence gathered while investigating a ZIM incident."""

    # The user's Cognito details (e.g. sub, email, status). Overwritten.
    cognito_user: dict | None

    # The Stripe payment reference (e.g. a payment intent ID). Overwritten.
    stripe_ref: str | None

    # Log lines pulled from Kibana. Appended, not replaced.
    kibana_logs: Annotated[list[str], operator.add]


# Where a document is in the doc intel pipeline: classified by triage, processed by its handler, or failed.
DocStatus = Literal["classified", "processed", "failed"]

# Which rakesh_doc_intel handler extracts a document's fields; all handlers live inside that workflow.
DocHandler = Literal["incident", "invoice", "log", "contract", "unknown"]


class DocumentRecord(TypedDict, total=False):
    """Everything known about one file. total=False: each stage fills in its own fields."""

    path: str  # relative to the inbox, e.g. "contracts/acme.pdf"; also the key in documents
    extension: str  # e.g. ".pdf"; used to pick a reader for binary files
    size_bytes: int
    status: DocStatus
    content_type: str  # what the content is, e.g. "incident report", "invoice", "log"
    summary: str  # one line
    handler: DocHandler  # which rakesh_doc_intel handler processes it
    extracted: dict  # the fields its handler pulled out, e.g. {"amount": "4,800.00 GBP"}
    error: str | None  # why this file failed, when status is "failed"


class RAK_doc_intel_state(AgentState):
    """AgentState plus one record per document in the inbox, for the rakesh_doc_intel workflow."""

    # The folder being surveyed. Overwritten.
    inbox_path: str

    # One DocumentRecord per file, keyed by path. Merged (a | b), so a step can update
    # one file without resending the rest; a later update to the same path replaces it.
    documents: Annotated[dict[str, DocumentRecord], operator.or_]

    # Problems not tied to a single file (e.g. inbox missing). Appended, not replaced.
    errors: Annotated[list[str], operator.add]


class TinoLogState(AgentState):
    """AgentState plus the log being investigated, for the tino_log_investigator workflow."""

    # The log file's name inside LOG_DIR, e.g. "Hadoop_2k.log". Overwritten.
    log_file: str

    # Root-cause hypotheses found so far. Appended, not replaced. Nothing fills it yet.
    findings: Annotated[list[str], operator.add]
