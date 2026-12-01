# Tool: read-only list of every Mixpanel event in one project with how often it fired, failure events first.
# If you change this file, also check app/services/mixpanel.py. Unit tests: tests/zim/unit/mixpanel_events/; integration: tests/zim/integration/mixpanel_*/.
import json

from langchain_core.tools import tool

from app.services import mixpanel as mp

from ._common import event_names, event_totals, time_note


def list_events(project: str, days: int = 30) -> dict:
    p = mp.project(project)
    days = max(1, min(int(days), 90))
    start, stop = mp.dates(p, days)
    names = event_names(p)
    if not names:
        return {"project": p["name"], "events": [], "note": "no events in the last 31 days"}
    counts = event_totals(p, names, start, stop)
    rows = []
    for label, members in mp.group_event_names(names).items():
        total = sum(sum(counts.get(n, {}).values()) for n in members)
        row = {"event": label, "count": total, "failure": mp.is_failure(label)}
        if len(members) > 1:
            row["names"] = len(members)  # one event name per promo code; codes are never listed
        rows.append(row)
    rows.sort(key=lambda r: (not r["failure"], -r["count"]))
    return {"project": p["name"], "from": start.isoformat(), "to": stop.isoformat(), "note": time_note(p) +
            "; counts include every environment (local/dev are tiny); use mixpanel_event_counts for prod-only",
            "events": rows, "link": mp.lexicon_link(p)}


@tool
def mixpanel_events(project: str, days: int = 30) -> str:
    """Every event tracked in one ZIM Mixpanel project (read-only) with how many times it fired in the last `days`
    (max 90), failure events (failed/cancelled/rejected...) first. project is one of the configured names, e.g. zim_app,
    sbb_app, zim_b2b, softbank_webapp, akwaabasim. Use it to find the exact event names before mixpanel_event_counts.
    Returns JSON with a Mixpanel link."""
    try:
        return json.dumps(list_events(project, days), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
