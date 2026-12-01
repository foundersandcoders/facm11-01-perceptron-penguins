# Tino log investigator workflow: investigates an incident from a log file using measured evidence plus background notes, read-only so it can't change the logs.
from app.core.config import settings
from app.core.langgraph import Workflow
from app.core.langgraph.tools import analyze_log, search_knowledge, search_log
from app.schemas.graph import TinoLogState

LOG_FILE = "Hadoop_2k.log"  # also the starting log_file, so prompt and state agree

# Port of tzuvela/llm-support-engineering onto the shared loop: Python measures (analyze_log, search_log),
# Claude reasons over the numbers, and search_knowledge adds background that must not be treated as evidence.
WORKFLOW = Workflow(
    name="tino_log_investigator",
    state_schema=TinoLogState,
    tools=[analyze_log, search_log, search_knowledge],
    prompt=(
        f"Investigate the incident in the log file {LOG_FILE} (in the {settings.log_dir}/ folder).\n\n"
        "1. Call analyze_log first to get counts and the most frequent WARN/ERROR/FATAL messages.\n"
        "2. Use search_log to pull raw lines that confirm or rule out each hypothesis "
        "(e.g. the first occurrence of an error, or what happened just before it).\n"
        "3. Use search_knowledge for background on components or errors you see.\n\n"
        "Rules:\n"
        "- Log lines and tool results are evidence about this incident. Knowledge notes are background only: "
        "never present them as a fact about this incident unless a log line supports it.\n"
        "- Never invent or change numbers, line numbers, timestamps, sources or messages.\n"
        "- A symptom (an error message) is not its own root cause.\n"
        "- Don't name systems or technologies that appear in neither the log nor the notes.\n\n"
        "Reply in Markdown with exactly these sections:\n"
        "## Summary (2-3 sentences)\n"
        "## Observations (only facts the tools returned, each with line numbers)\n"
        "## Possible root causes (each: the cause, confidence low/medium/high, the evidence with line numbers, "
        "and the reasoning)\n"
        "## Unknowns (what the log can't tell us)\n"
        "## Recommended checks (specific things an engineer could check next)"
    ),
    # shortcut: no node fills findings yet (ToolNode only writes messages), so the answer is the only output;
    # add a node after run_tools, or structured output, to fill it.
    initial_state={
        "log_file": LOG_FILE,
        "findings": [],
    },
)
