# Tool: a business number (e.g. "plans purchased today") counted from the Mixpanel events the local catalogue's `metrics`
# section lists, summed across apps, with one link per part; its confidence is logged, not shown. Read-only, prod only.
# If you change this file, also check app/services/mixpanel.py and mixpanel_semantic.py. Unit tests: tests/zim/unit/mixpanel_metric/.
import json

from langchain_core.tools import tool

from app.services import mixpanel as mp
from app.services import mixpanel_semantic as ms
from app.services import periods
from app.services import local_config
from app.services.confidence import Confidence

from ._common import event_names, event_totals



def app_name(project: str) -> str:
    """How a project is named to non-technical readers ("mixpanel_apps" in data/zim-config.json, local only)."""
    return local_config.app_name("mixpanel_apps", project)


def _part(spec: dict, period: str, conf: Confidence) -> dict:
    """Count one {project, event | event_prefix, where?} entry of a metric."""
    name = spec["project"]
    app = app_name(name)
    try:
        p = mp.project(name)
        start, stop = mp.period_dates(p, period)
        if spec.get("event_prefix"):
            prefix = spec["event_prefix"]
            names = [n for n in event_names(p) if n.startswith(prefix)]
            totals = event_totals(p, names, start, stop) if names else {}
            n = sum(sum(s.values()) for s in totals.values())
            event = f"{prefix}<code>"  # one event per promo code; the codes are in by_code
            by_code = {name[len(prefix):]: sum(totals.get(name, {}).values()) for name in names}
            conf.lower(0.05, f"{app} {event}: counted without the production filter (that endpoint can't take one)")
        else:
            where = spec.get("where")
            where_text = mp.equals_where(where["property"], where["equals"]) if where else None
            n = mp.count(p, spec["event"], start, stop, where_text)
            event = spec["event"] + (f' ({where["property"]} = {str(where["equals"]).lower()})' if where else "")
        entry = ms.event_entry(spec.get("event") or f"{spec['event_prefix']}<code>", name) or {}
        if entry.get("caveats"):
            conf.lower(0.05, f"{app} {event}: {entry['caveats']}")
        part = {"app": app, "project": name, "counted": event, "what_it_means": entry.get("business") or entry.get("meaning"),
                "count": n, "from": start.isoformat(), "to": stop.isoformat(), "time_zone": p["tz"],
                "link": mp.segmentation_link(p)}
        if spec.get("event_prefix"):
            part["by_code"] = {code: c for code, c in sorted(by_code.items(), key=lambda kv: -kv[1]) if c}
        return part
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        conf.lower(0.25, f"{app}: {e}")
        return {"app": app, "project": name, "counted": spec.get("event") or spec.get("event_prefix"), "error": str(e)}


def metric_count(metric: str, period: str = "today") -> dict:
    m = ms.metric(metric)
    period = periods.label(period)
    try:
        periods.period_dates(period)  # any range; fails early on one it can't read
    except periods.PeriodError as e:
        raise mp.MixpanelError(str(e)) from None
    conf = Confidence()
    parts = [_part(spec, period, conf) for spec in m["counts"]]
    counted = [x for x in parts if "error" not in x]
    total = sum(x["count"] for x in counted)
    if not counted:
        conf.lower(1.0, "no source answered")
    if period == "today":
        conf.lower(0.05, "today is still in progress")
    sum_line = " + ".join(f"{x['app']} {x['counted']} {x['count']}" for x in counted)
    result = {"metric": m["metric"], "name": m["name"], "meaning": m["meaning"], "period": period, "total": total,
              "how": f"{sum_line} = {total}" if counted else "no source answered", "parts": counted,
              "not_counted": [{"app": x["app"], "why": x["error"]} for x in parts if "error" in x],
              "confidence": conf.as_dict()}
    if m.get("also"):
        result["also"] = m["also"]
    conf.log(f"mixpanel_metric {m['metric']} {period} = {total}")
    return result


@tool
def mixpanel_metric(metric: str, period: str = "today") -> str:
    """A business number from Mixpanel (read-only, production only), e.g. metric "plans_purchased", "discounts_used",
    "invite_signups", "invites_sent", "signups" or "b2b_purchases" (mixpanel_event_lookup lists them under `metrics`).
    period: any range, e.g. "today", "last_7_days", "this_month", "last_month", "Q1 2026", "march_2026", "2026",
    "last_year" or "2026-01-01..2026-03-31" (each app's own time zone).
    Returns JSON: total, `how` (the sum of each app's count), `parts` with a link each, `not_counted` sources, `also`
    (other sources to add, e.g. Stripe subscriptions) and `confidence` (for you only; it's logged, never put it in the
    answer)."""
    try:
        return json.dumps(metric_count(metric, period), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError, ms.CatalogueError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
