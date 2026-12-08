# Shared fakes for the stripe_lookup_customer tests: a fake StripeClient so no test ever reaches Stripe or needs a real key.
import os
import sys

import pytest
import stripe
from stripe import StripeObject

import app.core.langgraph.tools  # noqa: F401  (loads the tool module)

# The package re-exports the @tool under the module's own name, so fetch the module itself.
MODULE = sys.modules["app.core.langgraph.tools.stripe_lookup_customer"]


def obj(data: dict) -> StripeObject:
    """A real StripeObject, like the SDK returns (no .get; the tool must call .to_dict())."""
    return StripeObject.construct_from(data, "rk_test_fake")


class FakeResource:
    """Stands in for client.v1.<resource>. Only has list(), retrieve() and search(), so any write call fails the test with AttributeError."""

    def __init__(self, client: "FakeClient", name: str):
        self.client, self.name = client, name

    def list(self, params=None):
        self.client.calls.append((self.name, params or {}))
        result = self.client.responses.get(self.name, [])
        if isinstance(result, Exception):
            raise result
        if callable(result):  # per-call answer, e.g. refunds for one charge
            result = result(params or {})
        return type("Page", (), {"data": [obj(d) for d in result]})()

    def retrieve(self, obj_id, params=None):
        """Answers from responses["<resource>.retrieve"]: {id: dict}; a missing id raises resource_missing like Stripe."""
        self.client.calls.append((f"{self.name}.retrieve", {"id": obj_id}))
        found = self.client.responses.get(f"{self.name}.retrieve", {})
        if isinstance(found, Exception):
            raise found
        if obj_id not in found:
            raise stripe.InvalidRequestError(f"No such object: '{obj_id}'", "id", code="resource_missing")
        return obj(found[obj_id])

    def search(self, params=None):
        """Answers from responses["<resource>.search"] (default: no hits)."""
        self.client.calls.append((f"{self.name}.search", params or {}))
        result = self.client.responses.get(f"{self.name}.search", [])
        if isinstance(result, Exception):
            raise result
        return type("Page", (), {"data": [obj(d) for d in result]})()


class FakeV1:
    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        return FakeResource(self._client, name)


class FakeClient:
    """Records every call; answers come from `responses` (resource name -> list of dicts, an Exception, or a function)."""

    def __init__(self, key: str, responses: dict, max_network_retries: int = 0):
        self.key, self.responses, self.max_network_retries = key, responses, max_network_retries
        self.calls: list[tuple[str, dict]] = []
        self.v1 = FakeV1(self)


@pytest.fixture
def mod():
    """The stripe_lookup_customer module (helpers + tool)."""
    return MODULE


@pytest.fixture
def stripe_setup(monkeypatch):
    """Configure fake accounts and keys, and make StripeClient return FakeClients.

    Usage: clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {...responses...}), ...})
    Pass None as the key to leave that account without one. Returns {key: FakeClient} after each client is built.
    """
    for name in list(os.environ):
        if name.startswith("STRIPE_API_KEY_"):
            monkeypatch.delenv(name)  # never let a real key from the shell leak into a test

    def configure(accounts: dict):
        responses_by_key, built = {}, {}
        monkeypatch.setattr(MODULE.settings, "stripe_accounts", {n: a[0] for n, a in accounts.items()})
        for name, (_acct, key, responses) in accounts.items():
            if key:
                monkeypatch.setenv(MODULE.stripe_key_name(name), key)
                responses_by_key[key] = responses

        def make_client(key, max_network_retries=0):
            client = FakeClient(key, responses_by_key[key], max_network_retries)
            built[key] = client
            return client

        monkeypatch.setattr(MODULE.stripe, "StripeClient", make_client)
        return built

    return configure


# Personal test data comes from tests/pii.py: made-up defaults, or your own TEST_PII_* (./test.sh loads them from 1Password).
from tests.pii import ADDRESS, CARD_LAST4, EMAIL, EMAIL_LOCAL, MASKED_EMAIL, NAME, PHONE, URL_TOKEN  # noqa: E402,F401

# Realistic objects, including PII the tool must NOT pass on.
CUSTOMER = {"id": "cus_1", "email": EMAIL, "name": NAME, "phone": PHONE,
            "address": {"line1": ADDRESS}, "created": 1700000000, "delinquent": False, "currency": "gbp",
            "livemode": True}
SUBSCRIPTION = {"id": "sub_1", "status": "past_due", "livemode": True, "cancel_at_period_end": False, "canceled_at": None,
                "latest_invoice": "in_1",
                "items": {"data": [{"current_period_start": 1700000000, "current_period_end": 1702592000,
                                    "price": {"unit_amount": 1299, "currency": "gbp", "recurring": {"interval": "month"},
                                              "product": "prod_1"}}]}}  # Stripe returns the id; names come from products.list
PRODUCT = {"id": "prod_1", "name": "Global 10GB", "active": True}
CHARGE = {"id": "ch_1", "payment_intent": "pi_1", "amount": 1299, "currency": "gbp", "status": "failed",
          "failure_code": "card_declined", "failure_message": "Your card was declined.", "refunded": False,
          "amount_refunded": 0, "disputed": False, "created": 1700000000, "livemode": True,
          "billing_details": {"name": NAME, "email": EMAIL},
          "payment_method_details": {"card": {"brand": "visa", "last4": CARD_LAST4, "exp_month": 1, "exp_year": 2030}}}
INVOICE = {"id": "in_1", "number": "INV-0001", "status": "open", "amount_due": 1299, "amount_paid": 0, "currency": "gbp",
           "attempt_count": 2, "created": 1700000000, "livemode": True, "customer_email": EMAIL,
           "hosted_invoice_url": f"https://invoice.stripe.com/i/{URL_TOKEN}",
           "invoice_pdf": f"https://pay.stripe.com/{URL_TOKEN}.pdf"}
REFUND = {"id": "re_1", "amount": 500, "status": "succeeded", "reason": "requested_by_customer", "created": 1700000100}
DISPUTE = {"id": "dp_1", "amount": 1299, "status": "needs_response", "reason": "fraudulent", "created": 1700000200,
           "livemode": True, "evidence": {"customer_email_address": EMAIL}}

# Strings that must never appear in anything the tool returns.
PII = [f"{EMAIL_LOCAL}@", NAME, PHONE, ADDRESS, CARD_LAST4, URL_TOKEN, "exp_year"]


def full_account() -> dict:
    """Responses for an account where the customer has one of everything."""
    return {"customers": [CUSTOMER], "subscriptions": [SUBSCRIPTION], "products": [PRODUCT], "charges": [CHARGE], "invoices": [INVOICE],
            "refunds": [REFUND], "disputes": [DISPUTE]}
