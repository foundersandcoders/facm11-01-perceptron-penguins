# Integration: stripe_sales_summary against every real ZIM Stripe account (read-only): totals with links, no customer data.
from app.core.langgraph.tools import stripe_sales_summary
from tests.zim.integration.conftest import account_email, call, show


def test_sales_last_7_days():
    """CEO: "How many new subscriptions and payments did we get this week?" Every account answers with links, and
    nothing about a customer is in the output."""
    out = stripe_sales_summary.invoke({"period": "last_7_days"})
    r = call(stripe_sales_summary, period="last_7_days")
    assert not r["not_counted"], r["not_counted"]
    assert all(a["links"]["payments"].startswith("https://dashboard.stripe.com/acct_") for a in r["accounts"])
    assert r["totals"]["successful_payments"] > 0
    assert account_email() not in out and "cus_" not in out and "billing_details" not in out
    show("stripe_sales_summary: last 7 days", [
        f"{a['account']}: {a['new_subscriptions']} new subscriptions, {a['successful_payments']} payments, "
        f"takings {a['takings_after_refunds']}" for a in r["accounts"]] + [f"confidence (logged): {r['confidence']['score']}"])
