# Unit tests for stripe_sales_summary: counts new subscriptions and paid charges per account, nets refunds, never returns
# customer data, reports a broken account without hiding the others, and logs its confidence.
import json

import stripe

from app.core.langgraph.tools import stripe_sales_summary
from app.core.langgraph.tools.stripe_sales_summary import sales_summary

SUBS = [{"id": "sub_1", "status": "active", "customer": "cus_1"}, {"id": "sub_2", "status": "trialing"},
        {"id": "sub_3", "status": "incomplete"}]
CHARGES = [
    {"id": "ch_1", "status": "succeeded", "paid": True, "amount": 1299, "amount_refunded": 0, "currency": "gbp",
     "billing_details": {"email": "a@b.com", "name": "Someone"}},
    {"id": "ch_2", "status": "succeeded", "paid": True, "amount": 500, "amount_refunded": 500, "refunded": True,
     "currency": "gbp"},
    {"id": "ch_3", "status": "failed", "paid": False, "amount": 999, "currency": "gbp"},
]


def test_counts_per_account(stripe_setup, logged):
    clients = stripe_setup({"zim": ("acct_Z", "rk_live_z", {"subscriptions": SUBS, "charges": CHARGES})})
    r = sales_summary("today")
    a = r["accounts"][0]
    assert (a["new_subscriptions"], a["successful_payments"], a["refunded_payments"]) == (2, 2, 1)
    assert a["takings_after_refunds"] == {"gbp": "12.99"}
    assert a["links"]["subscriptions"].startswith("https://dashboard.stripe.com/acct_Z/subscriptions?created[gte]=")
    assert r["totals"] == {"new_subscriptions": 2, "successful_payments": 2} and r["time_zone"] == "Europe/London"
    params = clients["rk_live_z"].calls[0][1]
    assert params["status"] == "all" and params["created"]["gte"] <= params["created"]["lte"]


def test_no_customer_data_in_the_output(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"subscriptions": SUBS, "charges": CHARGES})})
    out = stripe_sales_summary.invoke({"period": "yesterday"})
    assert "a@b.com" not in out and "Someone" not in out and "cus_1" not in out and "/test/" in out


def test_a_broken_account_does_not_hide_the_others(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"subscriptions": SUBS, "charges": []}),
                  "three": ("acct_A", "rk_test_a", {"subscriptions": stripe.PermissionError("no"), "charges": []}),
                  "web": ("acct_W", None, {})})
    r = sales_summary("last_7_days")
    assert [a["account"] for a in r["accounts"]] == ["zim"]
    assert {x["account"] for x in r["not_counted"]} == {"three", "web"}
    assert r["confidence"]["level"] == "medium"
    assert logged[0][0].startswith("stripe_sales_summary last_7_days: 2 new subscriptions, 0 payments, confidence")


def test_errors_are_text(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    assert stripe_sales_summary.invoke({"period": "decade"}).startswith("Error: couldn't understand the period")
    assert stripe_sales_summary.invoke({"account": "nope"}).startswith("Error: unknown Stripe account 'nope'")
    assert json.loads(stripe_sales_summary.invoke({"period": "this_month"}))["totals"]["new_subscriptions"] == 0
