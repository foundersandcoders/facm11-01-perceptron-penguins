# Integration: mixpanel_event_counts against real Mixpanel (read-only): SBB iPhone Apple Pay failures, ZIM app verification failures after 4.3.1.
# "Bug still present" checks found by research on 30 Nov 2026: a failure can mean it was fixed or aged out of the window.
from app.core.langgraph.tools.mixpanel_tool import mixpanel_event_counts
from tests.zim.integration.conftest import call, show

DAYS = 30


def top(out: dict) -> dict:
    return out["breakdown"]["top"][0]


def share(out: dict, value: str) -> float:
    rows = out["breakdown"]["top"]
    return sum(r["count"] for r in rows if r["value"] == value) / max(sum(r["count"] for r in rows), 1)


def test_sbb_iphone_apple_pay_failures():
    """Ticket (SBB): "Since the last update, Apple Pay keeps failing on my iPhone when I buy a plan."
    Research: SBB Purchase Failed rose from ~23 to ~60 a week from mid-November; all of the rise is iOS + Apple Pay
    (iOS failures == Apple Pay failures), mostly app 2.1.9; Android stayed flat."""
    by_platform = call(mixpanel_event_counts, project="sbb_app", event="Purchase Failed", days=DAYS, breakdown="Platform")
    by_payment = call(mixpanel_event_counts, project="sbb_app", event="Purchase Failed", days=DAYS,
                      breakdown="payment_method")
    by_version = call(mixpanel_event_counts, project="sbb_app", event="Purchase Failed", days=DAYS,
                      breakdown="App Version")
    assert by_platform["environment"] == "production only" and by_platform["total"] > 50, by_platform["total"]
    assert top(by_platform)["value"] == "iOS", f"iOS no longer the top platform for SBB failures (fixed?): {by_platform['breakdown']}"
    assert top(by_payment)["value"] == "apple_pay", f"Apple Pay no longer the top failing method (fixed?): {by_payment['breakdown']}"
    assert share(by_payment, "apple_pay") > 0.4, by_payment["breakdown"]
    assert top(by_version)["value"].startswith("2.1."), by_version["breakdown"]
    ios, apple = (next(r for r in o["breakdown"]["top"] if r["value"] == v) for o, v in
                  ((by_platform, "iOS"), (by_payment, "apple_pay")))
    assert abs(ios["count"] - apple["count"]) <= max(5, ios["count"] // 10), (ios, apple)  # iOS failures are Apple Pay
    assert set(by_platform["per_day"]) and max(by_platform["per_day"].values()) == by_platform["peak"]["count"]
    show("mixpanel_event_counts: SBB iPhone Apple Pay failures", [
        f"SBB Purchase Failed {DAYS}d: {by_platform['total']} ({by_platform['change']} vs previous), peak "
        f"{by_platform['peak']['when']} ({by_platform['peak']['count']}) {by_platform['link']}",
        "by platform: " + ", ".join(f"{r['value']} {r['count']}" for r in by_platform["breakdown"]["top"]),
        "by payment method: " + ", ".join(f"{r['value']} {r['count']}" for r in by_payment["breakdown"]["top"]),
        "by app version: " + ", ".join(f"{r['value']} {r['count']}" for r in by_version["breakdown"]["top"][:4])])


def test_zim_app_verification_failures_after_4_3_1():
    """Ticket (ZIM app): "I updated the app and now it says my verification code is wrong."
    Research: User Verification Failed jumped in the week of 16 Nov, mostly iOS, as 4.3.1 rolled out."""
    by_version = call(mixpanel_event_counts, project="zim_app", event="User Verification Failed", days=DAYS,
                      breakdown="$app_version_string")
    by_platform = call(mixpanel_event_counts, project="zim_app", event="User Verification Failed", days=DAYS,
                       breakdown="Platform")
    assert by_version["total"] > 10, by_version["total"]
    assert top(by_version)["value"].startswith("4.3"), f"failures no longer on 4.3.x (fixed?): {by_version['breakdown']}"
    assert top(by_platform)["value"] == "iOS", f"iOS no longer the top platform (fixed?): {by_platform['breakdown']}"
    assert "Europe/London" in by_version["note"]
    show("mixpanel_event_counts: ZIM app verification failures", [
        f"ZIM User Verification Failed {DAYS}d: {by_version['total']} ({by_version['change']} vs previous) {by_version['link']}",
        "by app version: " + ", ".join(f"{r['value']} {r['count']}" for r in by_version["breakdown"]["top"]),
        "by platform: " + ", ".join(f"{r['value']} {r['count']}" for r in by_platform["breakdown"]["top"])])
