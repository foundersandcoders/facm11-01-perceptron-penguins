# Tool: how many subscriptions are live right now in each ZIM Stripe account (the source of truth for active domestic
# subscriptions, ahead of the DB copy), split into plan subscriptions vs metered ZIM Business usage billing, by product.
# Read-only, no customer data; its confidence is logged. Unit tests: tests/zim/unit/stripe_active_subscriptions/.
import json

import stripe
from langchain_core.tools import tool

from app.core.config import settings, stripe_key_name
from app.services.confidence import Confidence

from .stripe_lookup_customer import StripeNotConfiguredError, UnknownStripeAccountError
from .stripe_sales_summary import MAX_ITEMS, _all

LIVE = ("active", "trialing")  # what Stripe's dashboard counts as active
ALSO = ("past_due", "unpaid", "paused")  # still a subscription, but not paying right now: reported on their own line
TOP_PRODUCTS = 15


def _is_usage_billing(sub: dict) -> bool:
    """Every item is metered: a ZIM Business platform bill for usage, not a plan someone subscribed to."""
    items = (sub.get("items") or {}).get("data") or []
    return bool(items) and all(((i.get("price") or {}).get("recurring") or {}).get("usage_type") == "metered" for i in items)


def _product_names(client, ids: set[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    ids_left = sorted(i for i in ids if i)
    for start in range(0, len(ids_left), 100):
        for p in client.v1.products.list(params={"ids": ids_left[start:start + 100], "limit": 100}).data:
            p = p.to_dict()
            names[p["id"]] = p.get("name") or p["id"]
    return names


def _account(name: str, acct: str, conf: Confidence) -> dict:
    key = settings.stripe_api_key(name)
    if not key:
        conf.lower(0.15, f"{name}: not configured")
        return {"account": name, "error": f"not configured: add {stripe_key_name(name)} to the 1Password item"}
    client = stripe.StripeClient(key, max_network_retries=2)
    try:
        subs: dict[str, list[dict]] = {}
        for status in LIVE + ALSO:
            subs[status], capped = _all(client.v1.subscriptions, status=status)
            if capped:
                conf.lower(0.1, f"{name}: more than {MAX_ITEMS} {status} subscriptions, the count is a minimum")
        live = subs["active"] + subs["trialing"]
        plans = [s for s in live if not _is_usage_billing(s)]
        products = {(i.get("price") or {}).get("product") for s in plans for i in (s.get("items") or {}).get("data") or []}
        names = _product_names(client, products) if products else {}
    except stripe.AuthenticationError:
        conf.lower(0.15, f"{name}: invalid or revoked key")
        return {"account": name, "error": "invalid or revoked key"}
    except stripe.PermissionError:
        conf.lower(0.15, f"{name}: missing Stripe permission (subscriptions or products read)")
        return {"account": name, "error": "missing Stripe permission for subscriptions or products"}
    except stripe.StripeError as e:
        conf.lower(0.15, f"{name}: {type(e).__name__}")
        return {"account": name, "error": f"{type(e).__name__}: {e.user_message or e.code or 'Stripe error'}"}
    by_product: dict[str, int] = {}
    for s in plans:  # one count per subscription per product, so a subscription isn't counted twice for one product
        for pid in {(i.get("price") or {}).get("product") for i in (s.get("items") or {}).get("data") or []}:
            label = names.get(pid, "unknown product")
            by_product[label] = by_product.get(label, 0) + 1
    mode = "" if key.startswith(("sk_live", "rk_live")) else "test/"
    return {
        "account": name,
        "active_plan_subscriptions": len(plans),
        "cancelling_at_period_end": sum(1 for s in plans if s.get("cancel_at_period_end")),
        "active_usage_billing": len(live) - len(plans),
        "not_paying": {status: len(subs[status]) for status in ALSO if subs[status]},
        "by_product": dict(sorted(by_product.items(), key=lambda kv: -kv[1])[:TOP_PRODUCTS]),
        "link": f"https://dashboard.stripe.com/{acct}/{mode}subscriptions?status=active",
    }


def active_subscriptions(account: str | None = None) -> dict:
    accounts = settings.stripe_accounts
    if not accounts:
        raise StripeNotConfiguredError("Stripe not configured (ZIM staff only: STRIPE_ACCOUNTS + keys come from 1Password via ./run.sh)")
    if account:
        if account not in accounts:
            raise UnknownStripeAccountError(f"unknown Stripe account '{account}'. Configured: {', '.join(accounts)}")
        accounts = {account: accounts[account]}
    conf = Confidence()
    rows = [_account(name, acct, conf) for name, acct in accounts.items()]
    ok = [r for r in rows if "error" not in r]
    if not ok:
        conf.lower(1.0, "no Stripe account answered")
    total = sum(r["active_plan_subscriptions"] for r in ok)
    result = {"as_of": "now (live from Stripe)", "total_active_plan_subscriptions": total, "accounts": ok,
              "not_counted": [{"account": r["account"], "why": r["error"]} for r in rows if "error" in r],
              "confidence": conf.as_dict()}
    conf.log(f"stripe_active_subscriptions: {total} active plan subscriptions")
    return result


@tool
def stripe_active_subscriptions(account: str | None = None) -> str:
    """How many subscriptions are active right now in ZIM's Stripe accounts, live (read-only, no customer data). This
    is the number for "how many active (domestic) subscriptions do we have". Per account: active_plan_subscriptions
    (people paying monthly for a plan, e.g. the UK domestic plans; includes trialing), cancelling_at_period_end (still
    active, won't renew), active_usage_billing (ZIM Business platform bills for usage, not plans), not_paying (past_due,
    unpaid, paused: not counted as active), by_product and a dashboard link. Leave account empty for every account.
    zimconnections is both the ZIM and SBB apps. Returns JSON; `confidence` is for you only (it's logged)."""
    try:
        return json.dumps(active_subscriptions(account), indent=1)
    except (StripeNotConfiguredError, UnknownStripeAccountError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
