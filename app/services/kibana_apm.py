# Shared read-only client for Kibana's internal APM API, used by the apm_* tools: GET-only allow-listed paths, prod environment forced, masked text, Kibana links.
# If you change this file, update tests/zim/unit/kibana_apm/ and the apm_* folders in tests/zim/unit/. The internal API isn't versioned for us: if Kibana is upgraded, re-check PATHS.
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx

from app.core.config import settings

TIMEOUT = 20  # seconds per Kibana call

# Every internal APM path the tools may call. GET only: the tools never send a write, and the key can't write either.
PATHS = {
    "environments": "/internal/apm/environments",
    "services": "/internal/apm/services",
    "error_groups": "/internal/apm/services/{service}/errors/groups/main_statistics",
    "error_samples": "/internal/apm/services/{service}/errors/{group_id}/samples",
    "error_sample": "/internal/apm/services/{service}/errors/{group_id}/error/{error_id}",
    "error_group_legacy": "/internal/apm/services/{service}/errors/{group_id}",  # Kibana < 8.9 (one call, latest sample)
    "transaction_groups": "/internal/apm/services/{service}/transactions/groups/main_statistics",
    "transaction_samples": "/internal/apm/services/{service}/transactions/traces/samples",  # ids of sample requests
    "transaction": "/internal/apm/transactions/{transaction_id}",  # one request (user, status); rejects traceId
}

# Query params newer Kibana (8.7+) requires on the aggregated endpoints: read rolled-up metrics, like the APM pages do.
AGGREGATED = {"documentType": "transactionMetric", "rollupInterval": "1m", "useDurationSummary": "true"}
# Endpoints (transaction groups): ZIM's APM has no rolled-up transaction metrics per endpoint (0 groups), so read raw events.
RAW_EVENTS = {"documentType": "transactionEvent", "rollupInterval": "none", "useDurationSummary": "false"}
# Only /internal/apm/services takes a sampling probability; the transaction groups endpoint rejects it as an excess key.
SERVICES_EXTRA = {"probability": "1"}

SUB_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")  # a Cognito sub
GROUP_ID_RE = re.compile(r"^[0-9a-fA-F]{6,64}\Z")  # \Z, not $: $ also matches before a final newline
ERROR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}\Z")

EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
# a credential after Bearer/ApiKey/Basic: 8+ chars with a digit or 2+ capitals (base64), so "basic validation failed",
# "bearer token expired" and "Basic Authentication" stay readable
BEARER_RE = re.compile(r"\b([Bb]earer|[Aa]pi[Kk]ey|[Bb]asic|BEARER|APIKEY|BASIC)(:?\s+)"
                       r"(?=[A-Za-z0-9._~+/=-]*\d|(?:[a-z0-9._~+/=-]*[A-Z]){2})[A-Za-z0-9._~+/=-]{8,}")
PHONE_RE = re.compile(r"\+\d[\d ]{8,}\d|\b0\d{10}\b")  # +44 7700 900123, 07700900123
SECRET_PREFIX_RE = re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]+|\bwhsec_[A-Za-z0-9]+")
# long token-like runs with both letters and digits (no dashes or slashes, so UUIDs, file paths and long names survive)
LONG_TOKEN_RE = re.compile(r"(?=[A-Za-z0-9+=_]*\d)(?=[A-Za-z0-9+=_]*[A-Za-z])[A-Za-z0-9+=_]{32,}")
# ICCIDs (SIM numbers, 19-20 digits starting 89) and IMSIs/other long numeric ids (12+ digits): keep the last 4
LONG_NUMBER_RE = re.compile(r"(?<![0-9])[0-9]{8,}([0-9]{4})(?![0-9])")
QUERY_RE = re.compile(r"(https?://[^\s?#\"']+|/[^\s?#\"']*)[?#][^\s\"']*")  # query strings and #fragments (tokens)


class KibanaNotConfiguredError(Exception):
    """KIBANA_URL / KIBANA_API_KEY missing: live APM data is for ZIM staff only (the key lives in .env or 1Password, never the repo)."""


class KibanaError(Exception):
    """A Kibana call failed; the message is safe to show (no key, no response body)."""


