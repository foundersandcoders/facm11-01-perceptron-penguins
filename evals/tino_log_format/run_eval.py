# Runs tino_log_format on public LogHub samples and scores it in plain Python: was a format saved exactly when it should be, and does it really parse the file.
import json
import tempfile
from dataclasses import replace
from pathlib import Path

from app.core.config import settings
from app.services.log_analysis import iter_lines, resolve_log_path
from app.services.log_formats import MIN_MATCH_RATE, load_formats, verify_format
from app.workflows.tino_log_format import WORKFLOW, make_prompt
from evals.runner import main, run_workflow

CASES = Path(__file__).parent / "cases.json"


def saved_format(outputs: dict) -> str | None:
    """The name of the format propose_log_format saved in this run, if any."""
    for text in outputs["tool_outputs"]:
        try:
            result = json.loads(text)
        except ValueError:
            continue
        if isinstance(result, dict) and result.get("saved_as"):
            return Path(result["saved_as"]).stem
    return None


def correct_outcome(outputs: dict, reference_outputs: dict) -> dict:
    """learned: a format was saved. escalated: none was, and the answer says ESCALATED."""
    saved = saved_format(outputs)
    if reference_outputs["expected"] == "learned":
        return {"key": "correct_outcome", "score": int(saved is not None), "comment": "" if saved else "nothing saved"}
    ok = saved is None and "ESCALATED" in outputs["answer"]
    return {"key": "correct_outcome", "score": int(ok), "comment": "" if ok else f"saved {saved} or didn't escalate"}


def parses_file(outputs: dict, reference_outputs: dict) -> dict:
    """Checked again here, independently of the tool: the saved format parses the file. 1 when nothing was meant to be saved."""
    saved = saved_format(outputs)
    if saved is None:
        return {"key": "parses_file", "score": int(reference_outputs["expected"] != "learned"), "comment": ""}
    report = verify_format(load_formats()[saved], iter_lines(resolve_log_path(reference_outputs["log_file"])))
    return {"key": "parses_file", "score": int(report["ok"] and report["match_rate"] >= MIN_MATCH_RATE),
            "comment": "; ".join(report["problems"])}


async def target(inputs: dict) -> dict:
    workflow = replace(WORKFLOW, prompt=make_prompt(inputs["log_file"]))
    return await run_workflow(workflow, workflow.prompt)


if __name__ == "__main__":
    settings.log_formats_dir = tempfile.mkdtemp(prefix="log_formats_eval_")  # every eval starts knowing only built-ins
    main("Evaluate tino_log_format (needs the LogHub samples in logs/)", "tino-log-format", CASES, target,
         [correct_outcome, parses_file])
