# Tests Workflow.execute() and the runs route: typed input, the respond node, and how each failure becomes a RunResult.
import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.tools import tool
from pydantic import BaseModel, ValidationError

from app.core.langgraph import Workflow
from app.main import app
from app.schemas.graph import AgentState
from app.workflows import WORKFLOWS
from tests.conftest import ai


class Ticket(BaseModel):
    repo: str
    days: int = 7


class Verdict(BaseModel):
    broken: bool
    reason: str


@tool
def lookup(query: str) -> str:
    """Look something up."""
    return "Error: not found" if query == "missing" else f"found {query}"


def make_workflow(**overrides) -> Workflow:
    return Workflow(
        name="test_wf", state_schema=AgentState, tools=[lookup], prompt="Check the repo.", **overrides
    )


def respond_ok(**fields) -> dict:
    return {"raw": ai(), "parsed": Verdict(**fields), "parsing_error": None}


def respond_bad(error: str) -> dict:
    return {"raw": ai(), "parsed": None, "parsing_error": ValueError(error)}


async def test_untyped_workflow_returns_answer_and_no_output(fake_claude):
    fake_claude([ai("All good.")])
    result = await make_workflow().execute(prompt="Is it fine?")

    assert result.status == "succeeded"
    assert result.answer == "All good."
    assert result.output is None and result.error is None
    assert result.usage.steps == 1 and result.usage.input_tokens == 10


async def test_typed_workflow_fills_output_and_counts_respond_tokens(fake_claude):
    lookup_call = {"name": "lookup", "args": {"query": "missing"}, "id": "1"}
    loop, respond = fake_claude(
        [ai(tool_calls=[lookup_call]), ai("It is broken.")],
        [respond_ok(broken=True, reason="divide adds")],
    )
    wf = make_workflow(input_schema=Ticket, output_schema=Verdict)
    result = await wf.execute(input={"repo": "calc"})

    assert result.status == "succeeded"
    assert result.output == {"broken": True, "reason": "divide adds"}
    assert result.answer == "It is broken."  # the prose answer survives next to the output
    assert result.usage.tool_errors == 1
    assert result.usage.input_tokens == 30  # two loop calls + respond
    assert respond.calls == 1
    # respond gets one plain-text transcript: the API refuses tool blocks when no tools are defined
    assert [m.type for m in respond.seen] == ["human"]
    assert 'lookup({"query": "missing"})' in respond.seen[0].text
    assert "[tool result: lookup] Error: not found" in respond.seen[0].text
    assert '"repo": "calc"' in respond.seen[0].text  # the typed input is in there too


async def test_respond_leaves_out_the_system_prompt(fake_claude):
    loop, respond = fake_claude([ai("It is broken.")], [respond_ok(broken=True, reason="divide adds")])
    wf = make_workflow(output_schema=Verdict, system_prompt="LONG TRIAGE GUIDE")
    result = await wf.execute()

    assert result.status == "succeeded"
    assert loop.seen[0].type == "system"  # the loop still gets it on every call
    assert "LONG TRIAGE GUIDE" not in respond.seen[0].text  # respond doesn't pay for it again


def test_input_is_validated_and_appended_as_json():
    wf = make_workflow(input_schema=Ticket)
    prompt = wf.render_prompt({"repo": "calc"}, None)

    assert prompt.startswith("Check the repo.")
    assert '"repo": "calc"' in prompt and '"days": 7' in prompt
    with pytest.raises(ValidationError):
        wf.render_prompt({"days": 3}, None)  # repo missing


def test_untyped_workflow_rejects_input():
    with pytest.raises(ValueError):
        make_workflow().render_prompt({"repo": "calc"}, None)


async def test_bad_structured_output_retries_once_then_fails(fake_claude):
    _, respond = fake_claude(
        [ai("It is broken.")],
        [respond_bad("reason missing"), respond_bad("reason still missing")],
    )
    result = await make_workflow(output_schema=Verdict).execute()

    assert respond.calls == 2
    assert result.status == "failed"
    assert result.error.kind == "output" and "still missing" in result.error.message
    assert result.answer == "It is broken."  # kept for the human
    assert result.output is None
    assert "❌ failed: output" in open(result.trace_file).read()  # the trace agrees with the RunResult


async def test_retry_can_recover(fake_claude):
    fake_claude([ai("Fine.")], [respond_bad("reason missing"), respond_ok(broken=False, reason="tests pass")])
    result = await make_workflow(output_schema=Verdict).execute()

    assert result.status == "succeeded" and result.output["broken"] is False


async def test_recursion_limit_is_a_limit_failure(fake_claude):
    call = {"name": "lookup", "args": {"query": "x"}, "id": "1"}
    fake_claude([ai("Still looking.", tool_calls=[call]) for _ in range(10)])
    result = await make_workflow(recursion_limit=3).execute()

    assert result.status == "failed" and result.error.kind == "limit"
    assert result.trace_file and result.usage.steps >= 1
    assert result.answer == "Still looking."  # what Claude said before it was stopped, not the tool result
    assert result.usage.message_count > 1


async def test_max_tokens_is_a_limit_failure(fake_claude):
    fake_claude([ai("The answer is cut o", stop_reason="max_tokens")])
    result = await make_workflow().execute()

    assert result.status == "failed" and result.error.kind == "limit"
    assert result.answer == "The answer is cut o"


async def test_cut_off_answer_skips_respond(fake_claude):
    _, respond = fake_claude([ai("Half an ans", stop_reason="max_tokens")])
    result = await make_workflow(output_schema=Verdict).execute()

    assert respond.calls == 0  # no structured call on a truncated answer
    assert result.status == "failed" and result.error.kind == "limit"


async def test_api_error_is_a_model_failure(fake_claude):
    request = httpx.Request("POST", "https://api.anthropic.com")
    fake_claude([anthropic.APIConnectionError(request=request)])
    result = await make_workflow().execute()

    assert result.status == "failed" and result.error.kind == "model"


def test_route_returns_200_for_failed_runs_and_422_for_bad_input(fake_claude, monkeypatch):
    wf = make_workflow(input_schema=Ticket, output_schema=Verdict)
    monkeypatch.setitem(WORKFLOWS, "test_wf", wf)
    client = TestClient(app)

    fake_claude([ai("Broken.")], [respond_bad("x"), respond_bad("x")])
    failed = client.post("/api/v1/workflows/test_wf/runs", json={"input": {"repo": "calc"}})
    assert failed.status_code == 200 and failed.json()["status"] == "failed"

    bad = client.post("/api/v1/workflows/test_wf/runs", json={"input": {"days": "soon"}})
    assert bad.status_code == 422

    assert client.post("/api/v1/workflows/nope/runs", json={}).status_code == 404


def test_workflow_list_publishes_schemas(monkeypatch):
    monkeypatch.setitem(WORKFLOWS, "test_wf", make_workflow(input_schema=Ticket, output_schema=Verdict))
    listed = {w["name"]: w for w in TestClient(app).get("/api/v1/workflows").json()}

    assert listed["test_wf"]["input_schema"]["required"] == ["repo"]
    assert "broken" in listed["test_wf"]["output_schema"]["properties"]
    assert listed["zim_incident"]["input_schema"] is None  # untouched workflows stay prompt-only
