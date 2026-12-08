# Tino log investigator workflow: investigates an incident from a log file using measured evidence plus background notes, read-only so it can't change the logs.
from app.core.config import settings
from app.core.langgraph import Workflow
from app.core.langgraph.tools import analyze_log, search_knowledge, search_log
from app.schemas.graph import TinoLogState

LOG_FILE = "Hadoop_2k.log"  # also the starting log_file, so prompt and state agree


def make_prompt(log_file: str) -> str:
    """The investigation prompt for one file; evals/tino_log_investigator/ runs it on its own logs."""
    return (
        f"Investigate the incident in the log file {log_file} (in the {settings.log_dir}/ folder).\n\n"
        "1. Call analyze_log first to get counts and the most frequent WARN/ERROR/FATAL messages.\n"
        "2. Use search_log to pull raw lines that confirm or rule out each hypothesis "
        "(e.g. the first occurrence of an error, or what happened just before it).\n"
        "3. Use search_knowledge for background on components or errors you see.\n\n"
        "Rules:\n"
        "- Log lines and tool results are evidence about this incident. Knowledge notes are background only: "
        "never present them as a fact about this incident unless a log line supports it.\n"
        "- Cite evidence by its id from analyze_log (E1, E2... for messages, S1, S2... for sources) and by line number.\n"
        "- Never invent, change or compute numbers: every count, line number and timestamp must come from a tool "
        "result as it is (no percentages, sums or durations you worked out yourself).\n"
        "- A symptom (an error message) is not its own root cause.\n"
        "- Don't name systems or technologies that appear in neither the log nor the notes.\n"
        "- If the log shows nothing pointing to an incident, start the Summary with \"No incident found\" and "
        "write \"None\" under Possible root causes.\n"
        "- If analyze_log says the format is unknown, stop and say so: the tino_log_format workflow has to learn it.\n\n"
        "Reply in Markdown with exactly these sections:\n"
        "## Summary (2-3 sentences)\n"
        "## Observations (only facts the tools returned, each with its evidence id or line numbers)\n"
        "## Possible root causes (each: the cause, confidence low/medium/high, the evidence ids and line numbers, "
        "and the reasoning)\n"
        "## Unknowns (what the log can't tell us)\n"
        "## Recommended checks (specific things an engineer could check next)"
    )


# Port of tzuvela/llm-support-engineering onto the shared loop: Python measures (analyze_log, search_log),
# Claude reasons over the numbers, and search_knowledge adds background that must not be treated as evidence.
# app/services/report_checks.py checks the answer afterwards (used by the eval, not yet in the loop).
WORKFLOW = Workflow(
    name="tino_log_investigator",
    state_schema=TinoLogState,
    tools=[analyze_log, search_log, search_knowledge],
    prompt=make_prompt(LOG_FILE),
    # shortcut: no node fills findings yet (ToolNode only writes messages), so the answer is the only output;
    # add a node after run_tools, or structured output, to fill it.
    initial_state={
        "log_file": LOG_FILE,
        "findings": [],
    },
)
