# Integration: mixpanel_top_inviters against real Mixpanel (read-only). Names and emails are real here, so the report only
# records counts, never who.
from app.core.langgraph.tools.mixpanel_tool import mixpanel_top_inviters
from tests.zim.integration.conftest import call, show


def test_top_inviter_last_30_days():
    """CEO: "Who is our top inviter for Invite a Friend?" The top inviters are ranked, and each is matched to a person."""
    r = call(mixpanel_top_inviters, period="last_30_days", limit=3)
    assert not r["not_counted"], r["not_counted"]
    ranks = r["top_inviters"]
    assert [x["rank"] for x in ranks] == list(range(1, len(ranks) + 1))
    assert all(a["friends_joined"] >= b["friends_joined"] for a, b in zip(ranks, ranks[1:]))
    assert all(x["inviter_name"] or x["inviter_email"] for x in ranks[:1]), "top inviter not matched to a profile"
    show("mixpanel_top_inviters: last 30 days", [
        f"{r['friends_joined_in_total']} friends joined; top {len(ranks)} brought "
        f"{[x['friends_joined'] for x in ranks]}", f"confidence (logged): {r['confidence']['score']}"])
