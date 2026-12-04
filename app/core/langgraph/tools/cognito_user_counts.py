# Tool: how many people have an account in each ZIM app right now, live from Cognito (one prod user pool per app), the
# source of truth for signed-up users. One read-only describe_user_pool per pool; no user data. Its confidence is logged.
import json

import boto3
from langchain_core.tools import tool

from app.core.config import settings
from app.services.confidence import Confidence

APP_NAMES = {"zim": "ZIM", "sbb": "SBB", "akw": "AkwaabaSim"}  # pool name -> app name readers know; others as they are
SKIP_SUFFIXES = ("_dev", "_old")  # dev and retired pools aren't real customers


def _console_url(region: str, pool_id: str) -> str:
    return f"https://{region}.console.aws.amazon.com/cognito/v2/idp/user-pools/{pool_id}/user-management/users?region={region}"


def user_counts() -> dict:
    pools = {p: i for p, i in settings.cognito_pools.items() if not p.endswith(SKIP_SUFFIXES)}
    if not pools:
        raise ValueError("Cognito not configured (ZIM staff only: COGNITO_POOLS comes from 1Password via ./run.sh)")
    session = boto3.Session(profile_name=settings.aws_profile or None)
    conf = Confidence()
    apps, not_counted, last_error = [], [], None
    for pool, pool_id in pools.items():
        region = pool_id.split("_", 1)[0]
        try:
            info = session.client("cognito-idp", region_name=region).describe_user_pool(UserPoolId=pool_id)["UserPool"]
        except Exception as e:
            last_error = e
            conf.lower(0.2, f"{pool}: {type(e).__name__}")
            not_counted.append({"app": APP_NAMES.get(pool, pool), "why": type(e).__name__})
            continue
        apps.append({"app": APP_NAMES.get(pool, pool), "pool": pool, "users": info.get("EstimatedNumberOfUsers", 0),
                     "link": _console_url(region, pool_id)})
    if not apps:  # nothing counted (e.g. an expired AWS login): an error, never "0 users"
        conf.lower(1.0, "no Cognito pool answered")
        conf.log("cognito_user_counts: no Cognito pool answered")
        raise last_error
    conf.lower(0.05, "Cognito's user count is its own live estimate (within a few dozen of a full listing)")
    apps.sort(key=lambda a: -a["users"])
    total = sum(a["users"] for a in apps)
    conf.log(f"cognito_user_counts: {total} users in {len(apps)} apps")
    return {"as_of": "now (live from Cognito)", "total_users": total, "apps": apps, "not_counted": not_counted,
            "confidence": conf.as_dict()}


@tool
def cognito_user_counts() -> str:
    """How many people have signed up to each ZIM app, live from Cognito (read-only, no user data). This is the number
    for "how many users / sign-ups / accounts do we have" and "what apps do we have": one entry per app (ZIM, SBB,
    AkwaabaSim, ...) with users and a console link. ZIM Business users sign in through the ZIM app, so they are inside
    ZIM's count. Totals only, now; for sign-ups in a period use the database. Returns JSON; `confidence` is for you only."""
    try:
        return json.dumps(user_counts(), indent=1)
    except ValueError as e:
        return f"Error: {e}"
    except Exception as e:
        hint = ""
        if "sso" in f"{type(e).__name__} {e}".lower() or type(e).__name__ in ("NoCredentialsError", "ProfileNotFound"):
            hint = f" (AWS login needed: aws sso login --profile {settings.aws_profile or '<profile>'}, or restart ./run.sh)"
        return f"Error: {type(e).__name__}: {e}{hint}"
