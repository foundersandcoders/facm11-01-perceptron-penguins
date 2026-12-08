# apm_service_health: per-service stats now vs 1 day earlier, prod only, with overview links.
import json
import sys

import app.core.langgraph.tools  # noqa: F401
from app.services.kibana_apm import KibanaError
from tests.zim.unit.apm_fakes import KIBANA

MODULE = sys.modules["app.core.langgraph.tools.apm_tool.apm_service_health"]
END = "2026-11-28T14:30:00Z"


JOBS = {"zim-provider-connector": "/internal/apm/services/zim-provider-connector/transactions/groups/main_statistics",
        "zim-timeseries": "/internal/apm/services/zim-timeseries/transactions/groups/main_statistics"}


def setup(kibana_setup, services, jobs=None, **kw):
    """Fake Kibana for health: the services list plus the two services' queue-handler groups (empty by default)."""
    jobs = jobs or {}
    calls = kibana_setup({"/internal/apm/services": services,
                          **{path: jobs.get(name, {"transactionGroups": []}) for name, path in JOBS.items()}}, **kw)
    return calls


def services_calls(calls):
    return [c for c in calls if c[0] == "/internal/apm/services"]


def services_body(params):
    if params["start"].startswith("2026-11-28"):  # now
        return {"items": [{"serviceName": "zim-api", "latency": 123456, "throughput": 40.123, "transactionErrorRate": 0.0525},
                          {"serviceName": "other-service", "latency": 1, "throughput": 1, "transactionErrorRate": 0}]}
    return {"items": [{"serviceName": "zim-api", "latency": 50000, "throughput": 38, "transactionErrorRate": 0.001}]}


def test_now_vs_yesterday(kibana_setup):
    calls = setup(kibana_setup, services_body)
    out = MODULE.service_health(15, "1d", END)
    api, connector, _ = out["services"]
    assert api["now"] == {"throughput_per_min": 40.12, "avg_latency_ms": 123.5, "failure_rate_pct": 5.25}
    assert api["1d_earlier"]["avg_latency_ms"] == 50.0
    assert connector["now"] == "no prod data in this window"
    assert [s["service"] for s in out["services"]] == ["zim-api", "zim-provider-connector", "zim-timeseries"]
    assert api["link"].startswith(f"{KIBANA}/app/apm/services/zim-api/overview?")
    assert [c[1]["start"] for c in services_calls(calls)] == ["2026-11-28T14:15:00.000Z", "2026-11-27T14:15:00.000Z"]
    assert all(c[1]["environment"] == "production" for c in calls)


def test_no_compare(kibana_setup):
    calls = setup(kibana_setup, services_body)
    out = MODULE.service_health(15, None, END)
    assert len(services_calls(calls)) == 1 and "1d_earlier" not in out["services"][0]


def test_tool_returns_errors_as_text(kibana_setup):
    kibana_setup({}, url="")
    assert MODULE.apm_service_health.invoke({}).startswith("Error: Kibana isn't configured")
    setup(kibana_setup, services_body)
    assert MODULE.apm_service_health.invoke({"compare": "1y"}).startswith("Error: compare must be")
    assert json.loads(MODULE.apm_service_health.invoke({"end": END}))["environment"] == "production"


def test_compare_one_week(kibana_setup):
    calls = setup(kibana_setup, services_body)
    out = MODULE.service_health(15, "1w", END)
    assert services_calls(calls)[1][1]["start"] == "2026-11-21T14:15:00.000Z"
    assert "1w_earlier" in out["services"][0] and "offset=1w" in out["services"][0]["link"]


def test_empty_compare_means_none(kibana_setup):
    calls = setup(kibana_setup, services_body)
    out = MODULE.service_health(15, "", END)
    assert len(services_calls(calls)) == 1 and not any(k.endswith("_earlier") for k in out["services"][0])


def test_none_stats(kibana_setup):
    setup(kibana_setup, {"items": [{"serviceName": "zim-api"}]})
    out = MODULE.service_health(15, None, END)
    assert out["services"][0]["now"] == {"throughput_per_min": None, "avg_latency_ms": None, "failure_rate_pct": None}


def test_sends_aggregated_and_probability(kibana_setup):
    calls = setup(kibana_setup, services_body)
    MODULE.service_health(15, None, END)
    first = services_calls(calls)[0][1]
    assert first["documentType"] == "transactionMetric" and first["probability"] == "1" and first["environment"] == "production"


def test_comparison_failure_keeps_current_window(kibana_setup):
    def body(params):
        if params["start"].startswith("2026-11-28"):
            return services_body(params)
        raise KibanaError("Kibana timed out")
    setup(kibana_setup, body)
    api = MODULE.service_health(15, "1d", END)["services"][0]
    assert api["now"]["avg_latency_ms"] == 123.5 and api["1d_earlier"] == "comparison window failed: Kibana timed out"


def test_kibana_error_returned_as_text(kibana_setup):
    setup(kibana_setup, KibanaError("missing APM read permission (403)"))
    assert MODULE.apm_service_health.invoke({}) == "Error: missing APM read permission (403)"


def test_queue_handlers_reported_for_background_services(kibana_setup):
    def jobs(params):
        if params["start"].startswith("2026-11-28"):  # now
            return {"transactionGroups": [{"name": "handleConsumptionUpdate", "throughput": 20.5},
                                          {"name": "bondio.fetchAndDispatchCDR", "throughput": None}]}
        return {"transactionGroups": [{"name": "handleConsumptionUpdate", "throughput": 26}]}
    calls = setup(kibana_setup, services_body, jobs={"zim-provider-connector": jobs})
    out = {s["service"]: s for s in MODULE.service_health(15, "1d", END)["services"]}
    connector = out["zim-provider-connector"]
    assert connector["background_now"] == {"type": "cli", "throughput_per_min": 20.5, "handlers": 2}
    assert connector["background_1d_earlier"] == {"type": "cli", "throughput_per_min": 26, "handlers": 1}
    assert connector["now_http_only"] is True and "stalled queue" in connector["note"]
    assert out["zim-timeseries"]["background_now"] == {"type": "custom", "throughput_per_min": 0, "handlers": 0}
    assert "background_now" not in out["zim-api"]  # zim-api's real work is HTTP
    job_calls = [c[1] for c in calls if c[0] == JOBS["zim-provider-connector"]]
    assert job_calls[0]["transactionType"] == "cli" and job_calls[0]["documentType"] == "transactionEvent"


def test_queue_handler_failure_is_reported_not_raised(kibana_setup):
    setup(kibana_setup, services_body, jobs={"zim-timeseries": KibanaError("Kibana timed out")})
    ts = next(s for s in MODULE.service_health(15, None, END)["services"] if s["service"] == "zim-timeseries")
    assert ts["background_now"] == {"type": "custom", "error": "Kibana timed out"}
