# Always-on guard for every test: no real keys, no AWS profile, no LangSmith tracing, and no network; a forgotten fake fails loudly.
import os
import socket

import boto3
import pytest
import stripe

from app.services import kibana_apm, mixpanel

SECRET_PREFIXES = ("AWS_", "STRIPE_", "ANTHROPIC_", "LANGSMITH_", "LANGCHAIN_", "COGNITO_", "OPENAI_", "KIBANA_", "MIXPANEL_")


class RealServiceBlocked(RuntimeError):
    """A test tried to reach a real service. Use the suite's fake (stripe_setup, cognito_setup, kibana_setup, mixpanel_setup) instead."""


def _blocked(what: str):
    def fail(*args, **kwargs):
        raise RealServiceBlocked(f"tests must not reach {what}; use the suite's fake fixture")
    return fail


@pytest.fixture(autouse=True)
def no_real_services(request, monkeypatch):
    """Runs before every test (autouse, so before each suite's own fakes, which then replace these blocks).
    Tests marked `integration` (tests/zim/integration/, only run by ./integration_test.sh) skip it: they make real read-only
    calls to Cognito, Stripe and Kibana."""
    if request.node.get_closest_marker("integration"):
        return
    for name in list(os.environ):
        if name.startswith(SECRET_PREFIXES):
            monkeypatch.delenv(name)
    # boto3/aws can't find ~/.aws profiles, SSO tokens or instance credentials
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    # nothing a test does is traced to LangSmith
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    # real clients fail unless a suite's fake replaces them
    monkeypatch.setattr(kibana_apm, "_http_get", _blocked("Kibana (kibana_apm._http_get)"))
    monkeypatch.setattr(mixpanel, "_http", _blocked("Mixpanel (mixpanel._http)"))
    mixpanel._cache.clear()  # module-level cache and budget: start every test empty
    mixpanel._sent.clear()
    monkeypatch.setattr(boto3, "Session", _blocked("AWS (boto3.Session)"))
    monkeypatch.setattr(boto3, "client", _blocked("AWS (boto3.client)"))
    monkeypatch.setattr(stripe, "StripeClient", _blocked("Stripe (StripeClient)"))
    # and no network at all, as a last line of defence
    monkeypatch.setattr(socket.socket, "connect", _blocked("the network (socket.connect)"))
    monkeypatch.setattr(socket, "create_connection", _blocked("the network (socket.create_connection)"))
