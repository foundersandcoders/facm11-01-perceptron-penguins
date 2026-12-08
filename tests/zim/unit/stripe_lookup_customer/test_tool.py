# Tests the @tool stripe_lookup_customer: what Claude actually receives (JSON, "No Stripe customer" or "Error: ..."), never a raise.
import json

import stripe

from .conftest import ADDRESS, CARD_LAST4, EMAIL, URL_TOKEN, full_account


def test_returns_json_per_account(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", full_account())})
    out = json.loads(mod.stripe_lookup_customer.invoke({"email": EMAIL}))
    assert out[0]["account"] == "zim" and out[0]["customers"][0]["customer"]["id"] == "cus_1"


def test_no_customer_anywhere_is_plain_text(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": []}), "app-two": ("acct_A", "rk_test_a", {"customers": []})})
    out = mod.stripe_lookup_customer.invoke({"email": EMAIL})
    assert out == f"No Stripe customer for {EMAIL} in account(s): zim, app-two"


def test_errors_are_shown_as_json_not_hidden_as_not_found(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": []}), "app-two": ("acct_A", None, {})})
    out = json.loads(mod.stripe_lookup_customer.invoke({"email": "a@b.com"}))
    assert out[1]["error"].startswith("not configured")


def test_account_argument(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", full_account()), "app-two": ("acct_A", "rk_test_a", {"customers": []})})
    out = mod.stripe_lookup_customer.invoke({"email": "a@b.com", "account": "app-two"})
    assert out == "No Stripe customer for a@b.com in account(s): app-two"


def test_not_configured_is_an_error_string(mod, stripe_setup):
    stripe_setup({})
    assert mod.stripe_lookup_customer.invoke({"email": "a@b.com"}).startswith("Error: Stripe not configured")


def test_unknown_account_is_an_error_string(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    assert mod.stripe_lookup_customer.invoke({"email": "a@b.com", "account": "nope"}) == \
        "Error: unknown Stripe account 'nope'. Configured: zim"


def test_unexpected_exception_never_raises(mod, stripe_setup, monkeypatch):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    monkeypatch.setattr(mod, "_account_evidence", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert mod.stripe_lookup_customer.invoke({"email": "a@b.com"}) == "Error: RuntimeError: boom"


def test_api_connection_error_is_reported(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.APIConnectionError("network down")})})
    [r] = json.loads(mod.stripe_lookup_customer.invoke({"email": "a@b.com"}))
    assert r["error"].startswith("APIConnectionError") and r["account"] == "zim"


def test_empty_account_searches_all(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": []}), "app-two": ("acct_A", "rk_test_a", {"customers": []})})
    assert mod.stripe_lookup_customer.invoke({"email": "a@b.com", "account": ""}) == \
        "No Stripe customer for a@b.com in account(s): zim, app-two"


def test_blank_email_is_an_error_without_calling_stripe(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    assert mod.stripe_lookup_customer.invoke({"email": "   "}) == "Error: email or stripe_id is required"
    assert clients == {}


def test_output_has_no_card_address_or_public_link(mod, stripe_setup):
    data = full_account()
    data["charges"] = [{**data["charges"][0], "disputed": True, "amount_refunded": 500}]
    stripe_setup({"zim": ("acct_Z", "rk_test_z", data)})
    out = mod.stripe_lookup_customer.invoke({"email": EMAIL})
    for secret in (ADDRESS, CARD_LAST4, URL_TOKEN, "exp_year"):
        assert secret not in out


def test_tool_schema_for_claude(mod):
    args = mod.stripe_lookup_customer.args
    assert set(args) == {"email", "account", "stripe_id"}
    assert "read-only" in mod.stripe_lookup_customer.description
