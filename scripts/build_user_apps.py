# Builds the local user -> app maps the DB tool joins on (the zim-api DB stores no app per user), read-only: every prod
# Cognito pool's user subs -> app, and every Stripe account's customer ids -> account. Run after each prod-testing refresh:
#   ./run.sh -- uv run python scripts/build_user_apps.py
# Writes data/zim-db-user-apps.csv and data/zim-db-stripe-customers.csv (gitignored: data/ is local only). Ids only.
import csv
import sys
from pathlib import Path

import boto3
import stripe

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from anywhere: app.* imports

from app.core.config import settings  # noqa: E402
from app.services import zim_db  # noqa: E402

APP_NAMES = {"akw": "akwaabasim"}  # Cognito pool name -> app name when they differ
SKIP_SUFFIXES = ("_dev", "_old")  # dev pools aren't in the prod copy


def cognito_subs() -> dict[str, str]:
    """sub -> app for every prod pool in COGNITO_POOLS (one pool per app)."""
    session = boto3.Session(profile_name=settings.aws_profile or None)
    found: dict[str, str] = {}
    for pool, pool_id in settings.cognito_pools.items():
        if pool.endswith(SKIP_SUFFIXES):
            continue
        client = session.client("cognito-idp", region_name=pool_id.split("_", 1)[0])
        app, n = APP_NAMES.get(pool, pool), 0
        for page in client.get_paginator("list_users").paginate(UserPoolId=pool_id, AttributesToGet=["sub"]):
            for user in page["Users"]:
                sub = next((a["Value"] for a in user.get("Attributes", []) if a["Name"] == "sub"), None)
                if sub:
                    found[sub.lower()] = app
                    n += 1
        print(f"cognito {pool}: {n} users")
    return found


def stripe_customers() -> dict[str, str]:
    """customer id -> Stripe account name for every account in STRIPE_ACCOUNTS."""
    found: dict[str, str] = {}
    for name in settings.stripe_accounts:
        key = settings.stripe_api_key(name)
        if not key:
            print(f"stripe {name}: no key, skipped")
            continue
        client = stripe.StripeClient(key, max_network_retries=2)
        params, n = {"limit": 100}, 0
        while True:
            page = client.v1.customers.list(params=params)
            for c in page.data:
                found[c.id] = name
                n += 1
            if not page.has_more or not page.data:
                break
            params["starting_after"] = page.data[-1].id
        print(f"stripe {name}: {n} customers")
    return found


def write(path: Path, header: tuple[str, str], rows: dict[str, str]) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(sorted(rows.items()))
    print(f"wrote {len(rows)} rows to {path.relative_to(path.parents[1])}")


if __name__ == "__main__":
    write(zim_db.USER_APPS_PATH, ("uuid", "app"), cognito_subs())
    write(zim_db.STRIPE_APPS_PATH, ("stripe_id", "stripe_account"), stripe_customers())
