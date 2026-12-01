# Integration: mixpanel_events against real Mixpanel (read-only), for "Which events can we check for checkout problems in each app?".
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_events
from tests.zim.integration.conftest import call, show

CHECKOUT = {"Plan Selected", "Purchase", "Purchase Completed", "Purchase Failed", "Purchase Canceled"}


def test_checkout_events_per_app():
    """Ticket (developer): "Before we dig into the payment complaints: what does each app actually track at checkout?"
    The apps track the full checkout, the B2B dashboard has no failure events, promo codes stay hidden, Akwaaba is empty."""
    sbb = call(mixpanel_events, project="sbb_app", days=30)
    zim = call(mixpanel_events, project="zim_app", days=30)
    b2b = call(mixpanel_events, project="zim_b2b", days=30)
    akwaaba = call(mixpanel_events, project="akwaabasim", days=30)
    for out in (sbb, zim):
        names = {r["event"]: r for r in out["events"]}
        assert CHECKOUT <= set(names), (out["project"], CHECKOUT - set(names))
        flags = [r["failure"] for r in out["events"]]
        assert flags == sorted(flags, reverse=True), "failure events must come first"
        assert names["Purchase Completed"]["count"] > names["Purchase Failed"]["count"] > 0
        assert "every environment" in out["note"] and "/app/lexicon" in out["link"]
    promo = [r for r in zim["events"] if r["event"].startswith("DISCOUNT_PURCHASE")]
    assert promo == [] or (len(promo) == 1 and promo[0]["event"] == "DISCOUNT_PURCHASE_<code>"), promo
    assert "DISCOUNT_PURCHASE_" not in json.dumps(zim).replace("DISCOUNT_PURCHASE_<code>", "")  # no code leaks
    assert not any(r["failure"] for r in b2b["events"]), [r for r in b2b["events"] if r["failure"]]
    assert {"Login", "Purchase Plan"} <= {r["event"] for r in b2b["events"]}
    assert akwaaba["events"] == [], akwaaba
    rate = lambda out: {r["event"]: r["count"] for r in out["events"]}
    s, z = rate(sbb), rate(zim)
    show("mixpanel_events: what each app tracks at checkout", [
        f"sbb_app: {len(sbb['events'])} events; Plan Selected {s['Plan Selected']} → Purchase Completed "
        f"{s['Purchase Completed']}, Failed {s['Purchase Failed']}, Canceled {s['Purchase Canceled']} {sbb['link']}",
        f"zim_app: {len(zim['events'])} events; Purchase Completed {z['Purchase Completed']}, Failed "
        f"{z['Purchase Failed']}, Canceled {z['Purchase Canceled']}; promo: {promo[0] if promo else 'none'} {zim['link']}",
        f"zim_b2b: {len(b2b['events'])} events, no failure events; akwaabasim: no events"])
