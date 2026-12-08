# Tool: read-only Stripe evidence for an email, a customer id (cus_) or a payment id (pi_/ch_) across every configured Stripe account (one key each); list calls only, customer email/name/phone (tokenised by the PII vault), no cards, dashboard links.
# If you change this file, update tests/zim/unit/stripe_lookup_customer/.
import json
from datetime import datetime, timezone

import stripe
from langchain_core.tools import tool

from app.core.config import settings, stripe_key_name


MAX_CUSTOMERS = 10  # per account; duplicates for one email are common (e.g. one record per checkout)


class StripeNotConfiguredError(Exception):
    """No Stripe accounts in STRIPE_ACCOUNTS: live Stripe data is for ZIM staff only (keys live in .env or 1Password, never the repo)."""


class UnknownStripeAccountError(Exception):
    """The account name isn't a key in STRIPE_ACCOUNTS."""


def _when(ts: int | None) -> str | None:
    """Stripe's Unix timestamps as ISO dates."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None


def _link(acct: str, obj, path: str) -> str:
    """Dashboard link to an object in account acct; needs a Stripe login to open, so it's safe to keep in traces."""
    prefix = f"{acct}/" if acct else ""
    mode = "" if obj.get("livemode") else "test/"
    return f"https://dashboard.stripe.com/{prefix}{mode}{path}"


def _list(resource, **params) -> list[dict]:
    """One page of a Stripe list call as plain dicts (StripeObjects don't support .get)."""
    return [obj.to_dict() for obj in resource.list(params=params).data]


def _safe_list(warnings: list[str], name: str, resource, **params) -> list[dict]:
    """_list, but a missing permission (403) is noted in warnings and skipped instead of failing the lookup."""
    try:
        return _list(resource, **params)
    except stripe.PermissionError:
        warnings.append(f"missing Stripe permission for {name}")
        return []


def _find_customers(client, email: str) -> list[dict]:
    """Customers with this email, ignoring case. Stripe's list filter is case-sensitive ("Jane@" != "jane@"), so we also use
    search (case-insensitive) and merge the two, de-duplicated. Search can lag ~1 minute for brand-new customers."""
    found = {c["id"]: c for c in _list(client.v1.customers, email=email, limit=MAX_CUSTOMERS)}
    quoted = email.replace("\\", "\\\\").replace("'", "\\'")
    try:
        hits = client.v1.customers.search(params={"query": f"email:'{quoted}'", "limit": MAX_CUSTOMERS}).data
        for c in hits:
            found.setdefault(c["id"], c.to_dict())
    except stripe.InvalidRequestError:
        pass  # search unavailable for this account: the exact-case list result still stands
    return list(found.values())[:MAX_CUSTOMERS]


def _retrieve(resource, obj_id: str) -> dict | None:
    """One object by id as a plain dict, or None if it isn't in this account (ids are per account, so that's normal)."""
    try:
        return resource.retrieve(obj_id).to_dict()
    except stripe.InvalidRequestError as e:
        if e.code == "resource_missing":
            return None
        raise


def _find_by_id(client, acct: str, warnings: list[str], stripe_id: str, out: dict) -> list[dict]:
    """Customers for a cus_ id, or for the customer behind a pi_/ch_ payment. A payment id also puts that payment itself
    in out["payment"], so it's reported even if the customer has more than the 10 most recent charges listed."""
    if stripe_id.startswith("cus_"):
        cu = _retrieve(client.v1.customers, stripe_id)
        return [cu] if cu and not cu.get("deleted") else []
    if stripe_id.startswith("ch_"):
        charge = _retrieve(client.v1.charges, stripe_id)
    elif stripe_id.startswith("pi_"):
        pi = _retrieve(client.v1.payment_intents, stripe_id)
        if pi is None:
            return []
        charge = _retrieve(client.v1.charges, _id(pi.get("latest_charge"))) if pi.get("latest_charge") else None
        out["payment"] = {"payment_intent": pi["id"], "status": pi["status"], "amount": pi["amount"], "currency": pi["currency"],
                          "created": _when(pi.get("created")), "link": _link(acct, pi, f"payments/{pi['id']}")}
    else:
        raise ValueError("stripe_id must be a Stripe customer (cus_...), payment (pi_...) or charge (ch_...) id")
    if charge is None:
        return []
    out["payment"] = {**out.get("payment", {}), "charge": _charge(client, acct, warnings, charge)}
    cu = _retrieve(client.v1.customers, _id(charge.get("customer"))) if charge.get("customer") else None
    return [cu] if cu and not cu.get("deleted") else []


def _id(value) -> str | None:
    """An expandable field is either an id string or an object; return the id."""
    return value if isinstance(value, str) or value is None else value.get("id")


