# apm_errors: error groups per service, masked, optional user filter, one failing service doesn't stop the others.
import json
import sys

import app.core.langgraph.tools  # noqa: F401
from app.services.kibana_apm import KibanaError
from tests.pii import EMAIL, EMAIL_LOCAL, MASKED_EMAIL
from tests.zim.unit.apm_fakes import GROUP, SUB, errors_path

MODULE = sys.modules["app.core.langgraph.tools.apm_tool.apm_errors"]
END = "2026-11-28T14:30:00Z"


def groups(n=2):
    rows = [{"groupId": GROUP, "type": "NotFoundException", "name": f"No user for {EMAIL}", "culprit": "UsersService.find",
             "handled": True, "occurrences": 3, "lastSeen": 1764340000000}]
    rows += [{"groupId": f"{i:012x}", "name": "x", "occurrences": 1} for i in range(n - 1)]
    return {"errorGroups": rows}


def test_one_service_masked_with_links(kibana_setup):
    kibana_setup({errors_path(): groups()})
    out = MODULE.find_errors("zim-api", 60, None, END)
    group = out["services"][0]["error_groups"][0]
    assert group["message"] == f"No user for {MASKED_EMAIL}" and f"{EMAIL_LOCAL}@" not in json.dumps(out)
    assert group["last_seen"] == "2025-11-28T14:26:40.000Z"
    assert f"/app/apm/services/zim-api/errors/{GROUP}?" in group["link"]


TX = "/internal/apm/services/zim-api/transactions/groups/main_statistics"


def user_body(**by_status):
    """A fake transaction-groups answer per status filter: user_body(s5xx=[...], s401=[...], s403=[...], other=[...],
    s404=[...], all=[...]) where each list holds {"name", "throughput"} groups (or an Exception)."""
    def answer(params):
        kuery = params["kuery"]
        if "status_code" not in kuery:
            key = "all"
        elif "not http" in kuery:
            key = "other"
        elif ">= 500" in kuery:
            key = "s5xx"
        else:
            key = "s" + kuery.rsplit(": ", 1)[1]
        result = by_status.get(key, [])
        if isinstance(result, Exception):
            raise result
        return {"transactionGroups": result}
    return answer


def test_user_sub_splits_failures_by_status(kibana_setup):
    calls = kibana_setup({TX: user_body(
        all=[{"name": "POST /users/session", "throughput": 0.2}, {"name": "GET /esims", "throughput": 0.3}],
        s5xx=[{"name": "PUT /users/:userNanoID/notifications/enable", "throughput": 0.5}],
        s401=[{"name": "POST /users/session", "throughput": 0.1}],
        s403=[{"name": "POST /v2/orders", "throughput": 0.05}],
        other=[{"name": "GET /esims", "throughput": 0.05}],
        s404=[{"name": "GET /users/:userNanoID/notifications/tokens", "throughput": 0.1}, {"name": "GET /never", "throughput": 0}])})
    out = MODULE.find_errors(None, 60, SUB, END)
    assert out["activity"] == {"requests": 30, "routes": 2}
    assert [(r["status"], r["route"], r["count"]) for r in out["failed_requests"]] == [
        ("5xx", "PUT /users/:userNanoID/notifications/enable", 30), ("401", "POST /users/session", 6),
        ("403", "POST /v2/orders", 3), ("other 4xx", "GET /esims", 3),
        ("404", "GET /users/:userNanoID/notifications/tokens", 6)]  # most serious first; zero counts dropped
    assert "blocked" in out["status_meanings"]["401"] and "normal" in out["status_meanings"]["404"]
    assert all(c[1]["kuery"].startswith(f'user.name:"{SUB}"') for c in calls)
    assert all(c[1]["documentType"] == "transactionEvent" and c[1]["environment"] == "production" for c in calls)
    other = next(c[1]["kuery"] for c in calls if "not http" in c[1]["kuery"])
    assert other.endswith("and not http.response.status_code : (401 or 403 or 404)")


def test_user_sub_no_activity_means_no_requests(kibana_setup):
    kibana_setup({TX: user_body()})
    out = MODULE.find_errors(None, 60, SUB, END)
    assert out["activity"] == {"requests": 0, "routes": 0} and out["failed_requests"] == []


def test_user_sub_5xx_first_then_by_count_and_nameless_dropped(kibana_setup):
    kibana_setup({TX: user_body(s5xx=[{"name": "GET /esims", "throughput": 0.05}],
                                s401=[{"name": "POST /users/session", "throughput": 1}, {"throughput": 1}])})
    rows = MODULE.find_errors(None, 60, SUB, END)["failed_requests"]
    assert [(r["status"], r["count"]) for r in rows] == [("5xx", 3), ("401", 60)]


