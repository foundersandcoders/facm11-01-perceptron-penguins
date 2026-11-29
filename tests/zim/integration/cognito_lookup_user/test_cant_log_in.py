# Integration: cognito_lookup_user against the real prod Cognito pool (read-only), for the ticket "Jake can't log in".
import json
import re
import uuid

from app.core.config import settings
from app.core.langgraph.tools import cognito_lookup_user
from app.core.langgraph.tools.apm_tool import apm_errors
from tests.zim.integration.conftest import account_email, masked, show

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def lookup(query: str) -> str:
    out = cognito_lookup_user.invoke({"query": query})
    assert not out.startswith("Error:"), f"{out}\n(AWS SSO expired? ./integration_test.sh signs you in)"
    return out


def test_cant_log_in_known_account():
    """Ticket: "Jake can't log in." Support looks Jake up by email: one healthy account, found again by its sub, with a
    console link to the right pool; then checks APM for his failed requests by that sub."""
    email = account_email()
    users = json.loads(lookup(email))
    assert len(users) == 1, f"expected exactly one user for {masked(email)}, got {len(users)} (duplicate accounts?)"
    user = users[0]
    sub = user["attributes"]["sub"]
    assert UUID_RE.match(sub)
    assert user["status"] == "CONFIRMED" and user["enabled"] is True, (user["status"], user["enabled"])
    assert user["attributes"].get("email", "").lower() == email.lower()
    pool_id = settings.cognito_pools["zim"]
    assert f"/user-pools/{pool_id}/user-management/users/details/" in user["links"]["cognito_console"]

    again = json.loads(lookup(sub))  # the sub finds the same user
    assert [u["username"] for u in again] == [user["username"]]

    failed = json.loads(apm_errors.invoke({"minutes": 10080, "user_sub": sub}))  # the next step in zim_incident
    assert "failed_requests" in failed and "requests" in failed["activity"], failed
    activity = failed["activity"]
    show("cognito_lookup_user: Jake can't log in", [
        f"{masked(email)} -> 1 user, status {user['status']}, enabled {user['enabled']}, "
        f"email_verified {user['attributes'].get('email_verified')}, groups {user['groups']}, mfa {bool(user['mfa'])}",
        f"found again by sub {sub[:8]}…; console: {user['links']['cognito_console']}",
        f"APM in 7 days: {activity['requests']} requests on {activity['routes']} routes, "
        f"{len(failed['failed_requests'])} failing route(s)"
        + (" (didn't use the app this week, so 'no failures' says nothing)" if not activity["requests"] else ""),
        "verdict: account is fine, so the cause is elsewhere (password, app version, network)"])


def test_unknown_email_is_not_found():
    """Ticket: "I can't log in" from an email that has no account (typo, or signed up another way)."""
    email = f"it-{uuid.uuid4().hex[:12]}@example.invalid"
    out = lookup(email)
    assert out.startswith("No user found for"), out
    show("cognito_lookup_user: unknown email", [f"{email} -> {out}"])
