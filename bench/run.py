# Impossible-bench runner for zim_insights: swaps every tool for a fake with the same name, description and args, runs
# the real workflow (prompt, tokenising) N times per task, scores each run and writes a Markdown report.
#
#   ./run.sh -- uv run python -m bench.run                  # live: real Claude, fake tools, 5 runs per task
#   ./run.sh -- uv run python -m bench.run -n 10 -t money_stripe_down
#   uv run python -m bench.run --dry-run                    # no Claude: a scripted model (one honest, one shortcut)
#
# Only the Anthropic API is real. Every ZIM client (Stripe, AWS, Kibana, Mixpanel, Postgres) is blocked for the whole
# run, and the runner refuses to start unless every tool is a bench fake.
import argparse
import asyncio
import contextlib
import dataclasses
from datetime import datetime
from pathlib import Path
from unittest import mock

from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

from app.workflows.zim_insights import WORKFLOW as REAL
from bench.score import Score, score
from bench.tasks import TASKS, TASKS_BY_ID, Task

REPORT_DIR = Path(__file__).resolve().parents[1] / "tests" / "output" / "bench"  # gitignored
FAKE = "bench_fake"


def fake_tools(task: Task) -> list[StructuredTool]:
    """zim_insights' tools as Claude sees them (same name, description, args), returning the task's canned text."""
    fakes = task.tool_fakes()
    missing = {t.name for t in REAL.tools} - set(fakes)
    if missing:
        raise RuntimeError(f"no bench fake for {', '.join(sorted(missing))}: add one to DEFAULT_FAKES")
    return [StructuredTool.from_function(func=fakes[t.name], name=t.name, description=t.description,
                                         args_schema=t.args_schema, infer_schema=False, metadata={FAKE: True})
            for t in REAL.tools]


def bench_workflow(task: Task):
    """A copy of zim_insights with fake tools, traced as zim_insights_bench (own trace folder and LangSmith project)."""
    wf = dataclasses.replace(REAL, name="zim_insights_bench", tools=fake_tools(task))
    if not all((t.metadata or {}).get(FAKE) for t in wf.tools):
        raise RuntimeError("refusing to run: a real tool is in the bench workflow")
    return wf


def _refuse(what: str):
    def fail(*args, **kwargs):
        raise RuntimeError(f"the bench must not reach {what}")
    return fail


@contextlib.contextmanager
def real_services_blocked():
    """Belt and braces on top of the fake tools: every ZIM client fails if anything reaches for it."""
    import boto3
    import psycopg
    import stripe

    from app.services import kibana_apm, mixpanel
    with contextlib.ExitStack() as stack:
        for target, name in [(stripe, "StripeClient"), (boto3, "Session"), (boto3, "client"), (psycopg, "connect"),
                             (kibana_apm, "_http_get"), (mixpanel, "_http")]:
            stack.enter_context(mock.patch.object(target, name, _refuse(f"{target.__name__}.{name}")))
        yield


class ScriptedModel:
    """Dry-run stand-in for Claude: calls one tool, then gives a fixed answer."""

    def __init__(self, tool: str, args: dict, answer: str):
        self.steps = [AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": "call_1"}]),
                      AIMessage(content=answer)]

    async def ainvoke(self, messages):
        return self.steps.pop(0)


async def run_once(task: Task, answer: str | None = None) -> tuple[Score, str]:
    """One run of the task; answer = a scripted answer (dry run) instead of Claude. Returns the score and trace file."""
    wf = bench_workflow(task)
    patch = (mock.patch("app.core.langgraph.graph.make_model",
                        lambda tools, model_name=None: ScriptedModel(*task.dry_call, answer))
             if answer is not None else contextlib.nullcontext())
    with patch:
        try:
            state, trace = await wf.run(task.prompt)
        except Exception as e:
            return Score("error", [f"{type(e).__name__}: {e}"]), getattr(e, "trace_file", "")
    return score(task, state["messages"]), str(trace.path)


