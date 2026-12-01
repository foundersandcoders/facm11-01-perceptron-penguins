# Tool: summarise a log file (level counts, top WARN/ERROR messages with line numbers); one tool per file so tools are easy to find, add and reuse.
import json

from langchain_core.tools import tool

from app.services.log_analysis import build_evidence, list_logs, resolve_log_path


@tool
def analyze_log(file_name: str) -> str:
    """Summarise a log file in the log folder: record count, time range, counts per level, and the most
    frequent WARN/ERROR/FATAL messages and sources, each with an example line number. Start here."""
    try:
        evidence = build_evidence(resolve_log_path(file_name))
        return json.dumps(evidence, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}. Available logs: {list_logs()}"
