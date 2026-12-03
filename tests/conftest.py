# Keeps every test off real services and keys, so a forgotten fake fails loudly instead of calling Claude, LangSmith or prod.
import os
import socket

import pytest

from app.core.config import settings
from tests.guard import blocked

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
    for name in list(os.environ):
        if name.startswith(SECRET_PREFIXES) or name.endswith(SECRET_SUFFIXES):
            monkeypatch.delenv(name)
    for field in type(settings).model_fields:  # settings already read .env at import
        if field.endswith(("_key", "_secret", "_token", "_password")):
            monkeypatch.setattr(settings, field, "")
    monkeypatch.setattr(settings, "langsmith_tracing", False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    monkeypatch.setattr(socket.socket, "connect", blocked("the network (socket.connect)"))
    monkeypatch.setattr(socket, "create_connection", blocked("the network (socket.create_connection)"))
