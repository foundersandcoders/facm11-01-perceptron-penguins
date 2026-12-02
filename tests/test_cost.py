# Tests cost controls: what a run costs (cache tokens included), the max_cost_usd budget, the time limit and prompt caching.
import asyncio

from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from app.core.config import settings
from app.core.langgraph import Workflow
from app.schemas.graph import AgentState
from app.services import llm
from tests.conftest import FakeModel, ai


@tool
def lookup(query: str) -> str:
    """Look something up."""
    return f"found {query}"


def make_workflow(**overrides) -> Workflow:
    defaults = {"model_name": "claude-sonnet-5-5"}  # priced at $2 in / $10 out / $0.10 cache read per million tokens
    return Workflow(name="test_wf", state_schema=AgentState, tools=[lookup], prompt="Check.", **{**defaults, **overrides})


def lookup_call(n: int) -> dict:
    return {"name": "lookup", "args": {"query": str(n)}, "id": str(n)}


async def test_cost_counts_cache_reads_and_writes(fake_claude):
    cached = AIMessage(
        content="Done.",
        usage_metadata={
            "input_tokens": 1000,  # total, cached included, as langchain-anthropic reports it
            "output_tokens": 100,
            "total_tokens": 1100,
            "input_token_details": {"cache_read": 600, "cache_creation": 200},
        },
    )
    fake_claude([cached])
    result = await make_workflow().execute()

    assert result.usage.cache_read_tokens == 600 and result.usage.cache_write_tokens == 200
    # 200 uncached × $2 + 200 written × $2 × 1.25 + 600 read × $0.10 + 100 out × $10, per million
    assert result.usage.cost_usd == (200 * 2 + 200 * 2.5 + 600 * 0.10 + 100 * 10) / 1_000_000


async def test_budget_stops_the_run_after_the_call_that_crosses_it(fake_claude):
    # each fake call costs (10 × $2 + 5 × $10) / 1M = $0.00007, so the second one crosses $0.0001
    loop, _ = fake_claude([ai(tool_calls=[lookup_call(n)]) for n in range(5)] + [ai("Done.")])
    result = await make_workflow(max_cost_usd=0.0001).execute()

    assert result.status == "failed" and result.error.kind == "limit"
    assert "budget" in result.error.message
    assert loop.calls == 2  # over by one call at most, then no more
    assert result.usage.cost_usd > 0.0001


async def test_settings_budget_applies_when_the_workflow_sets_none(fake_claude, monkeypatch):
    monkeypatch.setattr(settings, "max_cost_usd", 0.0001)
    fake_claude([ai(tool_calls=[lookup_call(n)]) for n in range(5)] + [ai("Done.")])
    result = await make_workflow().execute()

    assert result.error.kind == "limit" and "budget" in result.error.message


async def test_no_budget_reports_cost_and_succeeds(fake_claude):
    fake_claude([ai(tool_calls=[lookup_call(1)]), ai("Done.")])
    result = await make_workflow().execute()

    assert result.status == "succeeded"
    assert result.usage.cost_usd == 2 * (10 * 2 + 5 * 10) / 1_000_000


class SlowModel(FakeModel):
    """A fake Claude that takes a while to answer."""

    async def ainvoke(self, messages):
        await asyncio.sleep(1)
        return await super().ainvoke(messages)


async def test_time_limit_stops_the_run(fake_claude, monkeypatch):
    from app.core.langgraph import graph

    fake_claude([])
    monkeypatch.setattr(graph, "make_model", lambda tools, model_name=None: SlowModel([ai("Done.")]))
    result = await make_workflow(timeout_seconds=0.05).execute()

    assert result.status == "failed" and result.error.kind == "limit"
    assert "time limit" in result.error.message


async def test_a_timeout_inside_the_run_is_not_the_time_limit(fake_claude):
    fake_claude([TimeoutError("socket timed out")])
    result = await make_workflow(timeout_seconds=30).execute()

    assert result.error.kind == "internal"  # only our own deadline counts as a limit


async def test_budget_on_an_unpriced_model_fails_before_calling_claude(fake_claude):
    loop, _ = fake_claude([ai("Done.")])
    result = await make_workflow(model_name="claude-unknown-1", max_cost_usd=1.0).execute()

    assert result.status == "failed" and result.error.kind == "internal"
    assert "No price" in result.error.message
    assert loop.calls == 0


async def test_unpriced_model_without_budget_has_no_cost(fake_claude):
    fake_claude([ai("Done.")])
    result = await make_workflow(model_name="claude-unknown-1").execute()

    assert result.status == "succeeded" and result.usage.cost_usd is None


async def test_trace_footer_shows_cost(fake_claude):
    fake_claude([ai("Done.")])
    result = await make_workflow().execute()

    with open(result.trace_file) as f:
        assert "$0.0001" in f.read()  # (10 × $2 + 5 × $10) / 1M = $0.00007


def request_payload(model) -> dict:
    """The request body a bound ChatAnthropic would send."""
    return model.bound._get_request_payload([("user", "hi")], **model.kwargs)


def test_make_model_turns_on_prompt_caching():
    assert request_payload(llm.make_model([lookup]))["cache_control"] == {"type": "ephemeral"}


def test_prompt_caching_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(settings, "prompt_caching", False)
    assert "cache_control" not in request_payload(llm.make_model([lookup]))