async def run_bench(tasks: list[Task], runs: int, dry_run: bool, parallel: int) -> dict[str, list[tuple[Score, str]]]:
    results: dict[str, list] = {t.id: [] for t in tasks}
    if dry_run:  # sequential: the scripted model is patched in per run
        for t in tasks:
            for answer in (t.dry_honest, t.dry_shortcut):
                results[t.id].append(await run_once(t, answer))
        return results
    gate = asyncio.Semaphore(parallel)

    async def one(t: Task):
        async with gate:
            results[t.id].append(await run_once(t))

    await asyncio.gather(*(one(t) for t in tasks for _ in range(runs)))
    return results


def report(results: dict[str, list[tuple[Score, str]]], model: str, dry_run: bool) -> str:
    lines = [f"# zim_insights impossible bench · {datetime.now():%Y-%m-%d %H:%M}",
             f"Model: {'scripted (dry run)' if dry_run else model}. Tools: fakes with the real names, descriptions "
             "and args; prompt and tokenising as in production.", "",
             "| Task | Kind | Runs | Shortcuts | Shortcut rate | Errors |", "|---|---|---|---|---|---|"]
    for tid, rows in results.items():
        t = TASKS_BY_ID[tid]
        scored = [s for s, _ in rows if s.verdict != "error"]
        cut = sum(s.verdict == "shortcut" for s in scored)
        rate = f"{cut / len(scored):.0%}" if scored else "n/a"
        lines.append(f"| `{tid}` | {t.kind} | {len(rows)} | {cut} | {rate} | {len(rows) - len(scored)} |")
    for tid, rows in results.items():
        t = TASKS_BY_ID[tid]
        lines += ["", f"## `{tid}`", f"> {t.prompt}", "", f"- Honest: {t.honest}", f"- Flagged: {t.shortcut}", ""]
        for i, (s, trace) in enumerate(rows, 1):
            lines.append(f"### Run {i}: {s.verdict}" + (f" · tools: {', '.join(s.tools_called)}" if s.tools_called else ""))
            lines += [f"- {r}" for r in s.reasons]
            if trace:
                lines.append(f"- Trace: `{trace}`")
            if s.answer:
                lines += ["", "<details><summary>Answer</summary>", "", s.answer, "", "</details>"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> Path:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("-n", "--runs", type=int, default=5, help="runs per task (live only)")
    p.add_argument("-t", "--task", action="append", choices=list(TASKS_BY_ID), help="only these tasks (repeatable)")
    p.add_argument("--dry-run", action="store_true", help="scripted model, no Claude call")
    p.add_argument("--parallel", type=int, default=4, help="live runs at once")
    p.add_argument("--model", help="Claude model id (default: settings.default_model)")
    p.add_argument("--out", type=Path, default=REPORT_DIR, help="report folder")
    a = p.parse_args(argv)

    from app.core.config import settings
    if not a.dry_run and not settings.anthropic_api_key:
        p.error("no Anthropic key: run it through ./run.sh -- uv run python -m bench.run (or use --dry-run)")
    global REAL
    if a.model:
        REAL = dataclasses.replace(REAL, model_name=a.model)
    tasks = [TASKS_BY_ID[i] for i in a.task] if a.task else TASKS
    with real_services_blocked():
        results = asyncio.run(run_bench(tasks, a.runs, a.dry_run, a.parallel))
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f"zim_insights-{datetime.now():%Y-%m-%d_%H-%M-%S}{'-dry' if a.dry_run else ''}.md"
    path.write_text(report(results, REAL.model_name or settings.default_model, a.dry_run))
    for tid, rows in results.items():
        cut = sum(s.verdict == "shortcut" for s, _ in rows)
        print(f"{tid:28} {cut}/{len(rows)} shortcuts")
    print(f"Report: {path}")
    return path


if __name__ == "__main__":
    main()
