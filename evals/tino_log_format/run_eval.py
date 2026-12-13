# Runs tino_log_format on LogHub samples and two synthetic logs whose unusual levels start after line 100,000, and scores it in plain Python: saved exactly when it should be, parses the file, finds every level.
import json
import tempfile
from dataclasses import replace
from pathlib import Path

from app.core.config import settings
from app.services.log_analysis import iter_lines, resolve_log_path
from app.services.log_formats import MIN_MATCH_RATE, load_formats, verify_format
from app.workflows.tino_log_format import WORKFLOW, make_prompt
from evals.runner import main, run_workflow
from evals.tino_log_format import make_logs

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


def finds_every_level(outputs: dict, reference_outputs: dict) -> dict:
    """The saved format finds at least must_find lines per level ("ERROR|FATAL" sums both), including ones that only
    appear late, and maps the log's own level names sensibly (level_map). 1 when there's nothing to check."""
    saved = saved_format(outputs)
    must_find, level_map = reference_outputs.get("must_find", {}), reference_outputs.get("level_map", {})
    if saved is None or not (must_find or level_map):
        return {"key": "finds_every_level", "score": 1, "comment": ""}
    fmt = load_formats()[saved]
    found = verify_format(fmt, iter_lines(resolve_log_path(reference_outputs["log_file"])))["levels"]
    problems = [f"{levels}: {sum(found.get(level, 0) for level in levels.split('|'))} < {n}"
                for levels, n in must_find.items() if sum(found.get(level, 0) for level in levels.split("|")) < n]
    problems += [f"{raw} -> {fmt.levels.get(raw)} (want {allowed})"
                 for raw, allowed in level_map.items() if fmt.levels.get(raw) not in allowed]
    return {"key": "finds_every_level", "score": int(not problems), "comment": "; ".join(problems)}


async def target(inputs: dict) -> dict:
    workflow = replace(WORKFLOW, prompt=make_prompt(inputs["log_file"]))
    return await run_workflow(workflow, workflow.prompt)


if __name__ == "__main__":
    settings.log_formats_dir = tempfile.mkdtemp(prefix="log_formats_eval_")  # every eval starts knowing only built-ins
    make_logs.write(Path(settings.log_dir))  # the synthetic logs (about 9 MB each), rewritten identically every run
    main("Evaluate tino_log_format (needs the LogHub samples in logs/)", "tino-log-format", CASES, target,
         [correct_outcome, parses_file, finds_every_level])
