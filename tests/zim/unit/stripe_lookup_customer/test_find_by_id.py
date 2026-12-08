# Tests looking a customer up by Stripe id instead of email: cus_ (Users.stripeID) or pi_/ch_ (Payments.stripeIntentID).
import json

from .conftest import CHARGE, CUSTOMER, PII, REFUND, full_account

PI = {"id": "pi_1", "status": "succeeded", "amount": 400, "currency": "usd", "created": 1700000000, "livemode": True,
      "latest_charge": "ch_1"}
PAID = {**CHARGE, "status": "succeeded", "failure_code": None, "failure_message": None, "customer": "cus_1"}


def by_id(**extra) -> dict:
    return {**full_account(), "customers.retrieve": {"cus_1": CUSTOMER}, "payment_intents.retrieve": {"pi_1": PI},
            "charges.retrieve": {"ch_1": PAID}, **extra}


def test_customer_id_finds_the_customer_without_an_email(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id())})
    [r] = mod.find_stripe_evidence(stripe_id="cus_1")
    assert r["customers"][0]["customer"]["id"] == "cus_1"
    assert ("customers.retrieve", {"id": "cus_1"}) in clients["rk_test_z"].calls
    assert not any(name == "customers.search" for name, _ in clients["rk_test_z"].calls)


def test_payment_id_returns_the_payment_and_its_customer(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id())})
    [r] = mod.find_stripe_evidence(stripe_id="pi_1")
    assert r["payment"]["status"] == "succeeded" and r["payment"]["amount"] == 400
    assert r["payment"]["charge"]["refunded"] is False and r["payment"]["charge"]["amount_refunded"] == 0
    assert r["payment"]["link"] == "https://dashboard.stripe.com/acct_Z/payments/pi_1"
    assert r["customers"][0]["customer"]["id"] == "cus_1"


def test_refunded_payment_lists_its_refunds(mod, stripe_setup):
    refunded = {**PAID, "refunded": True, "amount_refunded": 500}
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id(**{"charges.retrieve": {"ch_1": refunded}, "refunds": [REFUND]}))})
    [r] = mod.find_stripe_evidence(stripe_id="pi_1")
    assert r["payment"]["charge"]["refunds"][0]["id"] == "re_1"


def test_charge_id_works_too(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id())})
    [r] = mod.find_stripe_evidence(stripe_id="ch_1")
    assert r["payment"]["charge"]["id"] == "ch_1" and r["customers"][0]["customer"]["id"] == "cus_1"


def test_id_in_another_account_is_not_an_error(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id()), "app-two": ("acct_A", "rk_test_a", {})})
    zim, other = mod.find_stripe_evidence(stripe_id="pi_1")
    assert "payment" in zim and other["customers"] == [] and "error" not in other


def test_payment_not_found_anywhere_is_plain_text(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {}), "app-two": ("acct_A", "rk_test_a", {})})
    out = mod.stripe_lookup_customer.invoke({"stripe_id": "pi_9"})
    assert out == "No Stripe customer for pi_9 in account(s): zim, app-two"


def test_payment_without_a_customer_is_still_reported(mod, stripe_setup):
    guest = {**PAID, "customer": None}
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id(**{"charges.retrieve": {"ch_1": guest}}))})
    [r] = json.loads(mod.stripe_lookup_customer.invoke({"stripe_id": "pi_1"}))
    assert r["customers"] == [] and r["payment"]["charge"]["status"] == "succeeded"


def test_unknown_id_kind_is_an_error_without_calling_stripe(mod, stripe_setup):
    clients = stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    assert mod.stripe_lookup_customer.invoke({"stripe_id": "paym_1"}).startswith("Error: stripe_id must be")
    assert clients == {}


def test_payment_lookup_leaks_no_card_or_personal_details_beyond_the_customer(mod, stripe_setup):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", by_id())})
    out = json.dumps(mod.find_stripe_evidence(stripe_id="pi_1")[0]["payment"])
    for secret in PII:
        assert secret not in out
