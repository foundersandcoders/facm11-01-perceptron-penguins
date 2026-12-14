# rakesh_doc_intel's own tools, kept out of the shared app/core/langgraph/tools/ so no other workflow sees or changes them.
from .calculate_sla import calculate_sla
from .list_inbox import list_inbox
from .read_document import read_document
from .record_document import record_document
from .write_digest import write_digest

TOOLS = [list_inbox, read_document, record_document, calculate_sla, write_digest]
