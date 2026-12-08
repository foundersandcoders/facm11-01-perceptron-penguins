# Unit tests for stripe_active_subscriptions: counts live plan subscriptions per account (metered ZIM Business usage
# billing apart, past_due not counted), names products, never returns customer data, and reports a broken account.
import json

import stripe

from app.core.langgraph.tools import stripe_active_subscriptions
from app.core.langgraph.tools.stripe_active_subscriptions import active_subscriptions


def item(product, usage="licensed"):
    return {"price": {"product": product, "recurring": {"interval": "month", "usage_type": usage}}}


PLAN = {"id": "sub_1", "customer": "cus_1", "cancel_at_period_end": False, "items": {"data": [item("prod_uk")]}}
LEAVING = {"id": "sub_2", "customer": "cus_2", "cancel_at_period_end": True, "items": {"data": [item("prod_uk")]}}
USAGE = {"id": "sub_3", "customer": "cus_3", "items": {"data": [item("prod_local", "metered"), item("prod_global", "metered")]}}
PRODUCTS = [{"id": "prod_uk", "name": "United Kingdom - 10GB - Monthly"}, {"id": "prod_local", "name": "ZIM Local Plans"}]


def by_status(answers):
    return lambda params: answers.get(params["status"], [])


def test_counts_live_plans_per_account(stripe_setup, logged):
    clients = stripe_setup({"zim": ("acct_Z", "rk_live_z", {
        "subscriptions": by_status({"active": [PLAN, USAGE], "trialing": [LEAVING], "past_due": [PLAN]}),
        "products": PRODUCTS})})
    r = active_subscriptions()
    a = r["accounts"][0]
    assert (a["active_plan_subscriptions"], a["cancelling_at_period_end"], a["active_usage_billing"]) == (2, 1, 1)
    assert a["not_paying"] == {"past_due": 1}
    assert a["by_product"] == {"United Kingdom - 10GB - Monthly": 2}
    assert a["link"] == "https://dashboard.stripe.com/acct_Z/subscriptions?status=active"
    assert r["total_active_plan_subscriptions"] == 2
    assert {c[1]["status"] for c in clients["rk_live_z"].calls if c[0] == "subscriptions"} == {
        "active", "trialing", "past_due", "unpaid", "paused"}
    assert logged[0][0].startswith("stripe_active_subscriptions: 2 active plan subscriptions")


def test_no_customer_data_in_the_output(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"subscriptions": by_status({"active": [PLAN]}), "products": PRODUCTS})})
    out = stripe_active_subscriptions.invoke({})
    assert "cus_1" not in out and "sub_1" not in out and "/test/subscriptions" in out


def test_a_broken_account_does_not_hide_the_others(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {"subscriptions": by_status({"active": [PLAN]}), "products": PRODUCTS}),
                  "three": ("acct_A", "rk_test_a", {"subscriptions": stripe.PermissionError("no")}),
                  "web": ("acct_W", None, {})})
    r = active_subscriptions()
    assert [a["account"] for a in r["accounts"]] == ["zim"] and r["total_active_plan_subscriptions"] == 1
    assert {x["account"] for x in r["not_counted"]} == {"three", "web"}


def test_errors_are_text(stripe_setup, logged):
    stripe_setup({"zim": ("acct_Z", "rk_test_z", {})})
    assert stripe_active_subscriptions.invoke({"account": "nope"}).startswith("Error: unknown Stripe account 'nope'")
    assert json.loads(stripe_active_subscriptions.invoke({}))["total_active_plan_subscriptions"] == 0
