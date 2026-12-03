# Tool: read-only timeline of one user's Mixpanel events, found by email, with their ids and app context. Personal values
# (email, distinct/device ids, city) are tokenised by the PII vault before Claude sees them.
# If you change this file, also check app/services/mixpanel.py. Unit tests: tests/zim/unit/mixpanel_user_activity/; integration: tests/zim/integration/mixpanel_*/.
import json
from datetime import datetime, timezone

from langchain_core.tools import tool

from app.services import mixpanel as mp

from ._common import event_names

MAX_EVENTS = 100
MAX_DAYS = 365
# Who and where, shown per event next to SAFE_PROPERTIES (the vault tokenises the ids).
IDENTITY_PROPERTIES = ("distinct_id", "$distinct_id", "$device_id", "$user_id", "$city", "$region")
# The event used to find a user (every active user fires it), first one the project has; else its first event name.
LOOKUP_EVENTS = ("App Session Started", "Login", "Navigate to Login", "[Auto] Page View")


def _find(p: dict, email: str, start, stop) -> list[str]:
    """distinct_ids whose profile $email matches (as typed or lower case), via segmentation: the read-only service
    account can't use the profiles (Engage) API. Only ids come back, never profile fields."""
    names = event_names(p)
    if not names:
        return []
    event = next((e for e in LOOKUP_EVENTS if e in names), names[0])
    where = " or ".join(f'user["$email"] == "{e}"' for e in sorted({email, email.lower()}))
    body = mp.call("segmentation", p, {"event": event, "type": "general", "unit": "month", "from_date": start.isoformat(),
                                        "to_date": stop.isoformat(), "where": where, "on": 'properties["$distinct_id"]'})
    values = body.get("data", {}).get("values") or {}
    return [i for i, series in values.items() if i and i != "undefined" and sum(series.values())]


def _when(ts) -> str | None:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def user_activity(email: str, days: int = 14, project: str | None = None) -> dict:
    email = mp.check_email(email)
    days = max(1, min(int(days), MAX_DAYS))
    names = [mp.project(project)["name"]] if project else mp.project_names()
    found, errors = [], []
    for name in names:
        p = mp.project(name)
        start, stop = mp.dates(p, days)
        try:
            ids = _find(p, email, start, stop)
        except mp.MixpanelError as e:
            errors.append({"project": name, "error": str(e)})
            continue
        for distinct_id in ids:
            try:
                body = mp.call("stream", p, {"distinct_ids": [distinct_id], "from_date": start.isoformat(),
                                             "to_date": stop.isoformat()})
            except mp.MixpanelError as e:
                errors.append({"project": name, "error": str(e)})
                continue
            events = (body.get("results") or {}).get("events") or []
            events.sort(key=lambda e: e.get("properties", {}).get("time") or 0, reverse=True)
            timeline = [{"time": _when(e.get("properties", {}).get("time")),
                         "event": mp.group_label(e.get("event", "")), "failure": mp.is_failure(e.get("event", "")),
                         **mp.safe_props(e.get("properties", {})),
                         **{k: e["properties"][k] for k in IDENTITY_PROPERTIES
                            if e.get("properties", {}).get(k) not in (None, "")}} for e in events[:MAX_EVENTS]]
            found.append({
                "project": name, "email": email, "distinct_id": distinct_id, "from": start.isoformat(),
                "to": stop.isoformat(),
                "last_event": timeline[0]["time"] if timeline else None,
                "events_in_window": len(events), "failures_in_window": sum(1 for e in timeline if e["failure"]),
                "timeline": timeline, "truncated": len(events) > MAX_EVENTS, "link": mp.profile_link(p, distinct_id),
            })
    result = {"profiles_found": len(found), "note": "times are UTC; newest first",
              "profiles": found}
    if not found:
        result["note"] = ("no Mixpanel user with that email active in this window: they may not have opened the app in "
                          "it, never logged in on the app (guests aren't identified), or used another email")
    if errors:
        result["errors"] = errors
    return result


@tool
def mixpanel_user_activity(email: str, days: int = 14, project: str | None = None) -> str:
    """What one user did in the ZIM apps (read-only, from Mixpanel): finds them by profile email among users active in
    the last `days` in every project (or just `project`) and returns their events for the last `days` (max 365), newest
    first (up to 100): time (UTC), event, failure flag, app version, platform, OS, provider, plan, payment method,
    distinct/device id and city. Shows what they tried just before a failure (e.g. Purchase Failed after Plan Selected
    on an old app version). Returns JSON with a Mixpanel profile link."""
    try:
        return json.dumps(user_activity(email, days, project), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
