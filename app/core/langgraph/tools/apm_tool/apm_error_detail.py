# Tool: read-only latest prod sample of one Kibana APM error group, for finding the failure in code: stack frames, request, trace; masked, with links.
# If you change this file, update apm_tool-Overviewprompt.md (same folder) and tests/zim/unit/apm_error_detail/.
import json

from langchain_core.tools import tool

from app.core.config import settings
from app.services import kibana_apm as apm

MAX_FRAMES = 15  # app frames, top of the stack first
CONTEXT_LINES = 2  # lines of code either side of each frame's line


def _frame(f: dict) -> dict:
    line = f.get("line") or {}
    context = f.get("context") or {}
    code = [*(context.get("pre") or [])[-CONTEXT_LINES:], line.get("context"), *(context.get("post") or [])[:CONTEXT_LINES]]
    return {  # never frame vars: they hold request data
        "file": f.get("filename") or f.get("abs_path"),
        "line": line.get("number"),
        "function": apm.mask_text(f.get("function")),
        "code": [apm.mask_text(c) for c in code if c is not None] or None,
    }


def _stack(frames: list[dict]) -> tuple[list[dict], int]:
    """App frames only (library frames are node_modules); falls back to all frames if none are marked as app code."""
    app = [f for f in frames if not f.get("library_frame")] or frames
    return [_frame(f) for f in app[:MAX_FRAMES]], len(frames) - len(app[:MAX_FRAMES])


def _sample(service: str, group_id: str, params: dict) -> dict:
    """The latest error document of the group. Kibana 8.9+ lists sample ids first; older Kibana returns it in one call."""
    try:
        samples = apm.get("error_samples", params, service=service, group_id=group_id)
    except apm.KibanaError as e:
        if "changed" not in str(e):
            raise
        return apm.get("error_group_legacy", params, service=service, group_id=group_id)
    ids = samples.get("errorSampleIds") or []
    if not ids:
        return {}
    error_id = ids[0]
    if not apm.ERROR_ID_RE.match(str(error_id)):
        raise apm.KibanaError("Kibana returned an unexpected error id")
    sample = apm.get("error_sample", params, service=service, group_id=group_id, error_id=error_id)
    return {**sample, "occurrencesCount": samples.get("occurrencesCount")}  # the count is on the samples list (8.9+)


def error_detail(service: str, group_id: str, minutes: int = 1440, end: str | None = None) -> dict:
    apm.check_service(service)
    if not apm.GROUP_ID_RE.match(group_id or ""):
        raise apm.KibanaError("group_id must be the hex group_id from apm_errors")
    start, stop = apm.window(minutes, end)
    body = _sample(service, group_id, apm.time_params(start, stop))
    doc = body.get("error") or {}
    if not doc:
        return {"service": service, "group_id": group_id, "found": False,
                "note": "no sample of this error group in the window; try a larger minutes or a different end",
                "link": apm.error_group_link(service, group_id, start, stop)}
    error = doc.get("error") or {}
    exception = (error.get("exception") or [{}])[0]
    frames, hidden = _stack(exception.get("stacktrace") or (error.get("log") or {}).get("stacktrace") or [])
    transaction = {**(((body.get("transaction") or {}).get("transaction")) or {}), **(doc.get("transaction") or {})}
    http = doc.get("http") or {}
    tx_http = ((body.get("transaction") or {}).get("http") or {})  # an error doc may lack the status; its transaction has it
    # zim-api sets the user on the transaction only, so read it from the error's transaction when the error lacks it
    user = (doc.get("user") or {}).get("name") or ((body.get("transaction") or {}).get("user") or {}).get("name")
    trace_id = (doc.get("trace") or {}).get("id")
    return {
        "service": service,
        "environment": settings.kibana_apm_environment,
        "group_id": group_id,
        "found": True,
        "timestamp": doc.get("@timestamp"),
        "service_version": (doc.get("service") or {}).get("version"),
        "type": exception.get("type"),
        "message": apm.mask_text(exception.get("message") or (error.get("log") or {}).get("message")),
        "handled": exception.get("handled"),
        "culprit": apm.mask_text(error.get("culprit")),
        "occurrences_in_window": body.get("occurrencesCount"),
        "stack": frames,
        "more_frames": max(hidden, 0),
        "request": {
            "transaction": apm.mask_text(transaction.get("name")),
            "method": (http.get("request") or {}).get("method"),
            "path": apm.mask_text((doc.get("url") or {}).get("path")),  # path only: never url.full or the query
            "status": (http.get("response") or {}).get("status_code") or (tx_http.get("response") or {}).get("status_code"),
        },
        "user_sub": user if user and apm.SUB_RE.match(user) else None,  # only a Cognito sub, never other user fields
        "trace_id": trace_id,
        "links": {
            "error_group": apm.error_group_link(service, group_id, start, stop),
            **({"trace": apm.trace_link(trace_id, start, stop)} if trace_id else {}),
        },
    }


@tool
def apm_error_detail(service: str, group_id: str, minutes: int = 1440, end: str | None = None) -> str:
    """The latest prod occurrence of one Kibana APM error group (read-only), to find the failure in code: exception type,
    masked message, app stack frames (file, line, function, a few lines of code), the request (route, method, status),
    the user's Cognito sub if any, trace id, and Kibana links to the error group and the full trace. service and group_id
    come from apm_errors. Window: the last `minutes` before `end` (ISO 8601 UTC, default now; default 24 hours)."""
    try:
        return json.dumps(error_detail(service, group_id, minutes, end), indent=1)
    except (apm.KibanaNotConfiguredError, apm.KibanaError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
