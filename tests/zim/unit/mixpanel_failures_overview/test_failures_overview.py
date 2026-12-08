# Unit tests for mixpanel_failures_overview: every project, failure events only, period split, spikes, per-project errors.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_failures_overview
from app.core.langgraph.tools.mixpanel_tool.mixpanel_failures_overview import failures_overview
from app.services import mixpanel as mp
from tests.zim.unit.mixpanel_fakes import body


def _days(p_name, days):
    """this-period and previous-period dates for a fake project, as the tool computes them."""
    p = mp.project(p_name)
    now_start, now_stop = mp.dates(p, days)
    prev_start, _ = mp.dates(p, days, offset_days=days)
    return now_start.isoformat(), now_stop.isoformat(), prev_start.isoformat()


def test_spike_flagged_and_sorted_first(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": ["Login", "Purchase Failed", "User Verification Failed",
                                                        "Purchase CompletedFailed / Cancelled"],
                            "/api/query/events": lambda params: body(answer)},
                           projects={"app_one": {"id": 111, "workspace": 11, "tz": "Europe/London", "env": "Environment"}})
    start, today, prev = _days("app_one", 7)
    answer = {"Purchase Failed": {prev: 3, start: 10, today: 12},
              "User Verification Failed": {prev: 30, today: 40},
              "Purchase CompletedFailed / Cancelled": {}}
    result = failures_overview(7)
    rows = result["projects"][0]["failures"]
    assert [r["event"] for r in rows] == ["Purchase Failed", "User Verification Failed"]  # dead event dropped
    assert rows[0] == {"event": "Purchase Failed", "count": 22, "previous": 3, "change": "+633%", "spike": True,
                       "peak_day": today}
    assert rows[1]["spike"] is False  # 40 vs 30 isn't double
    asked = json.loads([c for c in calls if c[1] == "/api/query/events"][0][2]["event"])
    assert "Login" not in asked and len(asked) == 3


def test_small_numbers_are_not_spikes(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["Purchase Failed"], "/api/query/events": lambda params: body(answer)},
                   projects={"app_one": {"id": 111, "tz": "Europe/London", "env": None}})
    start, today, prev = _days("app_one", 7)
    answer = {"Purchase Failed": {today: 4}}
    row = failures_overview(7)["projects"][0]["failures"][0]
    assert (row["change"], row["spike"]) == ("new", False)


def test_projects_without_failures_or_with_errors(mixpanel_setup):
    def names(params):
        if params["project_id"] == 222:
            raise mp.MixpanelError("Mixpanel refused (403 on /api/query/events/names)")
        return ["Login"]
    mixpanel_setup({"/api/query/events/names": names})
    projects = {p["project"]: p for p in failures_overview()["projects"]}
    assert projects["app_one"]["failures"] == "no failure events tracked"
    assert projects["app_four"]["error"].startswith("Mixpanel refused (403")
    assert projects["app_four"]["time_zone"] == "US/Pacific"


def test_tool_not_configured(mixpanel_setup):
    mixpanel_setup({}, projects={})
    assert mixpanel_failures_overview.invoke({}).startswith("Error: Mixpanel isn't configured")
