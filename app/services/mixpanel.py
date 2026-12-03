# Shared read-only client for Mixpanel's Query API (EU), used by the mixpanel_* tools: allow-listed paths, prod events only, masked output, a cache and query budget (Mixpanel allows 60 queries an hour).
# If you change this file, update the tools in app/core/langgraph/tools/mixpanel_tool/. Unit tests: tests/zim/unit/mixpanel/ and the mixpanel_* folders; integration: tests/zim/integration/mixpanel_*/.
import json
import re
import time
from collections import deque
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from app.core.config import settings
from app.services.kibana_apm import mask_text

TIMEOUT = 30  # seconds per Mixpanel call (segmentation over 60 days can be slow)
BUDGET = 50  # queries per rolling hour this process may send; Mixpanel's limit is 60, so leave room for people
CACHE_SECONDS = 300  # same query within 5 minutes -> cached answer (doesn't count against the budget)
NAMES_CACHE_SECONDS = 3600  # the event list barely changes

# Every Query API path the tools may call, all GET reads. The service account is Consumer (read-only) as well; Consumer
# can't use the Engage (profiles) API, so a user is found by email through segmentation's user["$email"] filter.
PATHS = {
    "events_names": ("GET", "/api/query/events/names"),  # event names seen in the last 31 days
    "events": ("GET", "/api/query/events"),  # counts per day for a list of events (no property filter)
    "segmentation": ("GET", "/api/query/segmentation"),  # one event's counts, with a where filter and a breakdown
    "stream": ("GET", "/api/query/stream/query"),  # one user's events (activity feed; Mixpanel says "maintenance mode")
}

# Values of the environment property that mean "not production"; everything else (including unset) counts as prod.
NON_PROD = ("local", "development", "dev", "staging", "test")
# The only event properties the tools return or break down by: app context, never identity, location or free text.
SAFE_PROPERTIES = ("App Version", "$app_version_string", "Platform", "$os", "$os_version", "provider",
                   "payment_method", "plan_name", "purchase_type", "mp_country_code", "$model", "$browser")
# Failure events: failed/rejected/error..., and a cancelled purchase. Not "Invite to Login Declined" (a choice) or
# "plan_cancellation_feedback_submitted" (a survey).
FAILURE_RE = re.compile(r"fail|reject|error|denied|invalid|timeout|timed out|purchase cancel", re.I)
# Promo-code events: one event name per code, and some codes are people's first names, so never list them one by one.
PER_CODE_EVENT_RE = re.compile(r"^(DISCOUNT_PURCHASE)_.+", re.I)
EMAIL_INPUT_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\Z")
EVENT_INPUT_RE = re.compile(r'^[^"\\\n]{1,255}\Z')  # an event name: no quotes or backslashes (they'd end the filter)

_cache: dict[str, tuple[float, object]] = {}
_sent: deque[float] = deque()  # send times in the last hour, for the budget


class MixpanelNotConfiguredError(Exception):
    """Service account or projects missing: Mixpanel data is for ZIM staff only (the secret lives in 1Password)."""


class MixpanelError(Exception):
    """A Mixpanel call failed; the message is safe to show (no secret, no response body)."""


def check_configured() -> None:
    if not (settings.mixpanel_service_account_username and settings.mixpanel_service_account_secret):
        raise MixpanelNotConfiguredError(
            "Mixpanel isn't configured: set MIXPANEL_SERVICE_ACCOUNT_USERNAME/SECRET in 1Password (ZIM staff only)")
    if not settings.mixpanel_projects:
        raise MixpanelNotConfiguredError("Mixpanel isn't configured: set MIXPANEL_PROJECTS in 1Password")


def project_names() -> list[str]:
    return list(settings.mixpanel_projects)


def project(name: str) -> dict:
    """One configured project: {"id", "workspace", "tz", "env" (environment property name or None)}."""
    check_configured()
    key = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if key not in settings.mixpanel_projects:
        raise MixpanelError(f"unknown project {name!r}; use one of: {', '.join(project_names())}")
    p = settings.mixpanel_projects[key]
    return {"name": key, "id": int(p["id"]), "workspace": p.get("workspace"), "tz": p.get("tz", "Europe/London"),
            "env": p.get("env")}


def prod_where(p: dict) -> str | None:
    """Segmentation filter that drops local/dev events, or None when the project has no environment property."""
    if not p["env"]:
        return None
    prop = f'properties["{p["env"]}"]'
    return " and ".join(f'{prop} != "{value}"' for value in NON_PROD)


def check_event(event: str) -> str:
    if not EVENT_INPUT_RE.match(event or ""):
        raise MixpanelError("event must be an event name from mixpanel_events (no quotes)")
    return event


def check_property(prop: str | None) -> str | None:
    if prop is None or prop == "":
        return None
    if prop not in SAFE_PROPERTIES:
        raise MixpanelError(f"breakdown must be one of: {', '.join(SAFE_PROPERTIES)}")
    return prop


def check_email(email: str) -> str:
    email = (email or "").strip()
    if not EMAIL_INPUT_RE.match(email):
        raise MixpanelError("email doesn't look like an email address")
    return email


def dates(p: dict, days: int, offset_days: int = 0) -> tuple[date, date]:
    """The last `days` whole-or-partial days in the project's time zone (today included), shifted back by offset_days."""
    today = datetime.now(ZoneInfo(p["tz"])).date() - timedelta(days=offset_days)
    return today - timedelta(days=days - 1), today


PERIODS = ("today", "yesterday", "last_7_days", "last_30_days", "this_month")
PROPERTY_INPUT_RE = re.compile(r"^[A-Za-z0-9_$ ]{1,64}\Z")  # a catalogue property name used in a where filter


