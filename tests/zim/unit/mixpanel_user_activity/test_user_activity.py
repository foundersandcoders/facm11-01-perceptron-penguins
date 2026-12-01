# Unit tests for mixpanel_user_activity: find by email via segmentation, timeline with safe properties only, never identity.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_user_activity
from app.core.langgraph.tools.mixpanel_tool.mixpanel_user_activity import user_activity
from tests.zim.unit.mixpanel_fakes import DISTINCT_ID, EMAIL, body, series

APP = {"zim_app": {"id": 111, "workspace": 11, "tz": "Europe/London", "env": "Environment"}}
EVENTS = [
    {"event": "Plan Selected", "properties": {"time": 1764500000, "App Version": "4.3.1", "Platform": "iOS",
                                              "$email": EMAIL, "$city": "Leeds", "$distinct_id": DISTINCT_ID}},
    {"event": "Purchase Failed", "properties": {"time": 1764500100.0, "App Version": "4.3.1", "provider": "bondio",
                                                "payment_method": "card", "discount_code": "ALICE", "$name": "Someone"}},
    {"event": "DISCOUNT_PURCHASE_ALICE", "properties": {"time": 1764400000}},
]


def _found(params):
    return body({DISTINCT_ID: series(d01=3), "undefined": series(d01=2), "01OTHERIDWITHNOEVENTS00000": {}})


def test_finds_the_user_by_email_with_segmentation(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": ["Login", "App Session Started"],
                            "/api/query/segmentation": _found, "/api/query/stream/query": {"results": {"events": []}}},
                           projects=APP)
    user_activity("A@B.com")
    seg = [c[2] for c in calls if c[1] == "/api/query/segmentation"][0]
    assert seg["event"] == "App Session Started"  # preferred lookup event
    assert seg["where"] == 'user["$email"] == "A@B.com" or user["$email"] == "a@b.com"'
    assert seg["on"] == 'properties["$distinct_id"]'
    stream = [c[2] for c in calls if c[1] == "/api/query/stream/query"]
    assert [json.loads(s["distinct_ids"]) for s in stream] == [[DISTINCT_ID]]  # "undefined" and empty ids skipped


def test_timeline_newest_first_safe_fields_only(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["Login"], "/api/query/segmentation": _found,
                    "/api/query/stream/query": {"status": "ok", "results": {"events": EVENTS}}}, projects=APP)
    result = user_activity(EMAIL, days=30)
    profile = result["profiles"][0]
    assert result["profiles_found"] == 1 and profile["project"] == "zim_app"
    assert [e["event"] for e in profile["timeline"]] == ["Purchase Failed", "Plan Selected", "DISCOUNT_PURCHASE_<code>"]
    assert profile["timeline"][0] == {"time": "2025-11-30 10:55:00", "event": "Purchase Failed", "failure": True,
                                      "App Version": "4.3.1", "provider": "bondio", "payment_method": "card"}
    assert profile["failures_in_window"] == 1 and profile["events_in_window"] == 3
    assert profile["last_event"] == "2025-11-30 10:55:00"
    text = json.dumps({k: v for k, v in result.items()} | {"profiles": [{k: v for k, v in profile.items() if k != "link"}]})
    for secret in (EMAIL, "Leeds", "ALICE", "Someone", DISTINCT_ID):
        assert secret not in text, secret
    assert profile["link"].endswith(f"/app/profile#distinct_id={DISTINCT_ID}")


def test_timeline_capped(mixpanel_setup):
    many = [{"event": "Login", "properties": {"time": i}} for i in range(150)]
    mixpanel_setup({"/api/query/events/names": ["Login"], "/api/query/segmentation": _found,
                    "/api/query/stream/query": {"results": {"events": many}}}, projects=APP)
    profile = user_activity(EMAIL)["profiles"][0]
    assert len(profile["timeline"]) == 100 and profile["truncated"] is True and profile["events_in_window"] == 150


def test_no_user_found(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["Login"], "/api/query/segmentation": body({})}, projects=APP)
    result = user_activity(EMAIL)
    assert result["profiles_found"] == 0 and "guests aren't identified" in result["note"]


def test_empty_project_is_skipped_without_a_lookup(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": []}, projects=APP)
    assert user_activity(EMAIL)["profiles_found"] == 0
    assert [c[1] for c in calls] == ["/api/query/events/names"]


def test_one_project_only_and_errors_per_project(mixpanel_setup):
    from app.services import mixpanel as mp

    def names(params):
        if params["project_id"] == 222:
            raise mp.MixpanelError("Mixpanel rate limit hit (429)")
        return ["Login"]
    calls = mixpanel_setup({"/api/query/events/names": names, "/api/query/segmentation": body({})})
    result = user_activity(EMAIL)
    assert result["errors"] == [{"project": "zim_b2b", "error": "Mixpanel rate limit hit (429)"}]
    calls.clear()
    mp._cache.clear()
    user_activity(EMAIL, project="softbank_webapp")
    assert {c[2]["project_id"] for c in calls} == {333}


def test_tool_rejects_a_bad_email_without_a_call(mixpanel_setup):
    calls = mixpanel_setup({}, projects=APP)
    assert mixpanel_user_activity.invoke({"email": 'x" or 1==1'}) == "Error: email doesn't look like an email address"
    assert calls == []
