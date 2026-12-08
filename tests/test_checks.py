# Tests answer checks: a failed check goes back to Claude once, a second failure fails the run (error.kind "check"),
# and the numbers_from_tools check itself (from Tino's report_checks).
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.core.langgraph import Workflow
from app.schemas.graph import AgentState
from app.services.checks import numbers_from_tools
from tests.conftest import ai


@tool
def count_tests() -> str:
    """Count the tests."""
    return "collected 1,040 tests; 923 passed"


class Report(BaseModel):
    passed: int | None


def make_workflow(**overrides) -> Workflow:
    overrides.setdefault("checks", [numbers_from_tools])
    return Workflow(name="test_wf", state_schema=AgentState, tools=[count_tests], prompt="How many passed?", **overrides)


def counted() -> list:
    return [ai(tool_calls=[{"name": "count_tests", "args": {}, "id": "c1"}])]


def feedback(messages: list) -> list[str]:
    return [m.text for m in messages if isinstance(m, HumanMessage) and m.name == "check"]


async def test_a_grounded_answer_passes_without_an_extra_call(fake_claude):
    loop, _ = fake_claude([*counted(), ai("923 of 1,040 passed.")])
    result = await make_workflow().execute()

    assert result.status == "succeeded"
    assert loop.calls == 2


async def test_an_invented_number_goes_back_to_claude_and_the_fixed_answer_passes(fake_claude):
    loop, _ = fake_claude([*counted(), ai("925 of 1,040 passed."), ai("923 of 1,040 passed.")])
    result = await make_workflow().execute()

    assert result.status == "succeeded" and result.answer == "923 of 1,040 passed."
    sent = feedback(loop.history[2])
    assert loop.history[2][-1].text == sent[0]  # the feedback is the last thing Claude sees
    assert "[925]" in sent[0] and "complete answer again" in sent[0]


async def test_typed_output_reads_only_the_fixed_answer(fake_claude):
    _, respond = fake_claude([*counted(), ai("925 of 1,040 passed."), ai("923 of 1,040 passed.")],
                             [{"raw": ai(), "parsed": Report(passed=923), "parsing_error": None}])
    result = await make_workflow(output_schema=Report).execute()

    assert result.status == "succeeded" and result.output == {"passed": 923}
    sent = respond.history[0][0].text
    assert "923 of 1,040 passed." in sent and "925" not in sent  # neither the rejected answer nor the feedback


async def test_a_second_failure_fails_the_run_and_keeps_the_answer(fake_claude):
    loop, respond = fake_claude([*counted(), ai("925 of 1,040 passed."), ai("Still 925 of 1,040.")])
    result = await make_workflow(output_schema=Report).execute()

    assert result.status == "failed" and result.error.kind == "check"
    assert "[925]" in result.error.message  # the feedback message, which names 925, doesn't count as evidence
    assert result.answer == "Still 925 of 1,040."
    assert respond.calls == 0  # a failed answer isn't turned into output
    assert loop.calls == 3  # one retry, no more


async def test_numbers_from_the_prompt_count_as_evidence(fake_claude):
    fake_claude([ai("Ticket 4821: nothing to count.")])
    result = await make_workflow().execute(prompt="Look at ticket 4821.")

    assert result.status == "succeeded"


async def test_a_workflow_without_checks_has_no_check_step(fake_claude):
    fake_claude([*counted(), ai("925 passed.")])
    result = await make_workflow(checks=[]).execute()

    assert result.status == "succeeded"
    assert result.usage.steps == 3  # call_model, run_tools, call_model


def test_numbers_from_tools():
    evidence = ['{"record_count": 1040, "line_number": 923, "first_seen": "2015-10-18 18:06:01,000"}']
    assert numbers_from_tools("1,040 records; the error at line 923 on 2015-10-18.", evidence) == []
    assert numbers_from_tools("152 errors, 7.3% of lines, cost $0.078.", evidence) == [
        "Numbers that appear in no tool result: [152]"]  # 3 and 078 are a decimal's digits, not numbers


def test_seconds_from_a_timestamp_with_milliseconds_are_not_invented():
    assert numbers_from_tools("last seen at 18:09:50", ["last_seen 2015-10-18 18:09:50,723"]) == []