def period_dates(p: dict, period: str) -> tuple[date, date]:
    """First and last day of a named period in the project's time zone (today included)."""
    period = (period or "today").strip().lower().replace(" ", "_")
    today = datetime.now(ZoneInfo(p["tz"])).date()
    if period == "today":
        return today, today
    if period == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if period == "last_7_days":
        return today - timedelta(days=6), today
    if period == "last_30_days":
        return today - timedelta(days=29), today
    if period == "this_month":
        return today.replace(day=1), today
    raise MixpanelError(f"period must be one of: {', '.join(PERIODS)}")


def equals_where(prop: str, value) -> str:
    """A where filter `properties["prop"] == value` for a catalogue-defined property (never shown, only filtered on)."""
    if not PROPERTY_INPUT_RE.match(prop or ""):
        raise MixpanelError(f"bad property name in the catalogue: {prop!r}")
    if isinstance(value, bool):
        return f'properties["{prop}"] == {"true" if value else "false"}'
    if isinstance(value, (int, float)):
        return f'properties["{prop}"] == {value}'
    if not EVENT_INPUT_RE.match(str(value)):
        raise MixpanelError(f"bad filter value in the catalogue for {prop!r}")
    return f'properties["{prop}"] == "{value}"'


def count(p: dict, event: str, start: date, stop: date, where: str | None = None) -> int:
    """How many times one event fired in production between two days (inclusive): one segmentation query."""
    event = check_event(event)
    filters = " and ".join(f"({w})" for w in (prod_where(p), where) if w) or None
    body = call("segmentation", p, {"event": event, "type": "general", "unit": "day", "from_date": start.isoformat(),
                                    "to_date": stop.isoformat(), "where": filters})
    values = body.get("data", {}).get("values") or {}
    return sum(int(n or 0) for series in values.values() for n in series.values())


def segmentation_link(p: dict) -> str:
    """Where to see a count in Mixpanel (Insights; pick the event and dates there)."""
    return _ui(p, "insights")


def is_failure(event: str) -> bool:
    return bool(FAILURE_RE.search(event))


def group_label(name: str) -> str:
    """The name to show: per-code promo events become 'DISCOUNT_PURCHASE_<code>', everything else is masked."""
    m = PER_CODE_EVENT_RE.match(name)
    return f"{m.group(1)}_<code>" if m else mask_text(name)


def group_event_names(names: list[str]) -> dict[str, list[str]]:
    """Display name -> real event names, so the per-code promo events collapse into one row."""
    groups: dict[str, list[str]] = {}
    for name in names:
        groups.setdefault(group_label(name), []).append(name)
    return groups


def _auth() -> tuple[str, str]:
    return settings.mixpanel_service_account_username, settings.mixpanel_service_account_secret


def _http(method: str, path: str, params: dict):
    """The one network call. Tests replace this."""
    url = settings.mixpanel_api_host.rstrip("/") + path
    response = httpx.request(method, url, params=params, auth=_auth(), timeout=TIMEOUT)
    if response.status_code == 401:
        raise MixpanelError("Mixpanel login refused (401): check MIXPANEL_SERVICE_ACCOUNT_USERNAME/SECRET in 1Password "
                            "(the service account may have expired)")
    if response.status_code == 403:
        raise MixpanelError(f"Mixpanel refused (403 on {path}): the service account has no access to this project or call")
    if response.status_code == 429:
        raise MixpanelError("Mixpanel rate limit hit (429: 60 queries an hour per project); try again later")
    if response.status_code == 400:
        raise MixpanelError(f"Mixpanel rejected the query (400 on {path}): {mask_text(_error_text(response))}")
    if response.status_code >= 400:
        raise MixpanelError(f"Mixpanel returned {response.status_code} on {path}")
    return response.json()


def _error_text(response) -> str:
    try:
        return str(response.json().get("error", ""))[:200]
    except ValueError:
        return ""


def _spend_budget() -> None:
    now = time.monotonic()
    while _sent and now - _sent[0] > 3600:
        _sent.popleft()
    if len(_sent) >= BUDGET:
        raise MixpanelError(f"query budget used up ({BUDGET} Mixpanel queries in the last hour); try again later")
    _sent.append(now)


def call(name: str, p: dict, params: dict, cache_seconds: int = CACHE_SECONDS):
    """Call an allow-listed path for one project, from the cache when the same query ran recently."""
    check_configured()
    method, path = PATHS[name]
    params = {k: (json.dumps(v) if isinstance(v, list) else v) for k, v in params.items() if v is not None}
    params["project_id"] = p["id"]
    key = json.dumps([name, params], sort_keys=True)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < cache_seconds:
        return hit[1]
    _spend_budget()
    try:
        body = _http(method, path, params)
    except httpx.TimeoutException:
        raise MixpanelError(f"Mixpanel timed out on {path}") from None
    except httpx.HTTPError as e:
        raise MixpanelError(f"couldn't reach Mixpanel ({type(e).__name__})") from None
    _cache[key] = (time.monotonic(), body)
    return body


def safe_props(properties: dict) -> dict:
    """Only the allow-listed app-context properties, masked."""
    return {k: mask_text(str(properties[k])) for k in SAFE_PROPERTIES if properties.get(k) not in (None, "")}


# Mixpanel links (need a ZIM Mixpanel login to open). Host is the UI host for the API host's region.

def _ui(p: dict, page: str) -> str:
    ws = f"/view/{p['workspace']}" if p.get("workspace") else ""
    return f"{settings.mixpanel_api_host.rstrip('/')}/project/{p['id']}{ws}/app/{page}"


def lexicon_link(p: dict) -> str:
    return _ui(p, "lexicon")


def profile_link(p: dict, distinct_id: str) -> str:
    return _ui(p, "profile#distinct_id=" + quote(distinct_id, safe=""))
