# Fakes for stripe_active_subscriptions: reuses stripe_lookup_customer's fake StripeClient (stripe_setup) and records the
# confidence log line.
import pytest

from app.services import confidence
from tests.zim.unit.stripe_lookup_customer.conftest import stripe_setup  # noqa: F401  (registers the fixture)


@pytest.fixture
def logged(monkeypatch):
    lines: list[tuple[str, str]] = []
    monkeypatch.setattr(confidence, "log", lambda message, level="info": lines.append((message, level)))
    return lines
