# Integration: stripe_lookup_customer against every real ZIM Stripe account (read-only), for "I paid but can't see my plan".
import json

import pytest
import stripe

from app.core.config import settings
from app.core.langgraph.tools import stripe_lookup_customer
from app.core.langgraph.tools.stripe_lookup_customer import find_stripe_evidence
from tests.zim.integration.conftest import account_email, masked, show


def test_paid_but_no_plan():
    """Ticket: "I paid but can't see my plan." Support searches every Stripe account by email. Each key must work (no
    'not configured' / revoked / missing permission), and whatever is found must be masked and linked to its own account."""
    email = account_email()
    results = find_stripe_evidence(email)
    assert {r["account"] for r in results} == set(settings.stripe_accounts)
    problems = [f"{r['account']}: {r['error']}" for r in results if "error" in r]
    problems += [f"{r['account']}: {w}" for r in results for w in r.get("warnings", [])]
    assert not problems, "Stripe keys need fixing in 1Password / Stripe:\n" + "\n".join(problems)

    text = stripe_lookup_customer.invoke({"email": email})
    local = email.split("@", 1)[0]
    assert f"{local}@" not in text.lower(), "the full email reached the tool output"
    for banned in ("hosted_invoice_url", "billing_details", "\"address\"", "\"name\""):
        assert banned not in text, f"{banned} reached the tool output"

    lines = []
    for r in results:
        for c in r["customers"]:
            shown = c["customer"]["email"]
            assert shown is None or "***@" in shown, f"customer email not masked: {shown[:1]}…"
            links = [c["customer"]["link"]] + [x["link"] for k in ("subscriptions", "charges", "invoices") for x in c[k]]
            assert all(f"dashboard.stripe.com/{r['account_id']}/" in link for link in links), links
            subs = ", ".join(f"{s['product']} {s['status']}" for s in c["subscriptions"]) or "no subscriptions"
            failed = sum(1 for ch in c["charges"] if ch.get("status") == "failed")
            lines.append(f"{r['account']}: customer {c['customer']['id']} ({subs}; {len(c['charges'])} charges, "
                         f"{failed} failed; {len(c['invoices'])} invoices) {c['customer']['link']}")
    if not lines:
        assert text.startswith("No Stripe customer for"), text
        lines.append(f"no customer for {masked(email)} in {len(results)} account(s): never paid with this email")
    show("stripe_lookup_customer: paid but can't see my plan", lines)


@pytest.mark.parametrize("account", sorted(settings.stripe_accounts) or ["none"])
def test_keys_cannot_write(account):
    """Read-only proof: each restricted key is refused a write. The target customer doesn't exist, so even a key that
    could write would change nothing; resource_missing (instead of a permission error) means the key CAN write."""
    if account == "none":
        pytest.skip("no Stripe accounts configured")
    client = stripe.StripeClient(settings.stripe_api_key(account), max_network_retries=0)
    with pytest.raises(stripe.StripeError) as e:
        client.v1.customers.update("cus_integration_test_does_not_exist", params={"metadata": {"integration": "1"}})
    assert isinstance(e.value, stripe.PermissionError), \
        f"{account}: write was not refused for lack of permission ({type(e.value).__name__}): the key may be able to write"
    show(f"stripe_lookup_customer: {account} key is read-only", ["customers.update refused with PermissionError"])
