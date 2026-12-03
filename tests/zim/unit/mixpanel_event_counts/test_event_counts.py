# Unit tests for mixpanel_event_counts: prod filter, previous period, peak, breakdown by a safe property, input checks.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_event_counts
from app.core.langgraph.tools.mixpanel_tool.mixpanel_event_counts import event_counts
from tests.zim.unit.mixpanel_fakes import body, series


def _two_periods(now: dict, before: dict):
    """Answer the first segmentation call (this period) with `now` and the second (previous) with `before`."""
    answers = [body(now), body(before)]
    return lambda params: answers.pop(0)


def test_totals_change_and_peak(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": _two_periods(
        {"Purchase Failed": series(d10=2, d11=8, d12=1)}, {"Purchase Failed": series(d03=4, d04=1)})})
    r = event_counts("zim_app", "Purchase Failed", days=3)
    assert (r["total"], r["previous_period_total"], r["change"]) == (11, 5, "+120%")
    assert r["peak"] == {"when": "2026-11-11", "count": 8}
    assert r["per_day"] == {"2026-11-10": 2, "2026-11-11": 8, "2026-11-12": 1}
    assert r["environment"] == "production only"
    first = calls[0][2]
    assert first["event"] == "Purchase Failed" and first["unit"] == "day" and "on" not in first
    assert 'properties["Environment"] != "local"' in first["where"]


def test_breakdown_by_app_version(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": _two_periods(
        {"2.1.9": series(d10=10), "2.1.8": series(d10=2), "undefined": series(d10=1)}, {"2.1.9": series(d03=2)})})
    r = event_counts("zim_app", "Purchase Failed", breakdown="App Version")
    assert calls[0][2]["on"] == 'properties["App Version"]'
    top = r["breakdown"]["top"]
    assert r["breakdown"]["property"] == "App Version"
    assert top[0] == {"value": "2.1.9", "count": 10, "previous": 2, "change": "+400%"}
    assert top[1]["change"] == "new" and r["total"] == 13


def test_hourly_and_no_day_cap(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": lambda params: body({})})
    r = event_counts("zim_app", "Login", days=400, unit="hour")
    assert calls[0][2]["unit"] == "hour" and calls[1][2]["unit"] == "day"
    from datetime import date
    assert (date.fromisoformat(r["to"]) - date.fromisoformat(r["from"])).days == 399
    assert r["per_hour"] == {} and r["peak"] is None


def test_any_period_and_the_one_before(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": lambda params: body({})})
    r = event_counts("zim_app", "Login", period="Q1 2026", unit="month")
    assert (r["from"], r["to"]) == ("2026-01-01", "2026-03-31")
    assert (calls[1][2]["from_date"], calls[1][2]["to_date"]) == ("2025-10-03", "2025-12-31")  # the 90 days before


def test_no_events_hints_at_the_name(mixpanel_setup):
    mixpanel_setup({"/api/query/segmentation": lambda params: body({})})
    r = event_counts("zim_app", "Purchse Failed")
    assert r["total"] == 0 and "check the exact name with mixpanel_events" in r["note"]


def test_project_without_environment_property(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": lambda params: body({})})
    r = event_counts("softbank_webapp", "Plan Selected")
    assert "where" not in calls[0][2] and r["environment"].startswith("no environment property")


def test_b2b_is_labelled_pacific(mixpanel_setup):
    mixpanel_setup({"/api/query/segmentation": lambda params: body({})})
    assert "US/Pacific" in event_counts("zim_b2b", "Login")["note"]


def test_bad_inputs_are_errors_without_a_call(mixpanel_setup):
    calls = mixpanel_setup({})
    assert mixpanel_event_counts.invoke({"project": "zim_app", "event": "Login", "breakdown": 'x"]'}).startswith(
        "Error: breakdown must be a property name")
    assert mixpanel_event_counts.invoke({"project": "zim_app", "event": "Login", "unit": "year"}) == \
        'Error: unit must be "day", "week", "month" or "hour"'
    assert mixpanel_event_counts.invoke({"project": "zim_app", "event": "Login", "period": "decade"}).startswith(
        "Error: couldn't understand the period")
    assert mixpanel_event_counts.invoke({"project": "zim_app", "event": 'x" or 1==1'}).startswith("Error: event must")
    assert calls == []


def test_tool_returns_json(mixpanel_setup):
    mixpanel_setup({"/api/query/segmentation": lambda params: body({"Login": series(d01=1)})})
    assert json.loads(mixpanel_event_counts.invoke({"project": "zim_app", "event": "Login"}))["total"] == 1
