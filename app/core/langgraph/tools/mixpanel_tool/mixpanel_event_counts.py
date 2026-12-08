# Tool: read-only prod counts of one Mixpanel event per day, week, month or hour over any period, against the previous period of the same length, optionally broken down by any property.
# If you change this file, also check app/services/mixpanel.py. Unit tests: tests/zim/unit/mixpanel_event_counts/; integration: tests/zim/integration/mixpanel_*/.
import json
from datetime import timedelta

from langchain_core.tools import tool

from app.services import mixpanel as mp

from ._common import change, time_note

MAX_SEGMENTS = 10


def _series(p: dict, event: str, start, stop, unit: str, on: str | None) -> dict[str, dict[str, int]]:
    params = {"event": event, "type": "general", "unit": unit, "from_date": start.isoformat(),
              "to_date": stop.isoformat(), "where": mp.prod_where(p), "limit": 50}
    if on:
        params["on"] = f'properties["{on}"]'
    values = mp.call("segmentation", p, params).get("data", {}).get("values") or {}
    return {str(k): {d: int(n or 0) for d, n in v.items()} for k, v in values.items()}


def event_counts(project: str, event: str, days: int = 14, unit: str = "day", breakdown: str | None = None,
                 period: str | None = None) -> dict:
    p = mp.project(project)
    event = mp.check_event(event)
    on = mp.check_property(breakdown)
    if unit not in ("day", "week", "month", "hour"):
        raise mp.MixpanelError('unit must be "day", "week", "month" or "hour"')
    if period:
        start, stop = mp.period_dates(p, period)
        days = (stop - start).days + 1
    else:
        days = max(1, int(days))
        start, stop = mp.dates(p, days)
    prev_stop = start - timedelta(days=1)
    prev_start = prev_stop - timedelta(days=days - 1)
    now = _series(p, event, start, stop, unit, on)
    before = _series(p, event, prev_start, prev_stop, "day", on)
    total_now = sum(sum(s.values()) for s in now.values())
    total_before = sum(sum(s.values()) for s in before.values())
    series: dict[str, int] = {}
    for s in now.values():
        for when, n in s.items():
            series[when] = series.get(when, 0) + n
    series = dict(sorted(series.items()))
    peak = max(series.items(), key=lambda kv: kv[1]) if series else None
    result = {
        "project": p["name"], "event": mp.mask_text(event), "environment": "production only" if p["env"] else
        "no environment property in this project (all events)", "from": start.isoformat(), "to": stop.isoformat(),
        "unit": unit, "note": time_note(p), "total": total_now, "previous_period_total": total_before,
        "change": change(total_now, total_before), "peak": {"when": peak[0], "count": peak[1]} if peak else None,
        f"per_{unit}": series, "link": mp.lexicon_link(p),
    }
    if total_now == 0 and total_before == 0:
        result["note"] += "; no events: check the exact name with mixpanel_events"
    if on:
        rows = []
        for value, s in now.items():
            n, b = sum(s.values()), sum(before.get(value, {}).values())
            rows.append({"value": mp.mask_text(value), "count": n, "previous": b, "change": change(n, b)})
        rows.sort(key=lambda r: -r["count"])
        result["breakdown"] = {"property": on, "top": rows[:MAX_SEGMENTS]}
    return result


@tool
def mixpanel_event_counts(project: str, event: str, days: int = 14, unit: str = "day",
                          breakdown: str | None = None, period: str | None = None) -> str:
    """How many times one Mixpanel event fired in production (read-only), per day, week, month or hour, with the total
    against the previous period of the same length and the peak. Use period for any range ("Q1 2026", "last_year",
    "2026-03", "2026-01-01..2026-03-31"), otherwise the last `days`. breakdown splits it by any property, e.g.
    "App Version", "Platform", "provider", "payment_method", "plan_name", "purchase_type", "mp_country_code", "$city"
    (e.g. did Purchase Failed spike on one app version or provider?). Get exact event names from mixpanel_events. Failure events carry no error reason: pair them with
    apm_errors and stripe_lookup_customer. Returns JSON with a Mixpanel link."""
    try:
        return json.dumps(event_counts(project, event, days, unit, breakdown, period), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
