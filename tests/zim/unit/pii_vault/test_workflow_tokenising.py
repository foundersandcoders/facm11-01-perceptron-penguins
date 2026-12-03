# Tests the tokenising loop end to end with a fake Claude and a made-up new tool: the tool gets real values, while Claude,
# the trace file and the answer only see tokens; LangSmith's parent run gets the real prompt, answer and token map.
import asyncio
import json
from unittest.mock import MagicMock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langsmith import tracing_context

from app.core.config import settings
from app.core.langgraph import Workflow, graph
from app.schemas.graph import AgentState
from tests.pii import EMAIL, EMAIL_DOMAIN, NAME, PHONE

REAL = (EMAIL, NAME, PHONE)
EMAIL_TOKEN = f"<EMAIL_1@{EMAIL_DOMAIN.lower()}>"
received: list[dict] = []  # what the tool was called with


@tool
def lookup_person(email: str) -> str:
    """Made-up future tool: it has no tokenising code of its own."""
    received.append({"email": email})
    return json.dumps({"email": email, "name": NAME, "phone_number": PHONE, "status": "CONFIRMED"})


class FakeClaude(FakeMessagesListChatModel):
    """Replays fixed replies and records every message list it was sent."""

    seen: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        FakeClaude.seen.append([m.text for m in messages])
        return super()._generate(messages, *args, **kwargs)


@pytest.fixture
def workflow(monkeypatch, tmp_path):
    received.clear()
    FakeClaude.seen = []
    replies = [
        AIMessage(content="", tool_calls=[{"name": "lookup_person", "args": {"email": EMAIL_TOKEN}, "id": "c1"}]),
        AIMessage(content=f"{EMAIL_TOKEN} is <NAME_1>, phone <PHONE_1>; status CONFIRMED."),
    ]
    monkeypatch.setattr(graph, "make_model", lambda tools, name=None: FakeClaude(responses=replies))
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path))
    return Workflow(name="pii_test", state_schema=AgentState, tools=[lookup_person], prompt="", tokenise_pii=True)  # opt-in since PR #6


def _run(workflow):
    return asyncio.run(workflow.run(f"{EMAIL} can't log in"))


def test_tool_gets_real_values(workflow):
    _run(workflow)
    assert received == [{"email": EMAIL}]


def test_claude_trace_file_and_answer_only_see_tokens(workflow):
    state, trace = _run(workflow)
    seen = json.dumps(FakeClaude.seen)
    answer = state["messages"][-1].text
    trace_text = trace.path.read_text()
    for text in (seen, answer, trace_text):
        for value in REAL:
            assert value.lower() not in text.lower()
    assert EMAIL_TOKEN in seen and "<NAME_1>" in seen  # Claude saw the tool result, tokenised
    assert answer.startswith(EMAIL_TOKEN)


def test_langsmith_parent_run_has_real_values(workflow):
    client = MagicMock()  # stands in for LangSmith: records what would be sent, sends nothing
    with tracing_context(enabled=True, client=client):
        _run(workflow)
    sent = json.dumps([c.kwargs for c in client.method_calls], default=str)
    assert EMAIL in sent and NAME in sent  # real prompt, answer, token map and the real tool step


def test_opt_out_passes_real_values(workflow):
    workflow.tokenise_pii = False
    state, _ = _run(workflow)
    assert EMAIL.lower() in json.dumps(FakeClaude.seen).lower()


def test_reveal_gives_the_api_answer_real_values_but_not_claude_or_the_trace(workflow):
    workflow.reveal_pii_in_answer = True
    state, trace = _run(workflow)
    assert state["answer"] == f"{EMAIL} is {NAME}, phone {PHONE}; status CONFIRMED."
    assert state["messages"][-1].text.startswith(EMAIL_TOKEN)  # the conversation itself stays tokenised
    for text in (json.dumps(FakeClaude.seen), trace.path.read_text()):
        for value in REAL:
            assert value.lower() not in text.lower()


def test_no_reveal_no_answer_key(workflow):
    state, _ = _run(workflow)
    assert "answer" not in state
