# Unit tests for mixpanel_query: any read report on one project, the production filter added, any period, errors as text.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_query
from app.core.langgraph.tools.mixpanel_tool.mixpanel_query import run_query
from tests.zim.unit.mixpanel_fakes import body, series


def test_segmentation_with_a_breakdown_gets_the_production_filter_and_period(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/segmentation": lambda params: body({"GB": series(d01=3)})})
    r = run_query("app_one", "segmentation", {"event": "Purchase Completed", "on": 'properties["mp_country_code"]',
                                              "where": 'properties["plan_name"] == "Europe"'}, period="Q1 2026")
    params = calls[0][2]
    assert (params["from_date"], params["to_date"]) == ("2026-01-01", "2026-03-31")
    assert params["where"].startswith('(properties["Environment"] != "local"')
    assert params["where"].endswith('(properties["plan_name"] == "Europe")')
    assert r["result"]["data"]["values"] == {"GB": series(d01=3)} and r["app"] == "App One" and r["link"]


def test_saved_reports_and_funnels_are_allowed_without_a_filter(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/funnels/list": [{"funnel_id": 1, "name": "Checkout"}]})
    r = run_query("app_one", "funnels_list")
    assert r["result"] == [{"funnel_id": 1, "name": "Checkout"}] and "where" not in calls[0][2]


def test_big_results_are_cut(mixpanel_setup):
    mixpanel_setup({"/api/query/events/names": ["x" * 100] * 1000})
    r = run_query("app_one", "events_names")
    assert "truncated" in r and len(r["result"]) == 30_000


def test_errors_are_text_without_a_call(mixpanel_setup):
    calls = mixpanel_setup({})
    assert mixpanel_query.invoke({"project": "app_one", "report": "engage"}).startswith("Error: report must be one of")
    assert mixpanel_query.invoke({"project": "nope", "report": "segmentation"}).startswith("Error: unknown project")
    assert mixpanel_query.invoke({"project": "app_one", "report": "segmentation", "period": "decade"}).startswith(
        "Error: couldn't understand the period")
    assert calls == []


def test_tool_returns_json(mixpanel_setup):
    mixpanel_setup({"/api/query/retention": {"2026-01-01": {"counts": [5, 2]}}})
    out = json.loads(mixpanel_query.invoke({"project": "app_one", "report": "retention",
                                            "params": {"born_event": "User Verified"}, "period": "2026-01"}))
    assert out["result"] == {"2026-01-01": {"counts": [5, 2]}}
