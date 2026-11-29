# Tool: read-only Cognito user lookup; only calls get/list APIs so a workflow can't change users, even with prod credentials.
# If you change this file, update cognito_lookup_user-Overviewprompt.md (same folder) and tests/zim/unit/cognito_lookup_user/.
import json
import re
from urllib.parse import quote

import boto3
from langchain_core.tools import tool

from app.core.config import settings

class UnknownPoolError(Exception):
    """The pool name isn't a key in COGNITO_POOLS."""


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _console_url(region: str, pool_id: str, username: str) -> str:
    """Link to this user's page in the AWS Cognito console (works if you're signed in to that account)."""
    return (
        f"https://{region}.console.aws.amazon.com/cognito/v2/idp/user-pools/{pool_id}"
        f"/user-management/users/details/{quote(username, safe='')}?region={region}"
    )


def _mfa(client, pool_id: str, user: dict) -> tuple[list, str | None]:
    """(MFA settings, preferred MFA). list_users doesn't return a user's MFA settings (only the legacy SMS MFAOptions),
    so for a listed user they come from one read-only admin_get_user call."""
    if "UserMFASettingList" not in user and "PreferredMfaSetting" not in user:
        try:
            user = {**user, **client.admin_get_user(UserPoolId=pool_id, Username=user["Username"])}
        except client.exceptions.UserNotFoundException:
            pass  # deleted between the two calls: keep what list_users gave
    return user.get("UserMFASettingList") or user.get("MFAOptions") or [], user.get("PreferredMfaSetting")


def _summarise(client, region: str, pool_id: str, user: dict) -> dict:
    """Turn one Cognito user (from list_users or admin_get_user) into compact JSON-safe fields, plus its groups and links."""
    attrs = user.get("Attributes") or user.get("UserAttributes") or []
    username = user["Username"]
    groups = client.admin_list_groups_for_user(UserPoolId=pool_id, Username=username)["Groups"]
    mfa, preferred_mfa = _mfa(client, pool_id, user)
    return {
        "username": username,
        "status": user.get("UserStatus"),
        "enabled": user.get("Enabled"),
        "created": user["UserCreateDate"].isoformat() if user.get("UserCreateDate") else None,
        "updated": user["UserLastModifiedDate"].isoformat() if user.get("UserLastModifiedDate") else None,
        "attributes": {a["Name"]: a.get("Value") for a in attrs},  # Cognito may omit Value
        "groups": [g["GroupName"] for g in groups],
        "mfa": mfa,
        "preferred_mfa": preferred_mfa,
        "links": {"cognito_console": _console_url(region, pool_id, username)},
    }


def find_users(query: str, pool: str = "zim") -> list[dict]:
    """Find users by email, sub (UUID) or username; [] if none. Raises on errors (used by the tool and the find-user route)."""
    pool_id = settings.cognito_pools.get(pool)
    if not pool_id:
        raise UnknownPoolError(f"unknown pool '{pool}'. Configured: {', '.join(settings.cognito_pools) or 'none'}")

    if "_" not in pool_id:
        raise UnknownPoolError(f"pool '{pool}' has a malformed ID in COGNITO_POOLS (expected <region>_<id>)")
    q = query.strip().replace('"', "").replace("\\", "")  # quotes/backslashes would break the Cognito filter
    if not q:
        raise ValueError("empty query: give an email, sub or username")
    region = pool_id.split("_", 1)[0]  # pool IDs look like eu-west-2_XXXXXXXXX
    session = boto3.Session(profile_name=settings.aws_profile or None)
    client = session.client("cognito-idp", region_name=region)

    if "@" in q:
        users = client.list_users(UserPoolId=pool_id, Filter=f'email = "{q}"', Limit=5)["Users"]
    elif UUID.match(q):
        users = client.list_users(UserPoolId=pool_id, Filter=f'sub = "{q.lower()}"', Limit=1)["Users"]  # subs are lowercase
    else:
        try:
            users = [client.admin_get_user(UserPoolId=pool_id, Username=q)]
        except client.exceptions.UserNotFoundException:
            users = []

    return [_summarise(client, region, pool_id, u) for u in users]


@tool
def cognito_lookup_user(query: str, pool: str = "zim") -> str:
    """Look up a user in a Cognito user pool (read-only). query is an email, a sub (UUID) or a username.
    pool is a configured pool name, e.g. "zim". Returns the user's status, attributes and groups as JSON."""
    try:
        users = find_users(query, pool)
        if not users:
            q = query.strip().replace('"', "")
            return f"No user found for {q} in pool {pool}"
        return json.dumps(users, indent=1, default=str)
    except (UnknownPoolError, ValueError) as e:
        return f"Error: {e}"
    except Exception as e:
        hint = ""
        if "sso" in f"{type(e).__name__} {e}".lower() or type(e).__name__ in ("NoCredentialsError", "ProfileNotFound"):
            hint = f" (AWS login needed: aws sso login --profile {settings.aws_profile or '<profile>'}, or restart ./run.sh)"
        return f"Error: {type(e).__name__}: {e}{hint}"
