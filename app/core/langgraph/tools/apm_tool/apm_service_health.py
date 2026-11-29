# Tool: read-only prod health of each ZIM service from Kibana APM (throughput, latency, failure rate), now vs an earlier window, with Kibana links.
# If you change this file, update apm_tool-Overviewprompt.md (same folder) and tests/zim/unit/apm_service_health/.
import json
from datetime import timedelta

from langchain_core.tools import tool

from app.core.config import settings
from app.services import kibana_apm as apm

OFFSETS = {"1d": timedelta(days=1), "1w": timedelta(weeks=1)}
# Services whose real work is queue handlers / cron jobs, not HTTP: the services list only shows their HTTP traffic
# (mostly GET /health), so their background transactions are counted separately. Their failure rate is unreliable:
# these handlers don't record failures (zim-provider-connector even overwrites them with success).
BACKGROUND_TYPES = {"zim-provider-connector": "cli", "zim-timeseries": "custom"}


def _stats(start, end) -> dict[str, dict]:
    """serviceName -> its row from the services list, for the prod environment."""
    body = apm.get("services", {**apm.time_params(start, end), **apm.AGGREGATED, **apm.SERVICES_EXTRA})
    return {row.get("serviceName"): row for row in body.get("items", [])}


def _background(service: str, start, end) -> dict:
    """Queue-handler / cron traffic of one service: total per minute and how many handlers ran."""
    transaction_type = BACKGROUND_TYPES[service]
    try:
        body = apm.get("transaction_groups", {**apm.time_params(start, end), **apm.RAW_EVENTS,
                                              "transactionType": transaction_type, "latencyAggregationType": "avg"},
                       service=service)
    except apm.KibanaError as e:
        return {"type": transaction_type, "error": str(e)}
    groups = body.get("transactionGroups", [])
    return {"type": transaction_type, "throughput_per_min": round(sum(g.get("throughput") or 0 for g in groups), 2),
            "handlers": len(groups)}


def _row(row: dict | None) -> dict | None:
    if not row:
        return None
    latency = row.get("latency")
    rate = row.get("transactionErrorRate")
    return {
        "throughput_per_min": round(row["throughput"], 2) if row.get("throughput") is not None else None,
        "avg_latency_ms": round(latency / 1000, 1) if latency is not None else None,  # Kibana gives microseconds
        "failure_rate_pct": round(rate * 100, 2) if rate is not None else None,
    }


def service_health(minutes: int = 15, compare: str | None = "1d", end: str | None = None) -> dict:
    if compare and compare not in OFFSETS:
        raise apm.KibanaError(f"compare must be one of {', '.join(OFFSETS)} or empty")
    start, stop = apm.window(minutes, end)
    now = _stats(start, stop)
    before, compare_error = {}, None
    if compare:
        try:
            before = _stats(start - OFFSETS[compare], stop - OFFSETS[compare])
        except apm.KibanaError as e:
            compare_error = f"comparison window failed: {e}"  # still return the current window
    services = []
    for name in settings.kibana_apm_services:
        entry = {
            "service": name,
            "now": _row(now.get(name)) or "no prod data in this window",
            **({f"{compare}_earlier": compare_error or _row(before.get(name)) or "no prod data in that window"}
               if compare else {}),
        }
        if name in BACKGROUND_TYPES:
            entry["now_http_only"] = True  # "now" is HTTP traffic only (mostly health checks) for this service
            entry["background_now"] = _background(name, start, stop)
            if compare:
                entry[f"background_{compare}_earlier"] = _background(name, start - OFFSETS[compare], stop - OFFSETS[compare])
            entry["note"] = ("Real work is queue handlers/cron jobs (background_*): compare their throughput to spot a "
                             "stalled queue. Failure rate is unreliable here; check apm_errors for this service.")
        entry["link"] = apm.service_link(name, start, stop, compare)
        services.append(entry)
    return {"environment": settings.kibana_apm_environment, "from": apm.iso(start), "to": apm.iso(stop),
            "services": services}


@tool
def apm_service_health(minutes: int = 15, compare: str | None = "1d", end: str | None = None) -> str:
    """Prod health of each ZIM service (zim-api, zim-provider-connector, zim-timeseries) from Kibana APM, read-only:
    throughput per minute, average latency (ms) and failure rate (%) for the last `minutes` before `end` (ISO 8601 UTC,
    default now), next to the same window `compare` earlier ("1d" or "1w", empty for none). Use end = the incident time to
    see whether the backend was struggling then. For zim-provider-connector and zim-timeseries "now" is HTTP only; their
    queue handlers are in background_* (a big drop vs earlier means a stalled queue). Returns JSON with Kibana links."""
    try:
        return json.dumps(service_health(minutes, compare, end), indent=1)
    except (apm.KibanaNotConfiguredError, apm.KibanaError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
