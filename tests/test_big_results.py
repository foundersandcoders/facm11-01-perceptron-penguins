# Tests the context cap: a tool result over the limit is stored and Claude gets a receipt, then finds what it needs with
# search_result / read_result; the full text never reaches Claude, respond or the trace file.
from pathlib import Path
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from pydantic import BaseModel

from app.core.config import settings
from app.core.langgraph import Workflow
from app.core.langgraph import graph
from app.schemas.graph import AgentState
from app.services.result_store import ResultStore
from tests.conftest import ai

LIMIT = 20_000
NEEDLE = "FATAL disk full on node-7 (needle-4242)"
DECOY = "decoy-9931: must never reach Claude"


def big_log(lines: int = 5_000) -> str:
    """About 300,000 characters: the decoy at line 1,000, the needle at line 2,500, neither in the first or last lines."""
    rows = [f"2026-12-08 09:{n // 60 % 60:02d}:{n % 60:02d} INFO worker heartbeat ok seq={n}" for n in range(1, lines + 1)]
    rows[999] = f"2026-12-08 09:16:40 WARN {DECOY}"
    rows[2499] = f"2026-12-08 09:41:40 {NEEDLE}"
    return "\n".join(rows)


@tool
def dump_log() -> str:
    """Return the whole log."""
    return big_log()


@tool
def short_answer() -> str:
    """Return a small result."""
    return "small result\n  with two lines"


@tool
def one_giant_line() -> str:
    """Return one line with no newlines in it."""
    return "x" * 100_000 + NEEDLE + "y" * 100_000


