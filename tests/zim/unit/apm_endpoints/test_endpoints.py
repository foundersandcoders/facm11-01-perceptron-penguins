# apm_endpoints: transaction groups sorted worst first, p95 in ms, prod only, optional user filter, links.
import json
import sys

import app.core.langgraph.tools  # noqa: F401
from tests.zim.unit.apm_fakes import SUB

MODULE = sys.modules["app.core.langgraph.tools.apm_tool.apm_endpoints"]
PATH = "/internal/apm/services/zim-api/transactions/groups/main_statistics"
END = "2026-11-28T14:30:00Z"
BODY = {"transactionGroups": [
    {"name": "GET /v1/plans", "transactionType": "request", "latency": 200000, "errorRate": 0.0, "throughput": 50},
    {"name": "POST /v1/orders", "transactionType": "request", "latency": 900000, "errorRate": 0.12, "throughput": 5},
]}


def test_sorted_by_failure_rate(kibana_setup):
    calls = kibana_setup({PATH: BODY})
    out = MODULE.find_endpoints("zim-api", 60, "failure_rate", SUB, END)
    first = out["endpoints"][0]
    assert first == {"name": "POST /v1/orders", "p95_latency_ms": 900.0, "failure_rate_pct": 12.0,
                     "throughput_per_min": 5, "link": first["link"]}
    assert "transactionName=POST%20%2Fv1%2Forders" in first["link"] and "kuery=user.name" in first["link"]
    params = calls[0][1]
    assert params["environment"] == "production" and params["latencyAggregationType"] == "p95"
    assert params["kuery"] == f'user.name:"{SUB}"' and params["transactionType"] == "request"
    assert "probability" not in params  # Kibana rejects it here (excess key)
    assert params["documentType"] == "transactionEvent"  # no rolled-up endpoint metrics in ZIM's APM


def test_sorted_by_throughput(kibana_setup):
    kibana_setup({PATH: BODY})
    assert MODULE.find_endpoints("zim-api", 60, "throughput", None, END)["endpoints"][0]["name"] == "GET /v1/plans"


def test_rejects_bad_input(kibana_setup):
    kibana_setup({})
    assert "sort must be" in MODULE.apm_endpoints.invoke({"service": "zim-api", "sort": "fun"})
    assert "transaction_type" in MODULE.apm_endpoints.invoke({"service": "zim-api", "transaction_type": "x"})


def test_accepts_cli_for_provider_connector(kibana_setup):
    calls = kibana_setup({"/internal/apm/services/zim-provider-connector/transactions/groups/main_statistics": BODY})
    MODULE.find_endpoints("zim-provider-connector", 60, "latency", None, END, "cli")
    assert calls[0][1]["transactionType"] == "cli"
    assert "unknown APM service" in MODULE.apm_endpoints.invoke({"service": "nope"})


def test_sorted_by_latency_default_none_last(kibana_setup):
    kibana_setup({PATH: {"transactionGroups": [{"name": "a", "latency": None}, {"name": "b", "latency": 100},
                                               {"name": "c", "latency": 900000}]}})
    out = MODULE.find_endpoints("zim-api", 60, end=END)
    assert [e["p95_latency_ms"] for e in out["endpoints"]] == [900.0, 0.1, None]


def test_caps_endpoints(kibana_setup):
    kibana_setup({PATH: {"transactionGroups": [{"name": f"GET /{i}", "latency": i} for i in range(20)]}})
    out = MODULE.find_endpoints("zim-api", 60, end=END)
    assert len(out["endpoints"]) == MODULE.MAX_ENDPOINTS and out["more"] == 5


def test_missing_name_no_link_and_type_fallback(kibana_setup):
    calls = kibana_setup({"/internal/apm/services/zim-timeseries/transactions/groups/main_statistics":
                          {"transactionGroups": [{"latency": 1}, {"name": "q", "latency": 2}]}})
    out = MODULE.find_endpoints("zim-timeseries", 60, "latency", None, END, "custom")
    by_name = {e["name"]: e for e in out["endpoints"]}
    assert by_name[None]["link"] is None and "transactionType=custom" in by_name["q"]["link"]
    assert calls[0][1]["transactionType"] == "custom"


def test_user_sub_lowercased(kibana_setup):
    kibana_setup({PATH: {"transactionGroups": []}})
    assert MODULE.find_endpoints("zim-api", 60, "latency", SUB.upper(), END)["user_sub"] == SUB


def test_rejects_bad_user_sub(kibana_setup):
    kibana_setup({})
    assert "Cognito sub" in MODULE.apm_endpoints.invoke({"service": "zim-api", "user_sub": "a@b.com"})


def test_user_sub_only_for_zim_api(kibana_setup):
    calls = kibana_setup({})
    out = MODULE.apm_endpoints.invoke({"service": "zim-provider-connector", "user_sub": SUB})
    assert "only works for zim-api" in out and calls == []


def test_route_with_iccid_is_masked_and_unlinked(kibana_setup):
    kibana_setup({PATH: {"transactionGroups": [{"name": "GET /m2m/subscriptions/89852350426079149010", "latency": 1}]}})
    out = MODULE.find_endpoints("zim-api", 60, end=END)
    assert out["endpoints"][0]["link"] is None and "89852350426079149010" not in json.dumps(out)


def test_unconfigured(kibana_setup):
    kibana_setup({}, url="")
    assert MODULE.apm_endpoints.invoke({"service": "zim-api"}).startswith("Error: Kibana isn't configured")
