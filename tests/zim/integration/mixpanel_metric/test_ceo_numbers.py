# Integration: mixpanel_metric against real Mixpanel and the local catalogue (read-only): the numbers leadership asks for.
import pytest

from app.core.langgraph.tools.mixpanel_tool import mixpanel_metric
from app.services import mixpanel_semantic as ms
from tests.zim.integration.conftest import call, show


@pytest.fixture(autouse=True)
def needs_catalogue():
    if not ms.CATALOGUE_PATH.exists():
        pytest.skip("no data/mixpanel-semantic.json on this machine (local-only, ZIM staff)")


def test_plans_and_discounts_last_7_days():
    """CEO: "How many plans did we sell this week, and how many used a discount?" Every app answers, the parts add up
    to the total, each part has a link, and promo codes are never listed."""
    plans = call(mixpanel_metric, metric="plans_purchased", period="last_7_days")
    discounts = call(mixpanel_metric, metric="discounts_used", period="last_7_days")
    for r in (plans, discounts):
        assert not r["not_counted"], r["not_counted"]
        assert r["total"] == sum(p["count"] for p in r["parts"]) and all(p["link"] for p in r["parts"])
    assert plans["total"] > 0
    assert "DISCOUNT_PURCHASE_<code>" in {p["counted"] for p in discounts["parts"]}
    show("mixpanel_metric: plans and discounts, last 7 days", [
        f"plans purchased: {plans['how']}", f"discounts used: {discounts['how']}",
        f"confidence (logged): plans {plans['confidence']['score']}, discounts {discounts['confidence']['score']}"])


def test_invite_a_friend_this_month():
    """CEO: "How many people joined through Invite a Friend this month?" """
    joined = call(mixpanel_metric, metric="invite_signups", period="this_month")
    assert not joined["not_counted"] and joined["total"] >= 0
    show("mixpanel_metric: invite a friend, this month", [f"joined: {joined['how']}"])
