# Tool: read-only prod endpoints (transaction groups) of one ZIM service from Kibana APM, worst first by latency, failure rate or throughput; with Kibana links.
# If you change this file, update tests/zim/unit/apm_endpoints/.
import json

from langchain_core.tools import tool

from app.core.config import settings
from app.services import kibana_apm as apm

MAX_ENDPOINTS = 15
# Types seen in ZIM prod: zim-api request; zim-provider-connector cli (SQS handlers, crons) + request; zim-timeseries custom
# (SQS consumers) + request. messaging/scheduled are the agent defaults elsewhere.
TRANSACTION_TYPES = ("request", "cli", "custom", "messaging", "scheduled")
SORTS = {"latency": "latency", "failure_rate": "errorRate", "throughput": "throughput"}


def find_endpoints(service: str, minutes: int = 60, sort: str = "latency", user_sub: str | None = None,
                   end: str | None = None, transaction_type: str = "request") -> dict:
    apm.check_service(service)
    if sort not in SORTS:
        raise apm.KibanaError(f"sort must be one of {', '.join(SORTS)}")
    if transaction_type not in TRANSACTION_TYPES:
        raise apm.KibanaError(f"transaction_type must be one of {', '.join(TRANSACTION_TYPES)}")
    if user_sub and service != "zim-api":
        raise apm.KibanaError("user_sub only works for zim-api: the other services don't record users")
    kuery = apm.user_kuery(user_sub)
    start, stop = apm.window(minutes, end)
    body = apm.get("transaction_groups", {**apm.time_params(start, stop, kuery), **apm.RAW_EVENTS,
                                          "transactionType": transaction_type, "latencyAggregationType": "p95"},
                   service=service)
    groups = sorted(body.get("transactionGroups", []), key=lambda g: g.get(SORTS[sort]) or 0, reverse=True)
    return {
        "service": service,
        "environment": settings.kibana_apm_environment,
        "from": apm.iso(start), "to": apm.iso(stop),
        **({"user_sub": user_sub.lower()} if user_sub else {}),
        **({"retention": note} if (note := apm.retention_note(start)) else {}),
        "sorted_by": sort,
        "endpoints": [{
            "name": apm.mask_text(g.get("name")),
            "p95_latency_ms": round(g["latency"] / 1000, 1) if g.get("latency") is not None else None,
            "failure_rate_pct": round(g["errorRate"] * 100, 2) if g.get("errorRate") is not None else None,
            "throughput_per_min": round(g["throughput"], 2) if g.get("throughput") is not None else None,
            "link": apm.transaction_link(service, g["name"], g.get("transactionType") or transaction_type, start, stop,
                                         kuery) if g.get("name") else None,
        } for g in groups[:MAX_ENDPOINTS]],
        "more": max(len(groups) - MAX_ENDPOINTS, 0),
    }


@tool
def apm_endpoints(service: str, minutes: int = 60, sort: str = "latency", user_sub: str | None = None,
                  end: str | None = None, transaction_type: str = "request") -> str:
    """Prod endpoints of one ZIM service from Kibana APM (read-only), worst first: p95 latency (ms), failure rate (%) and
    throughput per minute, each with a Kibana link. service: zim-api, zim-provider-connector or zim-timeseries. sort:
    latency, failure_rate or throughput. Window: the last `minutes` before `end` (ISO 8601 UTC, default now). user_sub: a
    Cognito sub to see only that user's requests (zim-api only). transaction_type: request (HTTP, default); cli for
    zim-provider-connector's SQS handlers and cron jobs; custom for zim-timeseries' SQS consumers. Note: APM counts only
    5xx as failures (404s are "success"), and SQS handlers often don't record failures, so also check apm_errors."""
    try:
        return json.dumps(find_endpoints(service, minutes, sort, user_sub, end, transaction_type), indent=1)
    except (apm.KibanaNotConfiguredError, apm.KibanaError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
