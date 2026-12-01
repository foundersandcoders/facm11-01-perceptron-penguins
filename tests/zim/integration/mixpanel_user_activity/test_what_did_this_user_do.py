# Integration: mixpanel_user_activity against real Mixpanel (read-only), for "What did this user do in the app before it went wrong?".
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_user_activity
from app.services.mixpanel import SAFE_PROPERTIES
from tests.zim.integration.conftest import account_email, call, masked, show

TIMELINE_KEYS = {"time", "event", "failure", *SAFE_PROPERTIES}


def test_my_own_app_timeline():
    """Ticket: "Jake says the app logged him out and he couldn't buy a plan: what did he do?" Your own account
    (IT_ACCOUNT_EMAIL) is the known subject: found by email, timeline only has app context, identity never returned."""
    email = account_email()
    out = call(mixpanel_user_activity, email=email, days=90)
    assert out["profiles_found"] >= 1, f"{masked(email)} not found in Mixpanel in 90 days: {out}"
    assert "zim_app" in {p["project"] for p in out["profiles"]}, out["profiles"]
    for p in out["profiles"]:
        assert p["events_in_window"] >= len(p["timeline"]) > 0
        times = [e["time"] for e in p["timeline"]]
        assert times == sorted(times, reverse=True), "newest first"
        for e in p["timeline"]:
            assert set(e) <= TIMELINE_KEYS, set(e) - TIMELINE_KEYS
        assert "/app/profile#distinct_id=" in p["link"]
    text = json.dumps({**out, "profiles": [{k: v for k, v in p.items() if k != "link"} for p in out["profiles"]]})
    assert email.lower() not in text.lower() and "@" not in text, "identity leaked into the tool output"
    show("mixpanel_user_activity: your own timeline", [
        f"{p['project']}: {p['events_in_window']} events in 90d, {p['failures_in_window']} failures, last "
        f"{p['last_event']}: " + ", ".join(e["event"] for e in p["timeline"][:5]) + f" {p['link']}"
        for p in out["profiles"]])


def test_unknown_email_finds_nobody():
    """Ticket with a typo'd email: the tool must say nobody was found (and why that can happen), not guess."""
    out = call(mixpanel_user_activity, email="nobody-incident-trawlers@example.invalid", days=7, project="sbb_app")
    assert out["profiles_found"] == 0 and "guests aren't identified" in out["note"], out