@tool
def record(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Return a Command, like rakesh_doc_intel's record_document."""
    return Command(update={"messages": [ToolMessage("recorded " + "z" * 50_000, tool_call_id=tool_call_id)]})


class Found(BaseModel):
    line: int | None


def make_workflow(tools: list, **overrides) -> Workflow:
    overrides.setdefault("max_tool_result_chars", LIMIT)
    return Workflow(name="test_wf", state_schema=AgentState, tools=tools, prompt="Find the failure.", **overrides)


def call(name: str, n: int, **args) -> dict:
    return {"name": name, "args": args, "id": f"c{n}"}


def tool_results(messages: list) -> list[str]:
    return [m.content for m in messages if isinstance(m, ToolMessage)]


def everything_sent(*models) -> str:
    return "\n".join(str(m.content) for model in models for conversation in model.history for m in conversation)


async def test_a_big_result_is_stored_and_claude_finds_the_line_by_searching(fake_claude):
    loop, respond = fake_claude(
        [ai(tool_calls=[call("dump_log", 1)]),
         ai(tool_calls=[call("search_result", 2, result_id="r1", text="needle-4242")]),
         ai("The disk filled up on node-7, line 2,500.")],
        [{"raw": ai(), "parsed": Found(line=2500), "parsing_error": None}],
    )
    result = await make_workflow([dump_log], output_schema=Found).execute()

    assert result.status == "succeeded" and result.output == {"line": 2500}
    receipt = tool_results(loop.history[1])[-1]  # what Claude saw instead of ~300,000 characters
    assert receipt.startswith("[Result r1 from dump_log is too big") and len(receipt) < LIMIT
    assert NEEDLE not in receipt
    found = tool_results(loop.history[2])[-1]
    assert "line 2,500 (chunk" in found and NEEDLE in found  # the needle arrives only through search_result

    assert DECOY not in everything_sent(loop, respond)  # never in any loop call, nor in respond's transcript
    assert DECOY not in Path(result.trace_file).read_text()
    assert "stored as r1" in Path(result.trace_file).read_text()  # the trace says what the harness did


async def test_read_result_returns_one_chunk_under_the_limit(fake_claude):
    loop, _ = fake_claude([
        ai(tool_calls=[call("dump_log", 1)]),
        ai(tool_calls=[call("read_result", 2, result_id="r1", chunk=1)]),
        ai("Read it."),
    ])
    await make_workflow([dump_log]).execute()

    chunk = tool_results(loop.history[2])[-1]
    assert chunk.startswith("[r1 chunk 1 of ") and len(chunk) <= LIMIT
    assert "      1  2026-12-08" in chunk  # with line numbers


async def test_a_small_result_is_unchanged(fake_claude):
    loop, _ = fake_claude([ai(tool_calls=[call("short_answer", 1)]), ai("Done.")])
    await make_workflow([short_answer]).execute()

    assert tool_results(loop.history[1]) == ["small result\n  with two lines"]


async def test_a_single_giant_line_is_split_and_still_searchable(fake_claude):
    loop, _ = fake_claude([
        ai(tool_calls=[call("one_giant_line", 1)]),
        ai(tool_calls=[call("search_result", 2, result_id="r1", text="needle-4242"),
                       call("read_result", 3, result_id="r1", chunk=2)]),
        ai("Found."),
    ])
    await make_workflow([one_giant_line]).execute()

    receipt = tool_results(loop.history[1])[-1]
    found, chunk = tool_results(loop.history[2])[-2:]
    assert len(receipt) < LIMIT and "1 lines" in receipt
    assert "line 1 (chunk" in found and "needle-4242" in found
    assert chunk.startswith("[r1 chunk 2 of ") and len(chunk) <= LIMIT


async def test_search_and_read_stay_under_a_small_limit(fake_claude):
    loop, _ = fake_claude([
        ai(tool_calls=[call("dump_log", 1)]),
        ai(tool_calls=[call("search_result", 2, result_id="r1", text="INFO"),  # ~5,000 matching lines
                       call("read_result", 3, result_id="r1", chunk=1)]),
        ai("Done."),
    ])
    await make_workflow([dump_log], max_tool_result_chars=1_000).execute()

    receipt = tool_results(loop.history[1])[-1]
    found, chunk = tool_results(loop.history[2])[-2:]
    assert receipt.startswith("[Result r1") and len(receipt) <= 1_000
    assert found.startswith("[4,998 lines in r1 contain 'INFO', first ") and len(found) <= 1_000  # not stored as r2
    assert chunk.startswith("[r1 chunk 1 of ") and len(chunk) <= 1_000


async def test_a_command_result_passes_through(fake_claude):
    loop, _ = fake_claude([ai(tool_calls=[call("record", 1)]), ai("Done.")])
    await make_workflow([record]).execute()

    assert tool_results(loop.history[1])[-1] == "recorded " + "z" * 50_000


async def test_with_pii_tokenising_the_store_holds_tokens_and_a_token_search_matches(fake_claude):
    @tool
    def customer_log() -> str:
        """Return a log that mentions a customer."""
        lines = big_log().splitlines()
        lines[2999] = "2026-12-08 09:50:00 ERROR payment failed for a@b.com"
        return "\n".join(lines)

    loop, _ = fake_claude([
        ai(tool_calls=[call("customer_log", 1)]),
        ai(tool_calls=[call("search_result", 2, result_id="r1", text="<EMAIL_1@b.com>")]),
        ai("Done."),
    ])
    await make_workflow([customer_log], tokenise_pii=True).execute()

    found = tool_results(loop.history[2])[-1]
    assert "line 3,000" in found and "<EMAIL_1@b.com>" in found
    assert "a@b.com" not in everything_sent(loop)


async def test_limit_zero_turns_it_off(fake_claude, monkeypatch):
    loop, _ = fake_claude([ai(tool_calls=[call("dump_log", 1)]), ai("Done.")])
    bound = []

    def make_model(tools, model_name=None):
        bound.extend(t.name for t in tools)
        return loop

    monkeypatch.setattr(graph, "make_model", make_model)
    await make_workflow([dump_log], max_tool_result_chars=0).execute()

    assert bound == ["dump_log"]  # no search_result / read_result
    assert tool_results(loop.history[1])[-1] == big_log()


def test_the_default_limit_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "max_tool_result_chars", 1234)
    assert Workflow(name="w", state_schema=AgentState, tools=[], prompt="p").result_limit == 1234


def test_search_finds_text_that_crosses_a_chunk_boundary():
    store = ResultStore(LIMIT)
    result_id = store.add("t", "x" * 9_989 + "FATAL" + "x" * 11_000)  # FATAL straddles the first split

    assert store.search(result_id, "FATAL").startswith("[1 line in r1 contains 'FATAL']")
