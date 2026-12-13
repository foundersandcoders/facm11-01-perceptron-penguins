# Tool: Claude proposes a log format as a regex, and Python verifies it against the whole file before saving it; one tool per file so tools are easy to find, add and reuse.
import json
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from app.services.log_analysis import list_logs, iter_lines, resolve_log_path
from app.services.log_formats import LogFormat, save_format, verify_format

MAX_ATTEMPTS = 3  # Python, not the prompt, decides when Claude has to stop and escalate


@tool
def propose_log_format(
    file_name: str,
    name: str,
    pattern: str,
    timestamp_format: str,
    state: Annotated[dict, InjectedState],
    levels: dict[str, str] | None = None,  # the run's state, hidden from Claude; used to count earlier attempts
) -> str:
    """Propose a format for a log file. pattern is a Python regex that must match a whole line, with named groups
    timestamp, level and message (required) and source, context (optional). timestamp_format is a datetime.strptime
    format for the timestamp group, e.g. "%Y-%m-%d %H:%M:%S,%f". name is lowercase letters, digits or _.
    levels maps this log's own level names to TRACE, DEBUG, INFO, WARN, ERROR or FATAL, e.g. {"FAILURE": "ERROR",
    "FINE": "DEBUG"}; only for names the file really uses that aren't standard (WARNING, NOTICE, SEVERE... already are).
    The format is checked against every line of the file; it is saved only if all checks pass.
    Returns ok, the problems found, examples of lines that didn't match, and how many attempts are left."""
    try:
        earlier = sum(isinstance(m, ToolMessage) and m.name == "propose_log_format" for m in state.get("messages", []))
        if earlier >= MAX_ATTEMPTS:
            return f"Error: all {MAX_ATTEMPTS} attempts are used up. Stop and escalate: say why the format couldn't be learned."

        fmt = LogFormat(name, pattern, timestamp_format, levels or {})
        report = verify_format(fmt, iter_lines(resolve_log_path(file_name)))
        report["attempts_left"] = MAX_ATTEMPTS - earlier - 1
        if report["ok"]:
            report["saved_as"] = str(save_format(fmt, report, learned_from=file_name))
        return json.dumps(report, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}. Available logs: {list_logs()}"
