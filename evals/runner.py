# Shared eval runner: runs a workflow on each case, scores it with plain-Python evaluators and prints a table; with --langsmith it records the same run as a LangSmith experiment so versions can be compared.
import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

from langchain_core.messages import ToolMessage

from app.core.langgraph import Workflow
from app.core.logging import setup_logging
from app.core.monitoring import langsmith_enabled, setup_langsmith
from app.services.trace_logger import log

Target = Callable[[dict], Awaitable[dict]]
Evaluator = Callable[[dict, dict], dict]  # (outputs, reference_outputs) -> {"key", "score", "comment"}


async def run_workflow(workflow: Workflow, prompt: str) -> dict:
    """Run one case and keep what the evaluators need: the answer, every tool result, and where the trace is."""
    state, trace = await workflow.run(prompt)
    messages = state.get("messages", [])
    text = lambda m: m.content if isinstance(m.content, str) else str(m.content)
    return {
        "answer": messages[-1].text if messages else "",
        "tool_outputs": [text(m) for m in messages if isinstance(m, ToolMessage)],
        "trace_file": str(trace.path),
    }


def load_cases(path: Path, split: str) -> list[dict]:
    cases = json.loads(path.read_text())
    return [c for c in cases if split == "all" or c.get("split", "dev") == split]


def parse_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--split", default="dev", choices=["dev", "holdout", "all"], help="which cases to run")
    parser.add_argument("--repetitions", type=int, default=1, help="run every case this many times")
    parser.add_argument("--langsmith", action="store_true", help="also record a LangSmith experiment")
    return parser.parse_args()


async def run_local(cases: list[dict], target: Target, evaluators: list[Evaluator], repetitions: int) -> None:
    """Run every case, print one row per run and a total per evaluator."""
    totals = {ev.__name__: 0.0 for ev in evaluators}
    runs = 0
    for case in cases:
        for _ in range(repetitions):
            outputs = await target(case)
            results = [ev(outputs, case) for ev in evaluators]
            runs += 1
            for ev, result in zip(evaluators, results):
                totals[ev.__name__] += result["score"]
            scores = "  ".join(f"{r['key']}={r['score']:.0f}" for r in results)
            log(f"{case['case']:<20} {scores}  {outputs['trace_file']}")
            for r in results:
                if r.get("comment") and not r["score"]:
                    log(f"    {r['key']}: {r['comment']}", "warning")
    log("TOTAL  " + "  ".join(f"{name}={score:.0f}/{runs}" for name, score in totals.items()))


async def run_langsmith(dataset: str, cases_path: Path, split: str, target: Target, evaluators: list[Evaluator],
                        prefix: str, repetitions: int) -> None:
    """Upload the cases as a dataset (first time only) and run them as an experiment, with the same evaluators."""
    from langsmith import Client, aevaluate
    from langsmith.schemas import ExampleCreate

    client = Client()
    if not client.has_dataset(dataset_name=dataset):
        created = client.create_dataset(dataset, description=f"Cases from {cases_path}")
        client.create_examples(dataset_id=created.id, examples=[
            ExampleCreate(inputs={"case": c["case"], "log_file": c["log_file"]}, reference_outputs=c,
                          split=c.get("split", "dev"))
            for c in json.loads(cases_path.read_text())
        ])
        log(f"created LangSmith dataset {dataset}")

    data = client.list_examples(dataset_name=dataset, splits=None if split == "all" else [split])
    await aevaluate(target, data=data, evaluators=evaluators, experiment_prefix=prefix,
                    num_repetitions=repetitions, max_concurrency=2, client=client)


def main(description: str, dataset: str, cases_path: Path, target: Target, evaluators: list[Evaluator]) -> None:
    args = parse_args(description)
    setup_logging()
    setup_langsmith()
    if args.langsmith:
        if not langsmith_enabled():
            raise SystemExit("--langsmith needs LANGSMITH_TRACING=true and LANGSMITH_API_KEY")
        asyncio.run(run_langsmith(dataset, cases_path, args.split, target, evaluators, dataset, args.repetitions))
    else:
        asyncio.run(run_local(load_cases(cases_path, args.split), target, evaluators, args.repetitions))
