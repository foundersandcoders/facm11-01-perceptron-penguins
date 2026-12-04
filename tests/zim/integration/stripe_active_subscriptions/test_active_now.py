# Integration: stripe_active_subscriptions against every real ZIM Stripe account (read-only): live counts, no customer data.
from app.core.langgraph.tools import stripe_active_subscriptions
from tests.zim.integration.conftest import account_email, call, show


def test_active_domestic_subscriptions_now():
    """CEO: "How many active UK domestic subscriptions do we have?" Every account answers with a dashboard link, and
    nothing about a customer is in the output."""
    out = stripe_active_subscriptions.invoke({})
    r = call(stripe_active_subscriptions)
    assert not r["not_counted"], r["not_counted"]
    assert all(a["link"].startswith("https://dashboard.stripe.com/acct_") for a in r["accounts"])
    assert r["total_active_plan_subscriptions"] > 0
    assert account_email() not in out and "cus_" not in out and "sub_" not in out
    show("stripe_active_subscriptions: now", [
        f"{a['account']}: {a['active_plan_subscriptions']} active plan subscriptions "
        f"({a['cancelling_at_period_end']} cancelling), {a['active_usage_billing']} usage billing, "
        f"not paying {a['not_paying']}" for a in r["accounts"]] + [f"confidence (logged): {r['confidence']['score']}"])
