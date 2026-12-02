# Tests that the LangSmith run agrees with RunResult: failed runs are marked failed and tagged with their kind.
from unittest.mock import MagicMock

from langsmith import tracing_context

from tests.conftest import ai
from tests.test_run_result import Verdict, make_workflow, respond_bad, respond_ok


async def traced_run(workflow) -> tuple:
    """Run with LangSmith on but a fake client, and return the result plus what the client would have sent."""
    client = MagicMock()
    with tracing_context(enabled=True, client=client):
        result = await workflow.execute()
    sent = {}  # what was sent for the workflow's own run, not its child spans
    for call in client.create_run.call_args_list + client.update_run.call_args_list:
        run_id = call.kwargs.get("id") or call.kwargs.get("run_id")  # create_run says id, update_run run_id
        if str(run_id) == result.run_id:
            sent.update({k: v for k, v in call.kwargs.items() if v is not None})
    assert sent, "nothing was sent for the workflow's run"
    return result, sent


async def test_output_failure_is_red_and_tagged(fake_claude):
    fake_claude([ai("Broken.")], [respond_bad("x"), respond_bad("x")])
    result, sent = await traced_run(make_workflow(output_schema=Verdict))

    assert result.status == "failed"
    assert sent["error"].startswith("output:")  # without this LangSmith shows a success
    assert {"failed", "failed:output"} <= set(sent["tags"])


async def test_success_has_output_and_no_error(fake_claude):
    fake_claude([ai("Fine.")], [respond_ok(broken=False, reason="tests pass")])
    result, sent = await traced_run(make_workflow(output_schema=Verdict))

    assert result.status == "succeeded"
    assert "error" not in sent
    assert "succeeded" in sent["tags"]
    assert sent["outputs"]["output"] == {"broken": False, "reason": "tests pass"}


async def test_limit_failure_is_tagged(fake_claude):
    call = {"name": "lookup", "args": {"query": "x"}, "id": "1"}
    fake_claude([ai(tool_calls=[call]) for _ in range(10)])
    result, sent = await traced_run(make_workflow(recursion_limit=3))

    assert result.error.kind == "limit"
    assert "failed:limit" in sent["tags"] and sent["error"]
