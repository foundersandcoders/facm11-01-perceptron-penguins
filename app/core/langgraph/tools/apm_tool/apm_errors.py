# Tool: read-only prod error groups from Kibana APM for one or all ZIM services, or one user's failed requests (Cognito sub); masked, with Kibana links.
# If you change this file, update tests/zim/unit/apm_errors/.
import json

from langchain_core.tools import tool

from app.core.config import settings
from app.services import kibana_apm as apm

MAX_GROUPS = 15  # per service, most frequent first
USER_SERVICE = "zim-api"  # the only service that records the user (Cognito sub as user.name)
CODE = "http.response.status_code"
# (label, KQL, what it means for support), most serious first. A request with user.name passed JWT validation, so a 401
# there is zim-api's guard refusing the account, not an expired session.
STATUSES = (
    ("5xx", f"{CODE} >= 500", "server error: a bug or outage hit this user; open it with apm_error_detail"),
    ("401", f"{CODE} : 401", "refused by zim-api despite a valid login token: the account is blocked (e.g. marked fraudulent, "
                             "possibly after a card decline) or missing from zim-api's database; check Stripe declines"),
    ("403", f"{CODE} : 403", "forbidden: the user has no role for this route (check their Cognito groups / account role)"),
    ("other 4xx", f"{CODE} >= 400 and {CODE} < 500 and not {CODE} : (401 or 403 or 404)",
     "bad request (e.g. validation failed, old app version sending an unsupported field)"),
    ("404", f"{CODE} : 404", "not found: often normal (e.g. no notification token saved yet), rarely the cause"),
)
MEANINGS = {label: meaning for label, _, meaning in STATUSES}


def _groups(kuery: str, start, stop) -> list[dict]:
    """zim-api request groups (raw events) matching a KQL filter."""
    body = apm.get("transaction_groups", {**apm.time_params(start, stop, kuery), **apm.RAW_EVENTS,
                                          "transactionType": "request", "latencyAggregationType": "avg"},
                   service=USER_SERVICE)
    return body.get("transactionGroups", [])


def _count(group: dict, minutes: int) -> int:
    return round((group.get("throughput") or 0) * minutes)  # Kibana gives a per-minute rate: an estimate, not exact


def _user_failed_requests(user_sub: str, start, stop, minutes: int) -> list[dict]:
    """A user's failed requests per route and status (5xx, 401, 403, other 4xx, 404). zim-api puts the Cognito sub
    (user.name) on transactions only, never on error docs, so a user's errors are found through their requests. 4xx
    matters: a blocked user only gets 401s, which APM doesn't count as failures and which create no error group."""
    rows = []
    for label, status, _ in STATUSES:
        kuery = f"{apm.user_kuery(user_sub)} and {status}"
        try:
            groups = _groups(kuery, start, stop)
        except apm.KibanaError as e:
            if not rows and label == "5xx":
                raise
            rows.append({"status": label, "error": str(e)})  # keep the rows already found
            continue
        for g in groups:
            count = _count(g, minutes)
            if count and g.get("name"):
                rows.append({"route": apm.mask_text(g["name"]), "status": label, "count": count,
                             "link": apm.transaction_link(USER_SERVICE, g["name"], "request", start, stop, kuery)})
    order = [label for label, _, _ in STATUSES]
    return sorted(rows, key=lambda r: (order.index(r["status"]), -r.get("count", 0)))


def _user_activity(user_sub: str, start, stop, minutes: int) -> dict:
    """How much the user used the API at all, so "no failures" can be told apart from "didn't use the app"."""
    try:
        groups = _groups(apm.user_kuery(user_sub), start, stop)
    except apm.KibanaError as e:
        return {"error": str(e)}
    return {"requests": sum(_count(g, minutes) for g in groups), "routes": len(groups)}


def find_errors(service: str | None = None, minutes: int = 60, user_sub: str | None = None,
                end: str | None = None) -> dict:
    start, stop = apm.window(minutes, end)
    if user_sub:
        if service and service != USER_SERVICE:
            raise apm.KibanaError(f"user_sub only works for {USER_SERVICE}: the other services don't record users")
        apm.user_kuery(user_sub)  # validates the sub
        return {"environment": settings.kibana_apm_environment, "from": apm.iso(start), "to": apm.iso(stop),
                "service": USER_SERVICE, "user_sub": user_sub.lower(),
                "activity": _user_activity(user_sub, start, stop, minutes),
                "failed_requests": _user_failed_requests(user_sub, start, stop, minutes),
                "status_meanings": MEANINGS,
                "note": "activity = all of this user's API requests in the window (0 = they didn't use the app). "
                        "failed_requests = their failed requests per route and status; counts are estimates from Kibana's "
                        "per-minute rates. For the cause of a 5xx, find the matching group in apm_errors without user_sub "
                        "and open it with apm_error_detail.",
                **({"retention": note} if (note := apm.retention_note(start)) else {})}
    services = [apm.check_service(service)] if service else list(settings.kibana_apm_services)
    results = []
    for name in services:
        try:
            body = apm.get("error_groups", {**apm.time_params(start, stop), "sortField": "occurrences",
                                            "sortDirection": "desc"}, service=name)
        except apm.KibanaError as e:
            if service:
                raise
            results.append({"service": name, "error": str(e)})  # one service failing doesn't stop the others
            continue
        groups = sorted(body.get("errorGroups", []), key=lambda g: g.get("occurrences") or 0, reverse=True)
        results.append({
            "service": name,
            "error_groups": [{
                "group_id": g.get("groupId"),
                "type": g.get("type"),
                "message": apm.mask_text(g.get("name")),
                "culprit": apm.mask_text(g.get("culprit")),
                "handled": g.get("handled"),
                "occurrences": g.get("occurrences"),
                "last_seen": apm.ms_to_iso(g.get("lastSeen")),
                "link": apm.error_group_link(name, g["groupId"], start, stop) if g.get("groupId") else None,
            } for g in groups[:MAX_GROUPS]],
            "more": max(len(groups) - MAX_GROUPS, 0),
            "link": apm.errors_link(name, start, stop),
        })
    return {"environment": settings.kibana_apm_environment, "from": apm.iso(start), "to": apm.iso(stop),
            **({"retention": note} if (note := apm.retention_note(start)) else {}), "services": results}


@tool
def apm_errors(service: str | None = None, minutes: int = 60, user_sub: str | None = None, end: str | None = None) -> str:
    """Prod error groups from Kibana APM (read-only), most frequent first: type, masked message, culprit (where in the
    code), count, last seen, group_id and a Kibana link. service: zim-api, zim-provider-connector or zim-timeseries (empty
    = all). Window: the last `minutes` before `end` (ISO 8601 UTC, default now). With user_sub (a Cognito sub from
    cognito_lookup_user) it instead returns that user's zim-api activity (total requests) and failed requests per route
    and status (5xx, 401 = account blocked, 403 = no role, other 4xx, 404 = usually harmless), since errors themselves
    don't record the user. Use apm_error_detail with a group_id for the stack trace. APM keeps these events for about 5
    weeks: a `retention` field means the window reaches past that, so empty results there mean deleted, not quiet."""
    try:
        return json.dumps(find_errors(service, minutes, user_sub, end), indent=1)
    except (apm.KibanaNotConfiguredError, apm.KibanaError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
