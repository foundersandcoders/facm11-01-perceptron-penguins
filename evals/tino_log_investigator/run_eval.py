# Runs tino_log_investigator on synthetic logs with a known cause and scores each report in plain Python: right cause, and the report checks.
import re
from dataclasses import replace
from pathlib import Path

from app.core.config import settings
from app.services.report_checks import NO_INCIDENT, check_report, sections
from app.workflows.tino_log_investigator import WORKFLOW, make_prompt
from evals.runner import main, run_workflow

HERE = Path(__file__).parent
CASES = HERE / "cases.json"


def mentions(text: str, keywords: list[str]) -> bool:
    """Whole-word, case-insensitive, so "RM" doesn't match "confirm"."""
    return any(re.search(rf"\b{re.escape(k)}\b", text, re.IGNORECASE) for k in keywords)


def correct_cause(outputs: dict, reference_outputs: dict) -> dict:
    """An incident log: an expected keyword in Possible root causes. A healthy log: the Summary says no incident."""
    found = sections(outputs["answer"])
    said_no_incident = NO_INCIDENT in found.get("summary", "").lower()
    if not reference_outputs["incident"]:
        return {"key": "correct_cause", "score": int(said_no_incident),
                "comment": "" if said_no_incident else "a healthy log was reported as an incident"}
    hit = not said_no_incident and mentions(found.get("possible root causes", ""), reference_outputs["cause_keywords"])
    return {"key": "correct_cause", "score": int(hit),
            "comment": "" if hit else f"none of {reference_outputs['cause_keywords']} in Possible root causes"}


def report_checks(outputs: dict, reference_outputs: dict) -> dict:
    """Sections present, cited ids real, and no number that no tool returned."""
    problems = check_report(outputs["answer"], outputs["tool_outputs"])
    return {"key": "report_checks", "score": int(not problems), "comment": "; ".join(problems)}


async def target(inputs: dict) -> dict:
    """The workflow as configured, with only the prompt and starting log_file pointed at this case's file."""
    workflow = replace(WORKFLOW, prompt=make_prompt(inputs["log_file"]),
                       initial_state={**WORKFLOW.initial_state, "log_file": inputs["log_file"]})
    return await run_workflow(workflow, workflow.prompt)


if __name__ == "__main__":
    settings.log_dir = str(HERE / "logs")  # the tools read this eval's logs, not logs/
    main("Evaluate tino_log_investigator", "tino-log-investigator", CASES, target, [correct_cause, report_checks])