def _product_ids(subs: list[dict]) -> list[str]:
    """Product ids of each subscription's first item (unexpanded, they're plain id strings)."""
    ids = []
    for s in subs:
        items = s["items"]["data"]
        product = items[0]["price"].get("product") if items and items[0].get("price") else None
        if isinstance(product, str) and product not in ids:
            ids.append(product)
    return ids


def _product_names(client, warnings: list[str], subs: list[dict]) -> dict[str, str]:
    """Product id -> name, in one products.list call. (Expanding data.items.data.price.product is 5 levels, and Stripe
    allows only 4, so names are fetched separately.)"""
    ids = _product_ids(subs)
    if not ids:
        return {}
    products = _safe_list(warnings, "products", client.v1.products, ids=ids, limit=len(ids))
    return {p["id"]: p.get("name") for p in products}


def _subscription(acct: str, s, product_names: dict[str, str] | None = None) -> dict:
    item = s["items"]["data"][0] if s["items"]["data"] else None
    price = item["price"] if item else None
    product = price.get("product") if price else None
    if isinstance(product, dict):  # already expanded
        product = product.get("name")
    elif product:
        product = (product_names or {}).get(product) or product  # name if we have it, else the prod_ id
    return {
        "id": s["id"],
        "status": s["status"],
        "product": product,
        "amount": price.get("unit_amount") if price else None,
        "currency": price.get("currency") if price else None,
        "interval": (price.get("recurring") or {}).get("interval") if price else None,
        # newer API versions keep the period on the item, older ones on the subscription
        "current_period_start": _when((item or {}).get("current_period_start") or s.get("current_period_start")),
        "current_period_end": _when((item or {}).get("current_period_end") or s.get("current_period_end")),
        "cancel_at_period_end": s.get("cancel_at_period_end"),
        "cancel_at": _when(s.get("cancel_at")),  # when a scheduled cancel takes effect
        "canceled_at": _when(s.get("canceled_at")),
        "ended_at": _when(s.get("ended_at")),
        # cancellation_requested (user/support), payment_failed or payment_disputed; None on old API versions
        "cancellation_reason": (s.get("cancellation_details") or {}).get("reason"),
        "latest_invoice": _id(s.get("latest_invoice")),
        "link": _link(acct, s, f"subscriptions/{s['id']}"),
    }


def _charge(client, acct: str, warnings: list[str], c) -> dict:
    pi = _id(c.get("payment_intent"))
    out = {
        "id": c["id"],
        "payment_intent": pi,
        "amount": c["amount"],
        "currency": c["currency"],
        "status": c["status"],
        "failure_code": c.get("failure_code"),
        "failure_message": c.get("failure_message"),
        "refunded": c.get("refunded"),
        "amount_refunded": c.get("amount_refunded"),
        "disputed": c.get("disputed"),
        "created": _when(c.get("created")),
        "link": _link(acct, c, f"payments/{pi or c['id']}"),
    }
    if c.get("amount_refunded"):
        out["refunds"] = [
            {"id": r["id"], "amount": r["amount"], "status": r["status"], "reason": r.get("reason"), "created": _when(r.get("created"))}
            for r in _safe_list(warnings, "refunds", client.v1.refunds, charge=c["id"], limit=5)
        ]
    if c.get("disputed"):
        out["disputes"] = [
            {"id": d["id"], "amount": d["amount"], "status": d["status"], "reason": d.get("reason"),
             "created": _when(d.get("created")), "link": _link(acct, d, f"disputes/{d['id']}")}
            for d in _safe_list(warnings, "disputes", client.v1.disputes, charge=c["id"], limit=5)
        ]
    return out


def _invoice(acct: str, i) -> dict:
    # No hosted_invoice_url / invoice_pdf: those are public links that open without a login.
    return {
        "id": i["id"],
        "number": i.get("number"),
        "status": i["status"],
        "amount_due": i.get("amount_due"),
        "amount_paid": i.get("amount_paid"),
        "currency": i.get("currency"),
        "attempt_count": i.get("attempt_count"),
        "created": _when(i.get("created")),
        "link": _link(acct, i, f"invoices/{i['id']}"),
    }


