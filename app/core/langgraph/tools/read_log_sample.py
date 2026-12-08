# Tool: show the first lines of a log file so Claude can work out its format; one tool per file so tools are easy to find, add and reuse.
import json

from langchain_core.tools import tool

from app.services.log_analysis import list_logs, read_sample, resolve_log_path

MAX_LINES = 50  # enough to see a format, too few to flood Claude's context


@tool
def read_log_sample(file_name: str, lines: int = 20) -> str:
    """Show the first non-empty lines of a log file in the log folder (at most 50), with their line numbers.
    Use it to work out the file's format before proposing one."""
    try:
        sample = read_sample(resolve_log_path(file_name), max(1, min(lines, MAX_LINES)))
        return json.dumps({"file": file_name, "lines": sample}, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}. Available logs: {list_logs()}"