def mask_text(text: str | None) -> str | None:
    """Mask personal data and secrets in free text (error messages, URLs, code context): emails -> j***@domain,
    tokens/JWTs/keys -> [redacted], ICCIDs and other 12+ digit ids -> …1234 (last 4), query strings dropped."""
    if not text:
        return text
    text = re.sub(r"(?i)%40", "@", text)  # URL-encoded emails
    text = QUERY_RE.sub(r"\1?[query removed]", text)
    text = JWT_RE.sub("[redacted jwt]", text)
    text = BEARER_RE.sub(r"\1\2[redacted]", text)
    text = SECRET_PREFIX_RE.sub("[redacted key]", text)
    text = EMAIL_RE.sub(r"\1***@\2", text)
    text = LONG_TOKEN_RE.sub("[redacted]", text)
    text = LONG_NUMBER_RE.sub(r"…\1", text)
    return PHONE_RE.sub("[phone]", text)


def check_configured() -> None:
    has_login = settings.kibana_basic_user and settings.kibana_basic_password
    if not settings.kibana_url or not (settings.kibana_api_key or has_login):
        raise KibanaNotConfiguredError(
            "Kibana isn't configured (KIBANA_URL + KIBANA_API_KEY or KIBANA_BASIC_USER/PASSWORD). APM data is for ZIM "
            "staff only: add the fields to your .env (or your 1Password item, then start with ./run.sh).")


def _auth() -> tuple[dict, tuple[str, str] | None]:
    """(headers, basic auth). Our Kibana sits behind nginx basic auth, which uses the same Authorization header as an API
    key, so a basic login (when set) replaces the key. The GET-only PATHS allow-list keeps it read-only either way."""
    headers = {"x-elastic-internal-origin": "Kibana", "elastic-api-version": "1"}
    if settings.kibana_basic_user and settings.kibana_basic_password:
        return headers, (settings.kibana_basic_user, settings.kibana_basic_password)
    return {**headers, "Authorization": f"ApiKey {settings.kibana_api_key}"}, None


def check_service(service: str) -> str:
    """Only the configured prod services, so a prompt can't point the tools anywhere else."""
    if service not in settings.kibana_apm_services:
        raise KibanaError(f"unknown APM service '{service}'. Tracked: {', '.join(settings.kibana_apm_services)}")
    return service


def user_kuery(user_sub: str | None) -> str:
    """KQL filter for one user's requests. zim-api records the Cognito sub as user.name. Only a UUID is accepted, so the
    value can't inject KQL."""
    if not user_sub:
        return ""
    if not SUB_RE.match(user_sub):
        raise KibanaError("user_sub must be a Cognito sub (UUID); look the user up with cognito_lookup_user first")
    return f'user.name:"{user_sub.lower()}"'


def window(minutes: int, end: str | None = None) -> tuple[datetime, datetime]:
    """(start, end) in UTC. end is ISO 8601 (e.g. the incident time) or now."""
    if minutes < 1 or minutes > 60 * 24 * 14:
        raise KibanaError("minutes must be between 1 and 20160 (14 days)")
    if end:
        try:
            stop = datetime.fromisoformat(end.strip().upper().replace("Z", "+00:00"))
        except ValueError:
            raise KibanaError(f"end must be an ISO 8601 time like 2026-11-28T14:30:00Z, not '{end}'") from None
        stop = stop if stop.tzinfo else stop.replace(tzinfo=timezone.utc)
    else:
        stop = datetime.now(timezone.utc)
    stop = stop.astimezone(timezone.utc).replace(microsecond=0)
    return stop - timedelta(minutes=minutes), stop


# Kibana keeps APM request and error events (what per-user lookups, error groups and endpoints read) for about 5 weeks:
# on 4 Dec 2026 the oldest were from 28 Oct. Service summaries last longer. Before this, an empty result means "deleted".
RAW_RETENTION_DAYS = 35