def _account_evidence(name: str, acct: str, email: str, stripe_id: str = "") -> dict:
    """One account's evidence. Errors are reported in the result, so one bad account doesn't hide the others."""
    out = {"account": name, "account_id": acct}
    key = settings.stripe_api_key(name)
    if not key:
        return {**out, "error": f"not configured: add {stripe_key_name(name)} to your settings (.env or 1Password)"}
    # Retries 429s (and network errors) with backoff: this key shares live rate limits with production.
    client = stripe.StripeClient(key, max_network_retries=2)
    warnings: list[str] = []
    try:
        customers = _find_customers(client, email) if email else _find_by_id(client, acct, warnings, stripe_id, out)
        found = out["customers"] = []  # set first, so an error part-way keeps the customers already gathered
        for cu in customers:
            cid = cu["id"]
            subs = _safe_list(warnings, "subscriptions", client.v1.subscriptions, customer=cid, status="all", limit=5)
            names = _product_names(client, warnings, subs)
            charges = _safe_list(warnings, "charges", client.v1.charges, customer=cid, limit=10)
            invoices = _safe_list(warnings, "invoices", client.v1.invoices, customer=cid, limit=10)
            found.append({
                "customer": {
                    "id": cid,
                    "email": cu.get("email"),  # the PII vault tokenises email, name and phone
                    "name": cu.get("name"),
                    "phone": cu.get("phone"),
                    "created": _when(cu.get("created")),
                    "delinquent": cu.get("delinquent"),
                    "currency": cu.get("currency"),
                    "link": _link(acct, cu, f"customers/{cid}"),
                },
                "subscriptions": [_subscription(acct, s, names) for s in subs],
                "charges": [_charge(client, acct, warnings, c) for c in charges],
                "invoices": [_invoice(acct, i) for i in invoices],
            })
    except stripe.AuthenticationError:
        out["error"] = f"invalid or revoked key for {name}"
    except stripe.PermissionError:
        out["error"] = "missing Stripe permission for customers"
    except stripe.RateLimitError:
        out["error"] = "rate limited by Stripe after retries; try again shortly"
    except stripe.InvalidRequestError as e:
        if e.code == "resource_missing":
            out["error"] = "resource_missing: the object may belong to a different Stripe account (not necessarily deleted)"
        else:
            out["error"] = f"InvalidRequestError: {e.user_message or e.code or str(e) or 'unknown'}"
    except stripe.StripeError as e:  # network blips, Stripe 5xx, ...: reported for this account only
        out["error"] = f"{type(e).__name__}: {e.user_message or e.code or str(e) or 'Stripe error'}"
    if warnings:
        out["warnings"] = sorted(set(warnings))
    return out


def find_stripe_evidence(email: str = "", account: str | None = None, stripe_id: str = "") -> list[dict]:
    """Evidence for this email (or Stripe customer/payment id) from one Stripe account, or every configured one
    (account=None); one dict per account.
    Raises if no accounts are configured or the account name is unknown."""
    accounts = settings.stripe_accounts
    if not accounts:
        raise StripeNotConfiguredError("Stripe not configured (ZIM staff only: set STRIPE_ACCOUNTS + keys in .env or 1Password)")
    if account:  # None or "" means every account (Claude often sends "")
        if account not in accounts:
            raise UnknownStripeAccountError(f"unknown Stripe account '{account}'. Configured: {', '.join(accounts)}")
        accounts = {account: accounts[account]}
    email, stripe_id = (email or "").strip(), (stripe_id or "").strip()
    if not email and not stripe_id:
        raise ValueError("email or stripe_id is required")
    if not email and not stripe_id.startswith(("cus_", "pi_", "ch_")):
        raise ValueError("stripe_id must be a Stripe customer (cus_...), payment (pi_...) or charge (ch_...) id")
    return [_account_evidence(name, acct, email, stripe_id) for name, acct in accounts.items()]


@tool
def stripe_lookup_customer(email: str = "", account: str | None = None, stripe_id: str = "") -> str:
    """Look up a customer in ZIM's Stripe accounts (read-only) by email, or by stripe_id when you have no email: a
    customer id (cus_..., the user's Stripe id in the database) or a payment id (pi_..., a payment's Stripe id there;
    or ch_...). A payment id also returns that payment itself under "payment" (status, amount, refunded, refunds), so use
    it to check whether a particular payment was refunded. Each ZIM app has its own Stripe account; leave account empty
    to search them all. Returns, per account, the customer's recent subscriptions, payments (charges, with any refunds and
    disputes) and invoices as JSON, each with a Stripe dashboard link. Amounts are in the smallest currency unit (e.g.
    pence). Includes the customer's email, name and phone; no card or address details."""
    try:
        results = find_stripe_evidence(email, account, stripe_id)
        if all(r.get("customers") == [] and not {"warnings", "error", "payment"} & set(r) for r in results):
            names = ", ".join(r["account"] for r in results)
            return f"No Stripe customer for {(email or stripe_id).strip()} in account(s): {names}"
        return json.dumps(results, indent=1, default=str)
    except (StripeNotConfiguredError, UnknownStripeAccountError, ValueError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
