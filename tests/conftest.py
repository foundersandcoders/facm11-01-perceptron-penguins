# Shared test fixtures: keeps every test off real services and keys, and gives the harness a scripted fake Claude.
import os
import socket

import pytest
from langchain_core.messages import AIMessage
from langsmith import tracing_context

from app.core import config
from app.core.config import settings

settings.langsmith_tracing = False  # before app.main runs setup_langsmith(): tests never send traces, even if .env turns them on

from app.core.langgraph import graph  # noqa: E402
from tests.guard import blocked  # noqa: E402

REAL_SERVICE_MARKERS = ("live", "integration")  # tests that call real services on purpose, opt-in only
SECRET_SUFFIXES = ("_KEY", "_SECRET", "_TOKEN", "_PASSWORD")  # env vars holding credentials, whatever service they're for
SECRET_PREFIXES = ("ANTHROPIC_", "LANGSMITH_", "LANGCHAIN_", "AWS_", "STRIPE_", "OPENAI_")


@pytest.fixture(autouse=True)
def no_real_services(request, monkeypatch):
    """Before every test: no keys, no LangSmith, no network.

    A workflow's tests add their own clients in tests/<workflow>/conftest.py with an autouse fixture using
    tests.guard.blocked, so the error names the client instead of just the socket.
    """
    if any(request.node.get_closest_marker(m) for m in REAL_SERVICE_MARKERS):
        return
    clear_service_settings(monkeypatch)
    monkeypatch.setattr(socket.socket, "connect", blocked("the network (socket.connect)"))
    monkeypatch.setattr(socket, "create_connection", blocked("the network (socket.create_connection)"))


def clear_service_settings(monkeypatch, keep=()):
    """Hide service credentials even when a live evaluation needs the model key."""
    for name in list(os.environ):
        if name.startswith(SECRET_PREFIXES) or name.endswith(SECRET_SUFFIXES):
            monkeypatch.delenv(name)
    monkeypatch.setattr(config, "ENV_FILE", os.devnull)  # keys read from .env at call time (Stripe's) see nothing
    for name, field in type(settings).model_fields.items():  # settings already read .env and the environment at import
        if name not in keep:
            monkeypatch.setattr(settings, name, field.get_default(call_default_factory=True))  # defaults: keys blank
    monkeypatch.setattr(settings, "langsmith_tracing", False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")


class FakeModel:
    """Stands in for make_model(): returns the scripted replies in order, ignoring the conversation."""

    def __init__(self, replies: list):
        self.replies = list(replies)
        self.calls = 0
        self.history = []  # every conversation it was sent, in order

    @property
    def seen(self) -> list:
        """The last conversation it was sent, for assertions."""
        return self.history[-1]

    async def ainvoke(self, messages):
        self.calls += 1
        self.history.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ai(text: str = "", tool_calls: list | None = None, **metadata) -> AIMessage:
    """An AIMessage with token usage, like the real model returns."""
    return AIMessage(
        content=text,
        tool_calls=tool_calls or [],
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        response_metadata=metadata,
    )


@pytest.fixture(autouse=True)
def no_langsmith():
    """Tracing off for every test, even with LANGSMITH_TRACING exported in the shell; tests turn it on with a fake client."""
    with tracing_context(enabled=False):
        yield


@pytest.fixture(autouse=True)
def tmp_tracelogs(tmp_path, monkeypatch):
    """Write traces to a temp folder, never to the repo's tracelogs/."""
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path / "tracelogs"))


@pytest.fixture
def fake_claude(monkeypatch):
    """fake_claude(loop_replies, respond_replies) patches both models the graph builds and returns them."""

    def install(loop_replies: list, respond_replies: list | None = None):
        loop, respond = FakeModel(loop_replies), FakeModel(respond_replies or [])
        monkeypatch.setattr(graph, "make_model", lambda tools, model_name=None: loop)
        monkeypatch.setattr(graph, "make_structured_model", lambda schema, model_name=None: respond)
        return loop, respond

    return install
