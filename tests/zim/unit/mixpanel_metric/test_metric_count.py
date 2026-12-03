# Unit tests for mixpanel_metric: sums each app's count, adds up promo-code events without listing codes, filters on
# catalogue properties, keeps going when one app fails, and logs (not shows) its confidence.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_metric
from app.core.langgraph.tools.mixpanel_tool.mixpanel_metric import metric_count
from tests.zim.unit.mixpanel_fakes import body, series


def _by_project(counts: dict):
    """A segmentation answer per project id: {111: 18, 222: 3}."""
    return lambda params: body({params["event"]: series(d01=counts[params["project_id"]])})


def test_sums_every_app_with_a_link_each(mixpanel_setup, metric_catalogue, logged):
    calls = mixpanel_setup({"/api/query/segmentation": _by_project({111: 18, 222: 3})})
    r = metric_count("plans_purchased", "yesterday")
    assert r["total"] == 21 and r["name"] == "Plans purchased" and r["also"] == "Add new Stripe subscriptions."
    assert [(x["app"], x["count"]) for x in r["parts"]] == [("ZIM App", 18), ("ZIM Business dashboard", 3)]
    assert r["how"] == "ZIM App Purchase Completed 18 + ZIM Business dashboard Purchase Completed 3 = 21"
    assert all(x["link"].endswith("/app/insights") for x in r["parts"])
    assert r["parts"][0]["what_it_means"] == "A plan was purchased in the app."
    assert all('properties["' in c[2]["where"] for c in calls)  # production filter on every count
    assert r["parts"][1]["time_zone"] == "US/Pacific"


def test_promo_codes_are_summed_never_listed(mixpanel_setup, metric_catalogue, logged):
    mixpanel_setup({
        "/api/query/events/names": ["DISCOUNT_PURCHASE_ALICE", "DISCOUNT_PURCHASE_SUMMER", "Login"],
        "/api/query/events": body({"DISCOUNT_PURCHASE_ALICE": series(d01=2), "DISCOUNT_PURCHASE_SUMMER": series(d01=5)}),
        "/api/query/segmentation": lambda params: body({"Purchase Completed": series(d01=4)}),
    })
    r = metric_count("discounts_used", "today")
    out = json.dumps(r)
    assert "ALICE" not in out and "SUMMER" not in out
    assert r["parts"][0]["counted"] == "DISCOUNT_PURCHASE_<code>" and r["parts"][0]["count"] == 7
    assert r["parts"][1]["counted"] == "Purchase Completed (discounted = true)"
    assert r["total"] == 11


def test_property_filter_is_added_to_the_production_filter(mixpanel_setup, metric_catalogue, logged):
    calls = mixpanel_setup({"/api/query/events/names": [], "/api/query/segmentation": lambda params: body({})})
    metric_count("discounts_used")
    where = calls[-1][2]["where"]
    assert 'properties["discounted"] == true' in where and 'properties["Environment"] != "local"' in where


def test_an_app_that_fails_is_left_out_and_lowers_confidence(mixpanel_setup, metric_catalogue, logged):
    mixpanel_setup({"/api/query/events/names": [], "/api/query/segmentation": lambda params: body({})})
    r = metric_count("discounts_used", "yesterday")  # sbb_app isn't a configured project here
    assert r["not_counted"][0]["app"] == "SBB App" and "unknown project" in r["not_counted"][0]["why"]
    assert r["confidence"]["level"] == "medium" and any("SBB App" in why for why in r["confidence"]["reasons"])


def test_confidence_is_logged(mixpanel_setup, metric_catalogue, logged):
    mixpanel_setup({"/api/query/segmentation": _by_project({111: 1, 222: 1})})
    r = metric_count("plans_purchased", "today")
    assert len(logged) == 1
    message, level = logged[0]
    assert message.startswith("mixpanel_metric plans_purchased today = 2, confidence")
    assert "today is still in progress" in message and "A PROCESSING order also counts." in message
    assert r["confidence"]["score"] < 1


def test_errors_are_text(mixpanel_setup, metric_catalogue, logged):
    mixpanel_setup({})
    assert mixpanel_metric.invoke({"metric": "nope"}).startswith("Error: unknown metric 'nope'; use one of: plans_purchased")
    assert mixpanel_metric.invoke({"metric": "plans_purchased", "period": "decade"}).startswith("Error: period must be")
