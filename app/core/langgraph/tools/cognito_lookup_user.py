# Tool: read-only Cognito user lookup; only calls get/list APIs so a workflow can't change users, even with prod credentials.
# If you change this file, update cognito_lookup_user-Overviewprompt.md (same folder) to match.
import json
import re

import boto3
from langchain_core.tools import tool

from app.core.config import settings

class UnknownPoolError(Exception):
    """The pool name isn't a key in COGNITO_POOLS."""


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _summarise(client, pool_id: str, user: dict) -> dict:
    """Turn one Cognito user (from list_users or admin_get_user) into compact JSON-safe fields, plus its groups."""
    attrs = user.get("Attributes") or user.get("UserAttributes") or []
    username = user["Username"]
    groups = client.admin_list_groups_for_user(UserPoolId=pool_id, Username=username)["Groups"]
    return {
        "username": username,
        "status": user.get("UserStatus"),
        "enabled": user.get("Enabled"),
        "created": user["UserCreateDate"].isoformat() if user.get("UserCreateDate") else None,
        "updated": user["UserLastModifiedDate"].isoformat() if user.get("UserLastModifiedDate") else None,
        "attributes": {a["Name"]: a["Value"] for a in attrs},
        "groups": [g["GroupName"] for g in groups],
        "mfa": user.get("MFAOptions") or user.get("UserMFASettingList") or [],
    }


def find_users(query: str, pool: str = "zim") -> list[dict]:
    """Find users by email, sub (UUID) or username; [] if none. Raises on errors (used by the tool and the find-user route)."""
    pool_id = settings.cognito_pools.get(pool)
    if not pool_id:
        raise UnknownPoolError(f"unknown pool '{pool}'. Configured: {', '.join(settings.cognito_pools) or 'none'}")

    region = pool_id.split("_", 1)[0]  # pool IDs look like eu-west-2_XXXXXXXXX
    session = boto3.Session(profile_name=settings.aws_profile or None)
    client = session.client("cognito-idp", region_name=region)

    q = query.strip().replace('"', "")
    if "@" in q:
        users = client.list_users(UserPoolId=pool_id, Filter=f'email = "{q}"', Limit=5)["Users"]
    elif UUID.match(q):
        users = client.list_users(UserPoolId=pool_id, Filter=f'sub = "{q}"', Limit=1)["Users"]
    else:
        try:
            users = [client.admin_get_user(UserPoolId=pool_id, Username=q)]
        except client.exceptions.UserNotFoundException:
            users = []

    return [_summarise(client, pool_id, u) for u in users]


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
    except UnknownPoolError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
