# Tool: show the first lines of a log file, or a varied sample from all of it, so Claude can work out its format; one tool per file so tools are easy to find, add and reuse.
import json

from langchain_core.tools import tool

from app.services.log_analysis import list_logs, read_sample, read_varied_sample, resolve_log_path

MAX_LINES = 50  # enough to see a format, too few to flood Claude's context


@tool
def read_log_sample(file_name: str, lines: int = 20, mode: str = "start") -> str:
    """Show lines of a log file in the log folder (at most 50), with their line numbers.
    mode "start": the first non-empty lines. mode "varied": the first 5 lines, then one example of every value in
    each column that has only a few values (e.g. every level the file uses), from anywhere in the file, rarest first.
    Use both before proposing a format: unusual levels and errors often only appear late in a log."""
    try:
        path, count = resolve_log_path(file_name), max(1, min(lines, MAX_LINES))
        if mode not in ("start", "varied"):
            return 'Error: mode is "start" or "varied"'
        sample = read_varied_sample(path, count) if mode == "varied" else read_sample(path, count)
        return json.dumps({"file": file_name, "mode": mode, "lines": sample}, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}. Available logs: {list_logs()}"