def test_user_sub_later_failure_keeps_earlier_rows(kibana_setup):
    kibana_setup({TX: user_body(s5xx=[{"name": "GET /esims", "throughput": 0.05}], s403=KibanaError("Kibana timed out"))})
    rows = MODULE.find_errors(None, 60, SUB, END)["failed_requests"]
    assert rows[0]["route"] == "GET /esims" and {"status": "403", "error": "Kibana timed out"} in rows


def test_user_sub_activity_failure_is_reported(kibana_setup):
    kibana_setup({TX: user_body(all=KibanaError("Kibana timed out"))})
    assert MODULE.find_errors(None, 60, SUB, END)["activity"] == {"error": "Kibana timed out"}




def test_user_sub_only_for_zim_api(kibana_setup):
    kibana_setup({})
    assert "only works for zim-api" in MODULE.apm_errors.invoke({"service": "zim-timeseries", "user_sub": SUB})


def test_all_services_and_partial_failure(kibana_setup):
    kibana_setup({errors_path("zim-api"): groups(), errors_path("zim-provider-connector"): KibanaError("missing APM read"),
                  errors_path("zim-timeseries"): {"errorGroups": []}})
    out = MODULE.find_errors(None, 60, None, END)
    assert [s["service"] for s in out["services"]] == ["zim-api", "zim-provider-connector", "zim-timeseries"]
    assert out["services"][1] == {"service": "zim-provider-connector", "error": "missing APM read"}
    assert out["services"][2]["error_groups"] == []


def test_caps_groups(kibana_setup):
    kibana_setup({errors_path(): groups(20)})
    service = MODULE.find_errors("zim-api", 60, None, END)["services"][0]
    assert len(service["error_groups"]) == MODULE.MAX_GROUPS and service["more"] == 5
    assert service["error_groups"][0]["occurrences"] == 3  # most frequent first


def test_tool_rejects_bad_input(kibana_setup):
    kibana_setup({})
    assert "unknown APM service" in MODULE.apm_errors.invoke({"service": "billing"})
    assert "Cognito sub" in MODULE.apm_errors.invoke({"user_sub": EMAIL})


def test_user_sub_explicit_zim_api_and_lowercased(kibana_setup):
    kibana_setup({TX: user_body()})
    out = MODULE.find_errors("zim-api", 60, SUB.upper(), END)
    assert out["user_sub"] == SUB and out["service"] == "zim-api" and out["failed_requests"] == []


def test_user_sub_route_with_iccid_is_masked_and_unlinked(kibana_setup):
    kibana_setup({TX: user_body(s5xx=[{"name": "GET /m2m/subscriptions/89000000000000009010", "throughput": 1}])})
    out = MODULE.find_errors(None, 60, SUB, END)
    assert "89000000000000009010" not in json.dumps(out)
    assert out["failed_requests"][0]["link"] is None


def test_single_service_failure_is_an_error(kibana_setup):
    kibana_setup({errors_path(): KibanaError("missing APM read")})
    assert MODULE.apm_errors.invoke({"service": "zim-api"}) == "Error: missing APM read"


def test_missing_group_id_last_seen_and_none_occurrences(kibana_setup):
    kibana_setup({errors_path(): {"errorGroups": [{"name": "x", "occurrences": None}, {"groupId": "bbbbbb", "occurrences": 2}]}})
    groups = MODULE.find_errors("zim-api", 60, None, END)["services"][0]["error_groups"]
    assert groups[0]["group_id"] == "bbbbbb"  # None occurrences sort last
    assert groups[1]["link"] is None and groups[1]["last_seen"] is None and groups[1]["occurrences"] is None


def test_sort_params_sent(kibana_setup):
    calls = kibana_setup({errors_path(): {"errorGroups": []}})
    MODULE.find_errors("zim-api", 60, None, END)
    assert calls[0][1]["sortField"] == "occurrences" and calls[0][1]["sortDirection"] == "desc"


def test_unconfigured_all_services(kibana_setup):
    kibana_setup({}, url="")
    assert MODULE.apm_errors.invoke({}).startswith("Error: Kibana isn't configured")


def _iso_days_ago(days: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_old_user_window_warns_that_apm_deleted_it(kibana_setup):
    kibana_setup({TX: user_body()})
    out = MODULE.find_errors(None, 60, SUB, _iso_days_ago(60))
    assert out["activity"] == {"requests": 0, "routes": 0} and "deleted" in out["retention"]


def test_old_error_groups_window_warns_too(kibana_setup):
    kibana_setup({errors_path(): groups()})
    assert "retention" in MODULE.find_errors("zim-api", 60, None, _iso_days_ago(60))


def test_recent_window_has_no_retention_warning(kibana_setup):
    kibana_setup({TX: user_body()})
    assert "retention" not in MODULE.find_errors(None, 60, SUB, _iso_days_ago(1))
