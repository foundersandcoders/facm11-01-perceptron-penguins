# Unit tests for mixpanel_events (list_events + the @tool): failures first, promo codes shown one row each, empty projects, errors as text.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_events
from app.core.langgraph.tools.mixpanel_tool.mixpanel_events import list_events
from tests.zim.unit.mixpanel_fakes import body, series

NAMES = ["Login", "Purchase Failed", "DISCOUNT_PURCHASE_ALICE", "DISCOUNT_PURCHASE_ZIM5", "Purchase Canceled"]
COUNTS = body({"Login": series(d01=100, d02=50), "Purchase Failed": series(d01=3), "Purchase Canceled": series(d02=9),
               "DISCOUNT_PURCHASE_ALICE": series(d01=1), "DISCOUNT_PURCHASE_ZIM5": series(d01=4, d02=1)})


def test_failures_first_then_by_count(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": NAMES, "/api/query/events": COUNTS})
    rows = list_events("zim_app")["events"]
    assert [r["event"] for r in rows] == ["Purchase Canceled", "Purchase Failed", "Login", "DISCOUNT_PURCHASE_ZIM5",
                                          "DISCOUNT_PURCHASE_ALICE"]
    assert rows[0] == {"event": "Purchase Canceled", "count": 9, "failure": True}


def test_promo_codes_are_one_row_each_with_the_code(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": NAMES, "/api/query/events": COUNTS})
    rows = {r["event"]: r for r in list_events("zim_app")["events"]}
    assert rows["DISCOUNT_PURCHASE_ZIM5"] == {"event": "DISCOUNT_PURCHASE_ZIM5", "count": 5, "failure": False}
    assert rows["DISCOUNT_PURCHASE_ALICE"]["count"] == 1


def test_asks_for_every_name_in_one_counts_call(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": NAMES, "/api/query/events": COUNTS})
    result = list_events("zim_app", days=7)
    counts_call = [c for c in calls if c[1] == "/api/query/events"]
    assert len(counts_call) == 1
    assert json.loads(counts_call[0][2]["event"]) == NAMES and counts_call[0][2]["unit"] == "day"
    assert result["link"].endswith("/project/111/view/11/app/lexicon") and "every environment" in result["note"]


def test_many_names_are_split_into_chunks_of_50(mixpanel_setup):
    names = [f"Event {i}" for i in range(120)]
    calls = mixpanel_setup({"/api/query/events/names": names, "/api/query/events": body({})})
    list_events("zim_app")
    assert [len(json.loads(c[2]["event"])) for c in calls if c[1] == "/api/query/events"] == [50, 50, 20]


def test_days_clamped(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["Login"], "/api/query/events": body({})})
    result = list_events("zim_app", days=1000)
    from datetime import date
    assert (date.fromisoformat(result["to"]) - date.fromisoformat(result["from"])).days == 89


def test_project_with_no_events(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": []})
    assert list_events("softbank_webapp") == {"project": "softbank_webapp", "events": [],
                                              "note": "no events in the last 31 days"}
    assert len(calls) == 1


def test_tool_returns_json_or_error_text(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["Login"], "/api/query/events": body({"Login": series(d01=1)})})
    assert json.loads(mixpanel_events.invoke({"project": "zim_app"}))["events"][0]["event"] == "Login"
    assert mixpanel_events.invoke({"project": "nope"}).startswith("Error: unknown project")


def test_tool_not_configured(mixpanel_setup):
    mixpanel_setup({}, secret="")
    assert mixpanel_events.invoke({"project": "zim_app"}).startswith("Error: Mixpanel isn't configured")
