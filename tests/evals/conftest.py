# Pytest supplies isolation, selection, failure reporting and a fresh fixture set per repetition.
import json
from dataclasses import replace

import pytest

from app.core.config import settings
from app.services.evaluation import evaluate
from tests.conftest import clear_service_settings
from tests.zim.conftest import no_real_zim_services  # noqa: F401 - reuse the autouse client and local-config guard


@pytest.fixture(autouse=True)
def isolate_model(request, monkeypatch):
    if request.node.get_closest_marker("live"):
        clear_service_settings(monkeypatch, keep={
            "anthropic_api_key", "default_model", "max_cost_usd", "tracelog_dir",
        })


def pytest_addoption(parser):
    parser.addoption("--eval-runs", type=int, default=1, help="Repeat each workflow case with fresh fixtures")
    parser.addoption("--eval-report", action="store_true", help="Write tests/output/evaluations.json")
    parser.addoption("--eval-live", action="store_true", help="Use Claude on synthetic fixtures (also pass -m live)")


def pytest_generate_tests(metafunc):
    if "run_case" not in metafunc.fixturenames:
        return
    runs = metafunc.config.getoption("--eval-runs")
    if runs < 1:
        raise pytest.UsageError("--eval-runs must be positive")
    live = metafunc.config.getoption("--eval-live")
    mode = "live" if live else "scripted"
    marks = [pytest.mark.live] if live else []
    metafunc.parametrize("run_case", [
        pytest.param(mode, id=f"{mode}-{n}", marks=marks) for n in range(1, runs + 1)
    ], indirect=True)


@pytest.fixture
def run_case(request, fake_claude):
    async def run(workflow, score, replies, *, respond_replies=None, **kwargs):
        # Keep a failed row even if setup or the scorer raises. Pytest retains the exception locally.
        row = dict(case=request.node.nodeid, mode=request.param, workflow=workflow.name, passed=False,
                   usage=None, tools=[], checks={}, error_kind="incomplete")
        request.node.user_properties.append(("evaluation", row))
        if request.param == "scripted":
            fake_claude(replies, respond_replies)
        else:
            if not settings.anthropic_api_key:
                pytest.fail("--eval-live needs ANTHROPIC_API_KEY")
            budgets = [0.25, settings.max_cost_usd, workflow.max_cost_usd]
            workflow = replace(workflow, max_cost_usd=min(b for b in budgets if b is not None))

        report = await evaluate(workflow, score, **kwargs)
        row.update(report.model_dump(mode="json"))
        if request.param == "scripted" and report.usage:
            # The fake Claude supplies pretend token counts. Never quote these as real usage.
            row["usage"] = report.usage.model_dump(include={"steps", "tool_errors", "duration_ms"})
        assert report.passed, report.error_kind or [name for name, ok in report.checks.items() if not ok]

    return run


def pytest_terminal_summary(terminalreporter):
    rows = [
        value
        for outcome in ("passed", "failed")
        for test in terminalreporter.stats.get(outcome, [])
        for key, value in test.user_properties if key == "evaluation"
    ]
    if rows:
        terminalreporter.write_sep("=", "Workflow evaluations")
    for row in rows:
        usage = row["usage"] or {}
        cost = usage.get("cost_usd")
        price = f" · ${cost:.4f}" if cost is not None else ""
        names = [t["name"] + ("!" if t["failed"] else "") for t in row["tools"]]
        failed = [key for key, ok in row["checks"].items() if not ok]
        reason = row["error_kind"] or ", ".join(failed) or "no checks"
        verdict = "PASS" if row["passed"] else f"FAIL ({reason})"
        terminalreporter.write_line(
            f"{verdict}  {row['case']}  {usage.get('duration_ms', '?')} ms{price}  {' → '.join(names)}"
        )
    if terminalreporter.config.getoption("--eval-report"):
        path = terminalreporter.config.rootpath / "tests/output/evaluations.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=2) + "\n")
        terminalreporter.write_line(f"Report written to {path}")
