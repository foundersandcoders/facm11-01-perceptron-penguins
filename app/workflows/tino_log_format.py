# Tino log format workflow: Claude proposes a regex for an unknown log format and Python verifies it before saving, so no code Claude writes ever runs.
from app.core.config import settings
from app.core.langgraph import Workflow
from app.core.langgraph.tools import propose_log_format, read_log_sample
from app.core.langgraph.tools.propose_log_format import MAX_ATTEMPTS
from app.schemas.graph import AgentState

LOG_FILE = "Zookeeper_2k.log"  # a public LogHub sample in a format the investigator doesn't know yet


def make_prompt(log_file: str) -> str:
    """The prompt for learning one file's format; evals/tino_log_format/ runs it on several files."""
    return (
        f"Learn the format of the log file {log_file} (in the {settings.log_dir}/ folder), so the log investigator "
        "can read it.\n\n"
        "1. Call read_log_sample twice: mode \"start\" for its first lines, then mode \"varied\" for lines from the whole "
        "file. Unusual levels and errors often first appear thousands of lines in.\n"
        "2. Write a Python regex that matches a whole line, with named groups timestamp, level and message, "
        "plus source and context if the lines have them, and a datetime.strptime format for the timestamp. "
        "If the file uses level names that aren't standard (e.g. FAILURE, FINE, CONFIG), pass levels mapping each "
        "one to TRACE, DEBUG, INFO, WARN, ERROR or FATAL by what it means.\n"
        "3. Call propose_log_format. Python checks it against every line of the file and saves it only if it passes.\n"
        "4. If it's rejected, read the problems and the lines that didn't match, fix the pattern and try again. "
        f"You have {MAX_ATTEMPTS} attempts in total.\n\n"
        "Rules:\n"
        "- Don't loosen the pattern until anything matches (e.g. (?P<message>.*) for the whole line): every group "
        "must capture the real field.\n"
        "- Make the level group match every level the file uses, not just the ones in the first lines (e.g. \\w+, "
        "not INFO|WARN).\n"
        "- Map only real severities. Never map a field that isn't one (a process name, a flag, a node) to make a level: "
        "if the lines have no log level, or the attempts run out, escalate: the investigator can't use this file.\n"
        "- Report only what the tools returned; never claim a format was saved unless propose_log_format said ok.\n\n"
        "Reply in Markdown with exactly these sections:\n"
        "## Result (LEARNED <name> or ESCALATED, and one sentence why)\n"
        "## Format (the pattern and timestamp format, in code blocks)\n"
        "## Verification (lines checked, matched, the levels found and any level mapping, as the tool returned them)\n"
        "## Notes (lines that didn't match and why, or what a person would need to do)"
    )


WORKFLOW = Workflow(
    name="tino_log_format",
    state_schema=AgentState,
    tools=[read_log_sample, propose_log_format],
    prompt=make_prompt(LOG_FILE),
)
