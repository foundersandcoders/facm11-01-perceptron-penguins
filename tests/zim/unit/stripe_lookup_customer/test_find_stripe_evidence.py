# Tests find_stripe_evidence: searches every configured account (or one), each with its own key, and raises on bad config.
import pytest
import stripe

from .conftest import full_account


def test_no_accounts_configured_raises(mod, stripe_setup):
    stripe_setup({})
    with pytest.raises(mod.StripeNotConfiguredError):
        mod.find_stripe_evidence("a@b.com")


def test_unknown_account_lists_configured(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {}), "app-two": ("acct_A", "rk_test_a", {})})
    with pytest.raises(mod.UnknownStripeAccountError, match="Configured: zim, app-two"):
        mod.find_stripe_evidence("a@b.com", "nope")


def test_searches_every_account_with_its_own_key(mod, stripe_setup):
    clients = stripe_setup({
        "zim": ("acct_Z", "rk_test_z", full_account()),
        "app-two": ("acct_A", "rk_test_a", {"customers": []}),
    })
    out = mod.find_stripe_evidence("a@b.com")
    assert [(r["account"], r["account_id"]) for r in out] == [("zim", "acct_Z"), ("app-two", "acct_A")]
    assert set(clients) == {"rk_test_z", "rk_test_a"}  # one client per account, never one key for both
    assert out[0]["customers"] and out[1]["customers"] == []


def test_one_account_only(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {}), "app-two": ("acct_A", "rk_test_a", {"customers": []})})
    out = mod.find_stripe_evidence("a@b.com", "app-two")
    assert [r["account"] for r in out] == ["app-two"]
    assert list(clients) == ["rk_test_a"]


def test_one_failing_account_does_not_hide_others(mod, stripe_setup):
    stripe_setup({
        "zim": ("acct_Z", "rk_test_z", {"customers": stripe.AuthenticationError("revoked")}),
        "app-two": ("acct_A", "rk_test_a", full_account()),
        "app-four": ("acct_B", None, {}),
    })
    out = {r["account"]: r for r in mod.find_stripe_evidence("a@b.com")}
    assert out["zim"]["error"] == "invalid or revoked key for zim"
    assert out["app-two"]["customers"]
    assert out["app-four"]["error"].startswith("not configured")


def test_email_is_trimmed(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": []})})
    mod.find_stripe_evidence("  a@b.com \n")
    assert clients["rk_test_z"].calls[0] == ("customers", {"email": "a@b.com", "limit": 10})


def test_connection_error_in_one_account_keeps_others(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"customers": stripe.APIConnectionError("down")}),
                  "app-two": ("acct_A", "rk_test_a", full_account())})
    out = {r["account"]: r for r in mod.find_stripe_evidence("a@b.com")}
    assert out["zim"]["error"].startswith("APIConnectionError") and out["app-two"]["customers"]
