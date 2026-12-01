# Tool: find raw lines in a log file that contain some text; one tool per file so tools are easy to find, add and reuse.
import json

from langchain_core.tools import tool

from app.services.log_analysis import list_logs, resolve_log_path, search_log as find_lines

MAX_MATCHES = 10  # keeps one search from flooding Claude's context


@tool
def search_log(file_name: str, query: str) -> str:
    """Search a log file in the log folder for lines containing query (case-insensitive).
    Returns the total match count and the first matching lines with their line numbers."""
    try:
        matches = find_lines(resolve_log_path(file_name), query)
        result = {
            "query": query,
            "match_count": len(matches),
            "shown": min(len(matches), MAX_MATCHES),
            "matches": matches[:MAX_MATCHES],
        }
        return json.dumps(result, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}. Available logs: {list_logs()}"
