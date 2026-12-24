# Negative controls for local scoring, evidence privacy and tool diagnostics.
from unittest.mock import MagicMock

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langsmith import traceable, tracing_context
from pydantic import ValidationError

from app.core.langgraph import Workflow
from app.schemas.graph import AgentState
from app.services.evaluation import Evaluation, evaluate, tool_results
from app.workflows import default
from tests.conftest import ai
from tests.evals.test_zim_insights import LINK, SOURCE, active_plans, synthetic_workflow


@pytest.mark.parametrize("tool_name,headline,failed", [
    (SOURCE, "21 active subscriptions", "active_plans"),
    ("cognito_user_counts", "17 active plan subscriptions", "stripe_only"),
])
async def test_a_completed_run_can_fail_a_check(fake_claude, tool_name, headline, failed):
    fake_claude([
        ai(tool_calls=[{"name": tool_name, "id": "1", "args": {}}]),
        ai(f"**{headline}**\n17 active plan subscriptions in the footnote [Stripe]({LINK})"),
    ])
    report = await evaluate(synthetic_workflow(), active_plans)
    assert report.error_kind is None and not report.passed
    assert [key for key, value in report.checks.items() if not value] == [failed]
    assert report.tools[0].failed == (tool_name != SOURCE)


async def test_failed_execution_retains_usage_and_skips_scoring(fake_claude):
    fake_claude([ai("Incomplete", stop_reason="max_tokens")])
    report = await evaluate(default.WORKFLOW, lambda run: pytest.fail("scored a truncated response"))
    assert not report.passed and report.error_kind == "limit" and report.checks == {}
    assert report.usage.steps == 1


async def test_typed_output_and_input_validation(fake_claude):
    model, _ = fake_claude([ai("Done")], [
        {"parsed": default.SuiteReport(passed=3, failed=1, summary="Done")},
    ])
    with pytest.raises(ValueError):
        await evaluate(default.WORKFLOW, lambda run: {}, input={"project_dir": []})
    assert model.calls == 0
    report = await evaluate(default.WORKFLOW, lambda run: {"suite": run.result.output["failed"] == 1})
    assert report.passed and model.calls == 1


def test_empty_checks_and_truthy_strings_cannot_pass():
    run = dict(workflow="test", run_id="1", usage=None, tools=[], error_kind=None)
    assert not Evaluation(**run, checks={}).passed
    with pytest.raises(ValidationError):
        Evaluation(**run, checks={"wrong type": "false"})


def test_unnamed_parallel_results_are_matched_by_id():
    calls = ai(tool_calls=[{"name": name, "id": name + "-1", "args": {}} for name in ["first", "second"]])
    results = tool_results([calls, ToolMessage("failed", tool_call_id="second-1", status="error"),
                            ToolMessage("recorded", tool_call_id="first-1")])
    assert [(r.name, r.failed) for r in results] == [("second", True), ("first", False)]


async def test_evidence_stays_local_and_capped_errors_are_counted(fake_claude):
    @tool
    def lookup(query: str) -> str:
        """An oversized failure."""
        return "Error: confidential " + "x" * 30000

    wf = Workflow("lookup_test", AgentState, [lookup], "a@b.com", tokenise_pii=True, reveal_pii_in_answer=True)
    fake_claude([ai(tool_calls=[{"name": "lookup", "args": {"query": "private argument"}, "id": "1"}]),
                 ai("Private answer for <EMAIL_1@b.com>")])

    @traceable
    def check(run):
        assert "a@b.com" not in run.result.answer and "<EMAIL_1@b.com>" in run.result.answer
        assert run.tool_outputs[0].startswith("[Result r1") and len(run.tool_outputs[0]) < 20000
        return {"handled": run.tools[0].failed}

    client = MagicMock()
    with tracing_context(enabled=True, client=client):
        report = await evaluate(wf, check)
    client.create_run.assert_not_called()
    assert report.passed and report.usage.tool_errors == 1
    assert report.tools[0].stored_chars > 30000 and report.tools[0].text_chars < 20000
    assert wf.reveal_pii_in_answer
    for value in ["a@b.com", "Private answer", "EMAIL_1", "confidential", "private argument"]:
        assert value not in report.model_dump_json()