def retention_note(start: datetime) -> str | None:
    """A plain warning when the window starts before APM's request/error retention, so an empty result isn't read as
    "no activity" or "a data gap". None when the whole window is still kept."""
    oldest = datetime.now(timezone.utc) - timedelta(days=RAW_RETENTION_DAYS)
    if start >= oldest:
        return None
    return (f"APM only keeps request and error events for about {RAW_RETENTION_DAYS} days (back to about "
            f"{oldest:%d %b %Y}). Anything before that has been deleted, so missing requests or errors there are not "
            f"evidence of anything: say \"APM no longer holds data before {oldest:%d %b %Y}\" under Couldn't check.")


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ms_to_iso(ms) -> str | None:
    """Kibana's epoch milliseconds as ISO UTC."""
    if ms is None:
        return None
    return iso(datetime.fromtimestamp(ms / 1000, tz=timezone.utc))


def time_params(start: datetime, end: datetime, kuery: str = "") -> dict:
    """The params every call gets: the time range, the prod environment (forced), and an optional KQL filter."""
    return {"start": iso(start), "end": iso(end), "environment": settings.kibana_apm_environment, "kuery": kuery}


def _http_get(path: str, params: dict) -> dict:
    """The one network call. Tests replace this."""
    headers, basic = _auth()
    response = httpx.get(settings.kibana_url.rstrip("/") + path, params=params, headers=headers, auth=basic,
                         timeout=TIMEOUT)
    if response.status_code == 401:
        raise KibanaError("Kibana login refused (401): check KIBANA_BASIC_USER/PASSWORD or KIBANA_API_KEY in .env or 1Password")
    if response.status_code == 403:
        raise KibanaError("missing APM read permission (403): the key needs feature_apm.read and read on the apm indices")
    if response.status_code in (400, 404):
        raise KibanaError(f"Kibana's internal APM API changed or rejected the request ({response.status_code} on {path}); "
                          "check the Kibana version and app/services/kibana_apm.py PATHS")
    if response.status_code >= 400:
        raise KibanaError(f"Kibana returned {response.status_code} on {path}")
    return response.json()


def get(name: str, params: dict, **path_params) -> dict:
    """GET an allow-listed internal APM path. Path parts are URL-encoded, so a value can't change the path."""
    check_configured()
    path = PATHS[name].format(**{k: quote(str(v), safe="") for k, v in path_params.items()})
    try:
        return _http_get(path, {k: v for k, v in params.items() if v is not None})
    except httpx.TimeoutException:
        raise KibanaError(f"Kibana timed out on {PATHS[name]}") from None
    except httpx.HTTPError as e:
        raise KibanaError(f"couldn't reach Kibana ({type(e).__name__})") from None


# Kibana links (need a Kibana login to open, so they're safe in traces). Absolute ranges, so a link shows the same data later.

def _app_link(path: str, start: datetime, end: datetime, kuery: str = "", **extra) -> str:
    params = {"environment": settings.kibana_apm_environment, "rangeFrom": iso(start), "rangeTo": iso(end), **extra}
    if kuery:
        params["kuery"] = kuery
    return f"{settings.kibana_url.rstrip('/')}/app/apm{path}?{urlencode(params, quote_via=quote)}"


def service_link(service: str, start: datetime, end: datetime, compare: str | None = "1d") -> str:
    extra = {"comparisonEnabled": "true", "offset": compare} if compare else {}
    return _app_link(f"/services/{quote(service, safe='')}/overview", start, end, **extra)


def errors_link(service: str, start: datetime, end: datetime, kuery: str = "") -> str:
    return _app_link(f"/services/{quote(service, safe='')}/errors", start, end, kuery)


def error_group_link(service: str, group_id: str, start: datetime, end: datetime, kuery: str = "") -> str:
    return _app_link(f"/services/{quote(service, safe='')}/errors/{quote(group_id, safe='')}", start, end, kuery)


def transaction_link(service: str, name: str, transaction_type: str, start: datetime, end: datetime,
                     kuery: str = "") -> str | None:
    """Link to one endpoint, or None when its name holds personal data (the masked name would match nothing)."""
    if mask_text(name) != name:
        return None
    return _app_link(f"/services/{quote(service, safe='')}/transactions/view", start, end, kuery,
                     transactionName=name, transactionType=transaction_type)


def trace_link(trace_id: str, start: datetime, end: datetime) -> str:
    return _app_link(f"/link-to/trace/{quote(trace_id, safe='')}", start, end)
