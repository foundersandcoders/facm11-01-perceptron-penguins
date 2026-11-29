# Tests _charge: payment fields and failure codes, refunds/disputes fetched only when flagged, and no card or billing details.
import json

import stripe

from .conftest import CHARGE, DISPUTE, PII, REFUND, FakeClient


def test_failed_charge_fields_and_link(mod):
    client = FakeClient("rk_test", {})
    out = mod._charge(client, "acct_Z", [], dict(CHARGE))
    assert out == {
        "id": "ch_1",
        "payment_intent": "pi_1",
        "amount": 1299,
        "currency": "gbp",
        "status": "failed",
        "failure_code": "card_declined",
        "failure_message": "Your card was declined.",
        "refunded": False,
        "amount_refunded": 0,
        "disputed": False,
        "created": "2023-11-14T22:13:20+00:00",
        "link": "https://dashboard.stripe.com/acct_Z/payments/pi_1",
    }
    assert client.calls == []  # no refunds or disputes looked up when there are none


def test_no_payment_intent_links_to_charge(mod):
    out = mod._charge(FakeClient("rk_test", {}), "acct_Z", [], {**CHARGE, "payment_intent": None})
    assert out["link"].endswith("/payments/ch_1")


def test_refunded_charge_lists_refunds(mod):
    client = FakeClient("rk_test", {"refunds": [REFUND]})
    out = mod._charge(client, "acct_Z", [], {**CHARGE, "status": "succeeded", "refunded": True, "amount_refunded": 500})
    assert out["refunds"] == [{"id": "re_1", "amount": 500, "status": "succeeded", "reason": "requested_by_customer",
                               "created": "2023-11-14T22:15:00+00:00"}]
    assert client.calls == [("refunds", {"charge": "ch_1", "limit": 5})]


def test_disputed_charge_lists_disputes_with_link(mod):
    client = FakeClient("rk_test", {"disputes": [DISPUTE]})
    out = mod._charge(client, "acct_Z", [], {**CHARGE, "disputed": True})
    assert out["disputes"][0]["id"] == "dp_1"
    assert out["disputes"][0]["reason"] == "fraudulent"
    assert out["disputes"][0]["link"] == "https://dashboard.stripe.com/acct_Z/disputes/dp_1"
    assert client.calls == [("disputes", {"charge": "ch_1", "limit": 5})]


def test_dispute_permission_missing_becomes_warning(mod):
    warnings: list[str] = []
    client = FakeClient("rk_test", {"disputes": stripe.PermissionError("no")})
    out = mod._charge(client, "acct_Z", warnings, {**CHARGE, "disputed": True})
    assert out["disputes"] == []
    assert warnings == ["missing Stripe permission for disputes"]


def test_no_card_or_billing_details(mod):
    client = FakeClient("rk_test", {"disputes": [DISPUTE], "refunds": [REFUND]})
    out = json.dumps(mod._charge(client, "acct_Z", [], {**CHARGE, "disputed": True, "amount_refunded": 500}))
    for secret in PII:
        assert secret not in out


def test_refund_permission_missing_becomes_warning(mod):
    warnings = []
    out = mod._charge(FakeClient("rk_test", {"refunds": stripe.PermissionError("no")}), "acct_Z", warnings,
                      {**CHARGE, "amount_refunded": 500, "refunded": True})
    assert out["refunds"] == [] and warnings == ["missing Stripe permission for refunds"]


def test_expanded_payment_intent_gives_id(mod):
    out = mod._charge(FakeClient("rk_test", {}), "acct_Z", [], {**CHARGE, "payment_intent": {"id": "pi_9"}})
    assert out["payment_intent"] == "pi_9" and out["link"].endswith("/payments/pi_9")
