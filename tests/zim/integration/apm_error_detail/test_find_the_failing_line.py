# Integration: apm_error_detail against real prod Kibana APM (read-only), for "Notifications won't turn on: where in the code?".
import pytest

from app.core.langgraph.tools.apm_tool import apm_error_detail, apm_errors
from tests.zim.integration.conftest import call, show

OUTAGE_END = "2026-11-26T06:00:00Z"
OUTAGE_MINUTES = 3 * 1440


def test_find_the_failing_line_for_notifications():
    """Ticket (escalated to developers): "Notifications won't turn on, where does it fail?" Open the outage's error group
    and get the file:line, the route, the status and the affected user."""
    groups = call(apm_errors, service="zim-api", minutes=OUTAGE_MINUTES, end=OUTAGE_END)["services"][0]["error_groups"]
    if not groups:
        pytest.skip("the 19-26 Nov outage is past APM retention (~11 days)")
    group = next(g for g in groups if g["type"] == "CredentialsProviderError")
    detail = call(apm_error_detail, service="zim-api", group_id=group["group_id"], minutes=OUTAGE_MINUTES, end=OUTAGE_END)
    top = detail["stack"][0]
    assert detail["found"] and "dynamic.service.ts" in top["file"] and top["line"] > 0
    assert "notifications/enable" in detail["request"]["transaction"] and detail["request"]["status"] == 500
    assert detail["user_sub"] and detail["trace_id"] and "/link-to/trace/" in detail["links"]["trace"]
    assert detail["occurrences_in_window"] and detail["occurrences_in_window"] > 0
    show("apm_error_detail: where notifications fail", [
        f"{detail['type']}: {detail['message']}", f"top frame {top['file']}:{top['line']} ({top['function']})",
        f"{detail['request']['transaction']} -> {detail['request']['status']}, "
        f"user {detail['user_sub'][:8]}…, {detail['occurrences_in_window']} in window",
        f"trace: {detail['links']['trace']}"])


def test_todays_top_error_opens():
    """Whatever zim-api's top error is today, its detail opens with a stack and links."""
    groups = call(apm_errors, service="zim-api", minutes=1440)["services"][0]["error_groups"]
    assert groups, "no zim-api errors at all in 24h: is APM still receiving data?"
    detail = call(apm_error_detail, service="zim-api", group_id=groups[0]["group_id"], minutes=1440)
    assert detail["found"] and detail["stack"] and detail["links"]["error_group"]
    show("apm_error_detail: today's top zim-api error", [
        f"{groups[0]['message']} x{groups[0]['occurrences']}",
        f"top frame {detail['stack'][0]['file']}:{detail['stack'][0]['line']}, request {detail['request']}"])
