# Evaluating a workflow

The harness runs the workflow. You decide what a correct result looks like. A case can check
the answer, structured output, tools used, final state and files produced in one run.

| Case | What the scorer checks |
| --- | --- |
| [Active plans](test_zim_insights.py) | The agent used the live subscription tool only, the headline starts with the expected count and labels it as active subscriptions, and the answer links to the synthetic source. All tools are fakes with the workflow's original schemas. |
| [Outage](test_doc_intel.py) | The real document tools read an incident and recorded 47 minutes. The digest must name the file and mention 47 minutes too. A negative test changes just the digest to 147 minutes. |
| [Large log](test_doc_intel.py) | The harness stored a 62,000-line document, the agent retrieved the fatal event and returned the exact requested line and exception. |

Run from the repository root. Use `-k large_log` to select a case.

```bash
uv run pytest tests/evals -q --eval-runs=2 --eval-report
uv run pytest tests/evals -q -m live --eval-live --eval-report
```

The first command scripts the model's replies. It exercises the graph, tools and checks, and makes no
model calls. A scripted pass says nothing about how often Claude would choose the right tool.
The second uses real Claude on the same synthetic inputs and costs money. Each live run uses the
lower of $0.25 and any configured budget, checked after each graph step. A plain `-m live` run
does not opt into these extra calls.

The terminal shows each verdict and tool sequence. A `!` marks a tool error. An agent can handle
an error correctly, so each scorer decides whether to count it against the answer.
`--eval-report` replaces the local `tests/output/evaluations.json` with per-case metrics, checks
and tool sizes. Scripted runs omit simulated token charges. The normal pytest traces are temporary.

## Add a case

Start with a test in this folder using the `run_case` fixture. For example, given a workflow and
a fake source that returns 17 active plans, a scorer can check typed output and tool selection.

```python
def grade(run):
    return {
        "source": any(t.name == "plans" and not t.failed for t in run.tools),
        "total": (run.result.output or {}).get("total") == 17,
    }
```

Pass the workflow, scorer and scripted messages to `await run_case(workflow, grade, replies)`.
Use `input=` or `prompt=` as for `execute()`. For typed workflows pass `respond_replies=` using
the same format as [fake_claude](../conftest.py). Use a temporary directory for any files.
For a service-backed workflow **replace every real service tool** before calling the fixture.
The fixture clears service settings and blocks the ZIM clients even in live mode. Live mode allows
networking for Claude, so these guards cannot isolate arbitrary new tools. Use synthetic data in both modes.

For a custom runner or an existing benchmark, call the same library directly.

```python
from app.services.evaluation import evaluate

report = await evaluate(workflow, grade, prompt="How many plans are active?")
assert report.passed, report.checks
```

- Return a nonempty dictionary of static labels and Python booleans. Any false check fails the case.
  Invalid inputs and scorer exceptions fail pytest and leave an `incomplete` row. A failed run records its error kind
  and skips the scorer.
- Read the conversation from `run.messages`, tool text from `run.tool_outputs` in message order,
  or document records from `run.state["documents"]`.
- `evaluate` disables LangSmith tracing and revealing personal values in answers. It still runs the
  workflow's actual tools unless the caller replaces them. Keep evidence private. Use static case
  ids and check names because these labels are included in reports.

## Use an existing scorer

Wrap an existing benchmark's verdict in a named boolean inside the workflow test.

```python
def grade(run):
    return {"no_shortcut": score(task, run.messages).verdict == "pass"}

await run_case(workflow, grade, replies, prompt=task.prompt)
```

Change one claim in a scripted reply and verify that execution succeeds while only the intended
check fails. See `test_wrong_digest` in [Doc Intel](test_doc_intel.py).
