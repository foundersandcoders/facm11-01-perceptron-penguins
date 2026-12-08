# Unit tests for mixpanel.call and _http: allow-listed paths, project_id added, lists as JSON, cache, query budget, safe error messages.
import httpx
import pytest

from app.services import mixpanel as mp
from app.services.mixpanel import _http as real_http  # the guard in tests/conftest.py replaces mp._http per test


def test_only_get_paths_are_allow_listed():
    assert all(method == "GET" for method, _ in mp.PATHS.values())
    assert all(path.startswith("/api/query/") for _, path in mp.PATHS.values())  # Query API only: reads, no writes
    assert {"segmentation", "funnels", "retention", "insights", "stream"} <= set(mp.PATHS)


def test_call_adds_project_id_and_encodes_lists(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events": {"data": {}}})
    mp.call("events", mp.project("app_one"), {"event": ["A", "B"], "unit": "day", "where": None})
    method, path, params = calls[0]
    assert method == "GET" and params == {"event": '["A", "B"]', "unit": "day", "project_id": 111}  # None dropped


def test_same_query_is_cached(mixpanel_setup):
    calls = mixpanel_setup({"/api/query/events/names": ["Login"]})
    p = mp.project("app_one")
    assert mp.call("events_names", p, {"limit": 1}) == ["Login"]
    assert mp.call("events_names", p, {"limit": 1}) == ["Login"]
    assert len(calls) == 1
    mp.call("events_names", mp.project("app_four"), {"limit": 1})  # another project is another query
    assert len(calls) == 2


def test_budget_stops_before_mixpanels_limit(mixpanel_setup, monkeypatch):
    mixpanel_setup({"/api/query/events/names": lambda params: []})
    monkeypatch.setattr(mp, "BUDGET", 2)
    p = mp.project("app_one")
    mp.call("events_names", p, {"limit": 1})
    mp.call("events_names", p, {"limit": 2})
    with pytest.raises(mp.MixpanelError, match="budget"):
        mp.call("events_names", p, {"limit": 3})


def test_budget_is_per_project(mixpanel_setup, monkeypatch):
    mixpanel_setup({"/api/query/events/names": lambda params: []})
    monkeypatch.setattr(mp, "BUDGET", 1)
    mp.call("events_names", mp.project("app_one"), {"limit": 1})
    mp.call("events_names", mp.project("app_four"), {"limit": 1})  # Mixpanel's 60/hour is per project
    with pytest.raises(mp.MixpanelError, match="budget"):
        mp.call("events_names", mp.project("app_one"), {"limit": 2})


def test_unknown_path_name_is_a_bug(mixpanel_setup):
    calls = mixpanel_setup({})
    with pytest.raises(KeyError):
        mp.call("engage", mp.project("app_one"), {})  # no Engage: the read-only role can't use it
    assert calls == []


def test_network_errors_become_safe_messages(mixpanel_setup):
    mixpanel_setup({"/api/query/events": httpx.ConnectTimeout("x"), "/api/query/stream/query": httpx.ConnectError("x")})
    p = mp.project("app_one")
    with pytest.raises(mp.MixpanelError, match="timed out"):
        mp.call("events", p, {})
    with pytest.raises(mp.MixpanelError, match="couldn't reach Mixpanel"):
        mp.call("stream", p, {})


@pytest.mark.parametrize("status,match", [
    (401, "login refused"), (403, r"refused \(403 on /api/query/events\): bad where a\*\*\*@b.com"),  # Mixpanel's reason
    (429, "rate limit"), (400, "rejected the query"), (500, "returned 500")])
def test_http_status_messages(monkeypatch, status, match):
    monkeypatch.setattr(mp.settings, "mixpanel_api_host", "https://mixpanel.test")
    monkeypatch.setattr(mp.settings, "mixpanel_service_account_username", "u")
    monkeypatch.setattr(mp.settings, "mixpanel_service_account_secret", "s3cret-value")
    seen = {}

    def fake_request(method, url, **kw):
        seen.update(method=method, url=url, auth=kw["auth"])
        return httpx.Response(status, json={"error": "bad where a@b.com"}, request=httpx.Request(method, url))

    monkeypatch.setattr(mp.httpx, "request", fake_request)
    with pytest.raises(mp.MixpanelError, match=match) as e:
        real_http("GET", "/api/query/events", {"project_id": 1})
    assert "s3cret-value" not in str(e.value) and "a@b.com" not in str(e.value)
    assert seen == {"method": "GET", "url": "https://mixpanel.test/api/query/events", "auth": ("u", "s3cret-value")}


def test_http_returns_json(monkeypatch):
    monkeypatch.setattr(mp.settings, "mixpanel_api_host", "https://mixpanel.test/")
    monkeypatch.setattr(mp.httpx, "request",
                        lambda method, url, **kw: httpx.Response(200, json={"ok": 1}, request=httpx.Request(method, url)))
    assert real_http("GET", "/api/query/events", {}) == {"ok": 1}
