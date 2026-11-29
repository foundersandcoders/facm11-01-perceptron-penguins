# Integration: apm_endpoints against real prod Kibana APM (read-only), for "The plans screen is slow, and the Bondio import is broken".
from app.core.langgraph.tools.apm_tool import apm_endpoints
from tests.zim.integration.conftest import call, show


def find(out: dict, name: str) -> dict | None:
    return next((e for e in out["endpoints"] if e["name"] == name), None)


def test_slow_plans_screen():
    """Ticket: "The plans screen takes forever, and after paying it sits on 'Activating your eSIM'." Slow, not failing."""
    busiest = call(apm_endpoints, service="zim-api", minutes=10080, sort="throughput")
    slowest = call(apm_endpoints, service="zim-api", minutes=10080, sort="latency")
    plans, validate = find(busiest, "GET /plans"), find(slowest, "GET /orders/validate/:orderID")
    assert plans and plans["p95_latency_ms"] > 2000, plans
    assert validate and 4000 < validate["p95_latency_ms"] < 15000, validate
    assert "/transactions/view?" in plans["link"] and "transactionName=GET%20%2Fplans" in plans["link"]
    assert [e["p95_latency_ms"] for e in slowest["endpoints"]] == sorted((e["p95_latency_ms"] for e in slowest["endpoints"]),
                                                                        reverse=True)
    show("apm_endpoints: slow screens", [
        f"GET /plans p95 {plans['p95_latency_ms']} ms at {plans['throughput_per_min']}/min {plans['link']}",
        f"GET /orders/validate p95 {validate['p95_latency_ms']} ms {validate['link']}"])


def test_bondio_cdr_import_failing():
    """Ticket (finance): "Bondio usage records are missing." The daily CDR cron (a cli transaction) fails every run."""
    jobs = call(apm_endpoints, service="zim-provider-connector", minutes=10080, sort="failure_rate", transaction_type="cli")
    cron = find(jobs, "bondio.fetchAndDispatchCDR")
    assert cron and cron["failure_rate_pct"] >= 90, f"CDR cron: {cron} (fixed?)"
    show("apm_endpoints: Bondio CDR import", [f"bondio.fetchAndDispatchCDR failing {cron['failure_rate_pct']}% {cron['link']}"])
