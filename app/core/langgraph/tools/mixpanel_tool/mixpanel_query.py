# Tool: any read-only Mixpanel Query API report (segmentation with any filter or breakdown, sums, funnels, retention,
# saved reports) for questions the ready-made tools don't cover. Only the GET paths in app/services/mixpanel.py PATHS.
# Production only where the report takes a filter. Unit tests: tests/zim/unit/mixpanel_query/.
import json

from langchain_core.tools import tool

from app.services import mixpanel as mp

from .mixpanel_metric import APP_NAMES

MAX_CHARS = 30_000  # keep one answer readable for Claude
FILTERED = ("segmentation", "segmentation_sum", "segmentation_average", "events_properties", "retention")


def run_query(project: str, report: str, params: dict | None = None, period: str | None = None) -> dict:
    p = mp.project(project)
    if report not in mp.PATHS:
        raise mp.MixpanelError(f"report must be one of: {', '.join(mp.PATHS)}")
    params = dict(params or {})
    params.pop("project_id", None)
    if period:
        start, stop = mp.period_dates(p, period)
        params.setdefault("from_date", start.isoformat())
        params.setdefault("to_date", stop.isoformat())
    if report in FILTERED and mp.prod_where(p):
        params["where"] = " and ".join(f"({w})" for w in (mp.prod_where(p), params.get("where")) if w)
    body = mp.call(report, p, params)
    text = json.dumps(body)
    result = {"app": APP_NAMES.get(p["name"], p["name"]), "project": p["name"], "report": report,
              "params": {k: v for k, v in params.items() if k != "where"}, "time_zone": p["tz"],
              "link": mp.segmentation_link(p), "result": body}
    if len(text) > MAX_CHARS:
        result["result"] = text[:MAX_CHARS]
        result["truncated"] = f"result was {len(text)} characters; narrow the dates, add a filter or a limit"
    return result


@tool
def mixpanel_query(project: str, report: str, params: dict | None = None, period: str | None = None) -> str:
    """Any read-only Mixpanel report on one project, for questions the other mixpanel_* tools don't answer. report:
    "segmentation" (params: event, type "general"/"unique", unit "day"/"week"/"month", where e.g.
    'properties["plan_name"] == "Europe 10GB"', on e.g. 'properties["mp_country_code"]' or 'user["$email"]', limit),
    "segmentation_sum" / "segmentation_average" (event, on = a numeric property), "events_properties" (event, name =
    property, values, type, unit), "events_properties_top" (event), "events_properties_values" (event, name),
    "events" (event = list of names), "events_names", "funnels_list", "funnels" (funnel_id), "retention" (born_event,
    event, unit), "insights" (bookmark_id of a saved report) or "stream" (distinct_ids). period: any range, e.g.
    "Q1 2026", "last_year", "2026-03", "2026-01-01..2026-03-31" (sets from_date/to_date). Production events only where
    the report takes a filter. Returns JSON with the raw Mixpanel result and a link."""
    try:
        return json.dumps(run_query(project, report, params, period), indent=1)
    except (mp.MixpanelNotConfiguredError, mp.MixpanelError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
