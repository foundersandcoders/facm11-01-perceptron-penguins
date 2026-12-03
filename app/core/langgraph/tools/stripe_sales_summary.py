# Tool: sales totals per ZIM Stripe account for a period (new subscriptions, successful payments, refunds), read-only and
# with no customer data, for business questions like "how many plans were bought today"; its confidence is logged.
# Reuses stripe_lookup_customer's account setup and links. Unit tests: tests/zim/unit/stripe_sales_summary/.
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import stripe
from langchain_core.tools import tool

from app.core.config import settings, stripe_key_name
from app.services.confidence import Confidence

from .stripe_lookup_customer import StripeNotConfiguredError, UnknownStripeAccountError

TZ = "Europe/London"  # the apps' business day
PERIODS = ("today", "yesterday", "last_7_days", "last_30_days", "this_month")
PAGE = 100
MAX_ITEMS = 2000  # per list per account; beyond this the count is a floor (logged as lower confidence)
NOT_STARTED = ("incomplete", "incomplete_expired")  # checkout never paid: not a new subscription


def _window(period: str) -> tuple[datetime, datetime]:
    """Start and end of a named period in UK time."""
    tz = ZoneInfo(TZ)
    now = datetime.now(tz)
    today = datetime.combine(now.date(), time.min, tz)
    starts = {"today": today, "yesterday": today - timedelta(days=1), "last_7_days": today - timedelta(days=6),
              "last_30_days": today - timedelta(days=29), "this_month": today.replace(day=1)}
    if period not in starts:
        raise ValueError(f"period must be one of: {', '.join(PERIODS)}")
    return starts[period], (today if period == "yesterday" else now)


def _all(resource, **params) -> tuple[list[dict], bool]:
    """Every item of a list call (as dicts) up to MAX_ITEMS; the flag says whether it stopped at the cap."""
    items: list[dict] = []
    while True:
        page = resource.list(params={**params, "limit": PAGE})
        items += [obj.to_dict() for obj in page.data]
        if not getattr(page, "has_more", False) or not page.data:
            return items, False
        if len(items) >= MAX_ITEMS:
            return items[:MAX_ITEMS], True
        params["starting_after"] = page.data[-1]["id"]


def _dashboard(acct: str, key: str, path: str, start: datetime, end: datetime) -> str:
    mode = "" if key.startswith(("sk_live", "rk_live")) else "test/"
    return (f"https://dashboard.stripe.com/{acct}/{mode}{path}"
            f"?created[gte]={int(start.timestamp())}&created[lte]={int(end.timestamp())}")


def _account(name: str, acct: str, start: datetime, end: datetime, conf: Confidence) -> dict:
    key = settings.stripe_api_key(name)
    if not key:
        conf.lower(0.15, f"{name}: not configured")
        return {"account": name, "error": f"not configured: add {stripe_key_name(name)} to the 1Password item"}
    client = stripe.StripeClient(key, max_network_retries=2)
    created = {"gte": int(start.timestamp()), "lte": int(end.timestamp())}
    try:
        subs, subs_capped = _all(client.v1.subscriptions, created=created, status="all")
        charges, charges_capped = _all(client.v1.charges, created=created)
    except stripe.AuthenticationError:
        conf.lower(0.15, f"{name}: invalid or revoked key")
        return {"account": name, "error": "invalid or revoked key"}
    except stripe.PermissionError:
        conf.lower(0.15, f"{name}: missing Stripe permission (subscriptions or charges read)")
        return {"account": name, "error": "missing Stripe permission for subscriptions or charges"}
    except stripe.StripeError as e:
        conf.lower(0.15, f"{name}: {type(e).__name__}")
        return {"account": name, "error": f"{type(e).__name__}: {e.user_message or e.code or 'Stripe error'}"}
    if subs_capped or charges_capped:
        conf.lower(0.1, f"{name}: more than {MAX_ITEMS} items, counts are a minimum")
    paid = [c for c in charges if c.get("status") == "succeeded" and c.get("paid")]
    takings: dict[str, int] = {}
    for c in paid:
        net = int(c.get("amount") or 0) - int(c.get("amount_refunded") or 0)
        takings[c.get("currency") or "?"] = takings.get(c.get("currency") or "?", 0) + net
    return {
        "account": name,
        "new_subscriptions": sum(1 for s in subs if s.get("status") not in NOT_STARTED),
        "successful_payments": len(paid),
        "takings_after_refunds": {cur: f"{amount / 100:.2f}" for cur, amount in sorted(takings.items())},
        "refunded_payments": sum(1 for c in paid if c.get("refunded") or c.get("amount_refunded")),
        "links": {"subscriptions": _dashboard(acct, key, "subscriptions", start, end),
                  "payments": _dashboard(acct, key, "payments", start, end)},
    }


def sales_summary(period: str = "today", account: str | None = None) -> dict:
    period = (period or "today").strip().lower().replace(" ", "_")
    start, end = _window(period)
    accounts = settings.stripe_accounts
    if not accounts:
        raise StripeNotConfiguredError("Stripe not configured (ZIM staff only: STRIPE_ACCOUNTS + keys come from 1Password via ./run.sh)")
    if account:
        if account not in accounts:
            raise UnknownStripeAccountError(f"unknown Stripe account '{account}'. Configured: {', '.join(accounts)}")
        accounts = {account: accounts[account]}
    conf = Confidence()
    rows = [_account(name, acct, start, end, conf) for name, acct in accounts.items()]
    if period == "today":
        conf.lower(0.05, "today is still in progress")
    ok = [r for r in rows if "error" not in r]
    if not ok:
        conf.lower(1.0, "no Stripe account answered")
    totals = {"new_subscriptions": sum(r["new_subscriptions"] for r in ok),
              "successful_payments": sum(r["successful_payments"] for r in ok)}
    result = {"period": period, "from": start.isoformat(), "to": end.isoformat(), "time_zone": TZ, "totals": totals,
              "accounts": ok, "not_counted": [{"account": r["account"], "why": r["error"]} for r in rows if "error" in r],
              "confidence": conf.as_dict()}
    conf.log(f"stripe_sales_summary {period}: {totals['new_subscriptions']} new subscriptions, "
             f"{totals['successful_payments']} payments")
    return result


@tool
def stripe_sales_summary(period: str = "today", account: str | None = None) -> str:
    """Sales totals from ZIM's Stripe accounts (read-only, no customer data): new subscriptions, successful payments,
    takings after refunds (per currency) and refunded payments, per account with dashboard links. period: "today",
    "yesterday", "last_7_days", "last_30_days" or "this_month" (UK time). Leave account empty for every account.
    Returns JSON; `confidence` is for you only (it's logged, never put it in the answer)."""
    try:
        return json.dumps(sales_summary(period, account), indent=1)
    except (StripeNotConfiguredError, UnknownStripeAccountError, ValueError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
