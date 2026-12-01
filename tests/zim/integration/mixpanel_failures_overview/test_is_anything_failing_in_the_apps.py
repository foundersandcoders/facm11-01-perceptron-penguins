# Integration: mixpanel_failures_overview against real Mixpanel (read-only), for "More payment complaints this week: is anything broken in the apps?".
from app.core.langgraph.tools.mixpanel_tool import mixpanel_failures_overview
from tests.zim.integration.conftest import call, show

APPS = ("zim_app", "sbb_app")


def test_failures_across_every_app():
    """Ticket (support lead): "We're getting more 'payment failed' chats this week. Is something broken in the apps?"
    The overview must answer for every project, list the apps' real failure events, and not count non-failures."""
    out = call(mixpanel_failures_overview, days=7)
    projects = {p["project"]: p for p in out["projects"]}
    assert set(projects) >= {"zim_app", "sbb_app", "zim_b2b", "softbank_webapp", "akwaabasim"}, list(projects)
    assert not [p for p in projects.values() if "error" in p], [p for p in projects.values() if "error" in p]
    lines = []
    for name in APPS:
        rows = projects[name]["failures"]
        events = {r["event"] for r in rows}
        assert "Purchase Failed" in events and "User Registration Failed" in events, (name, events)
        assert not events & {"Invite to Login Declined", "plan_cancellation_feedback_submitted"}, events
        assert all(r["count"] or r["previous"] for r in rows)  # dead event names are dropped
        assert [r["spike"] for r in rows] == sorted((r["spike"] for r in rows), reverse=True)  # spikes first
        assert "/app/lexicon" in projects[name]["link"]
        failed = next(r for r in rows if r["event"] == "Purchase Failed")
        assert failed["count"] > 0, f"{name}: no Purchase Failed in 7 days (tracking broken, or fixed?)"
        lines.append(f"{name}: " + ", ".join(f"{r['event']} {r['count']} ({r['change']}{', SPIKE' if r['spike'] else ''})"
                                             for r in rows) + f" {projects[name]['link']}")
    # the web dashboards have no failure events (B2B tracks journeys only; Akwaaba sends nothing yet)
    assert projects["zim_b2b"]["failures"] == "no failure events tracked", projects["zim_b2b"]
    assert projects["akwaabasim"]["failures"] == "no failure events tracked", projects["akwaabasim"]
    assert projects["zim_b2b"]["time_zone"] == "US/Pacific"
    show("mixpanel_failures_overview: is anything failing in the apps?", lines + [
        f"zim_b2b / softbank_webapp / akwaabasim: {projects['zim_b2b']['failures']} / "
        f"{projects['softbank_webapp'].get('failures')} / {projects['akwaabasim']['failures']}"])
