# Tests _list and _safe_list: list calls return plain dicts, and a missing permission is noted instead of failing.
import pytest
import stripe

from .conftest import FakeClient


def test_list_returns_plain_dicts_and_passes_params(mod):
    client = FakeClient("rk_test", {"customers": [{"id": "cus_1", "email": "a@b.com"}]})
    result = mod._list(client.v1.customers, email="a@b.com", limit=5)
    assert result == [{"id": "cus_1", "email": "a@b.com"}]
    assert type(result[0]) is dict  # StripeObject has no .get, so helpers need real dicts
    assert client.calls == [("customers", {"email": "a@b.com", "limit": 5})]


def test_list_raises_stripe_errors(mod):
    client = FakeClient("rk_test", {"charges": stripe.AuthenticationError("bad key")})
    with pytest.raises(stripe.AuthenticationError):
        mod._list(client.v1.charges, customer="cus_1")


def test_safe_list_turns_403_into_a_warning(mod):
    client = FakeClient("rk_test", {"disputes": stripe.PermissionError("no access")})
    warnings: list[str] = []
    assert mod._safe_list(warnings, "disputes", client.v1.disputes, charge="ch_1") == []
    assert warnings == ["missing Stripe permission for disputes"]


def test_safe_list_passes_data_through(mod):
    client = FakeClient("rk_test", {"invoices": [{"id": "in_1"}]})
    warnings: list[str] = []
    assert mod._safe_list(warnings, "invoices", client.v1.invoices) == [{"id": "in_1"}]
    assert warnings == []


def test_safe_list_does_not_hide_other_errors(mod):
    client = FakeClient("rk_test", {"invoices": stripe.RateLimitError("slow down")})
    with pytest.raises(stripe.RateLimitError):
        mod._safe_list([], "invoices", client.v1.invoices)
