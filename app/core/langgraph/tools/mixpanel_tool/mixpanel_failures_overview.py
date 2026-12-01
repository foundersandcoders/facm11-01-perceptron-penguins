# Tool: read-only "is anything failing in the apps?": every failure event in every Mixpanel project, this period vs the previous one, spikes flagged.
# If you change this file, also check app/services/mixpanel.py. Unit tests: tests/zim/unit/mixpanel_failures_overview/; integration: tests/zim/integration/mixpanel_*/.
import json

from langchain_core.tools import tool

from app.services import mixpanel as mp

from ._common import change, event_names, event_totals

SPIKE_RATIO = 2  # flagged when at least twice the previous period...
SPIKE_MIN = 10  # ...and at least this many events


def failures_overview(days: int = 7) -> dict:
    mp.check_configured()
    days = max(1, min(int(days), 30))
    projects = []
    for name in mp.project_names():
        p = mp.project(name)
        entry = {"project": name, "time_zone": p["tz"]}
        try:
            failures = [n for n in event_names(p) if mp.is_failure(n)]
            if not failures:
                entry["failures"] = "no failure events tracked"
                projects.append(entry)
                continue
            start, stop = mp.dates(p, days * 2)  # one call covers both periods
            split = mp.dates(p, days)[0].isoformat()
            rows = []
            for event, series in event_totals(p, failures, start, stop).items():
                now = sum(n for d, n in series.items() if d >= split)
                before = sum(n for d, n in series.items() if d < split)
                if not now and not before:
                    continue  # a dead event name; nothing to say
                rows.append({"event": mp.mask_text(event), "count": now, "previous": before,
                             "change": change(now, before),
                             "spike": now >= SPIKE_MIN and now >= SPIKE_RATIO * max(before, 1),
                             "peak_day": max(((d, n) for d, n in series.items() if d >= split),
                                             key=lambda kv: kv[1], default=(None, 0))[0] if now else None})
            rows.sort(key=lambda r: (not r["spike"], -r["count"]))
            entry.update({"from": split, "to": stop.isoformat(), "failures": rows, "link": mp.lexicon_link(p)})
        except mp.MixpanelError as e:
            entry["error"] = str(e)
        projects.append(entry)
    return {"days": days, "note": "counts include every environment (local/dev are under 0.3%); drill into one event "
                                  "with mixpanel_event_counts (prod only, breakdown by app version/provider...)",
            "projects": projects}


@tool
def mixpanel_failures_overview(days: int = 7) -> str:
    """Is anything failing in the ZIM apps? Read-only, from Mixpanel: every failure event (Purchase Failed, Purchase
    Canceled, User Registration/Verification Failed...) in every project for the last `days` (max 30), against the
    previous `days`, with spikes flagged (at least 2x and 10+ events) and the peak day. Then drill in with
    mixpanel_event_counts. Returns JSON with Mixpanel links."""
    try:
        return json.dumps(failures_overview(days), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
