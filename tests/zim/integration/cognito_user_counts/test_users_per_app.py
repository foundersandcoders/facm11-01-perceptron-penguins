# Integration: cognito_user_counts against the real prod Cognito pools (read-only): users per app, no user data.
from app.core.langgraph.tools import cognito_user_counts
from tests.zim.integration.conftest import account_email, call, show, skip_without_cognito


def test_users_per_app_now():
    """CEO: "How many users does each of our apps have?" Every prod pool answers with a console link, and no user data."""
    skip_without_cognito()
    out = cognito_user_counts.invoke({})
    r = call(cognito_user_counts)
    assert not r["not_counted"], r["not_counted"]
    assert {"ZIM", "SBB"} <= {a["app"] for a in r["apps"]} and r["total_users"] > 0
    assert all(a["link"].startswith("https://") for a in r["apps"])
    assert account_email() not in out and "@" not in out
    show("cognito_user_counts: now", [f"{a['app']}: {a['users']} users" for a in r["apps"]]
         + [f"confidence (logged): {r['confidence']['score']}"])
