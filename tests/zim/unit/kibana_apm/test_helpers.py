# kibana_apm helpers: config checks, allowed services, user filter, time windows, links and HTTP error mapping.
from datetime import datetime, timezone

import httpx
import pytest

from app.services import kibana_apm as apm
from tests.zim.unit.apm_fakes import KIBANA, SUB

_real_http_get = apm._http_get  # the real one, captured at import before any fixture replaces it; httpx.get is faked


def test_not_configured(kibana_setup):
    kibana_setup({}, url="", key="")
    with pytest.raises(apm.KibanaNotConfiguredError):
        apm.get("environments", {})


def test_unknown_service(kibana_setup):
    kibana_setup({})
    with pytest.raises(apm.KibanaError, match="unknown APM service"):
        apm.check_service("billing")


def test_user_kuery_only_accepts_a_sub():
    assert apm.user_kuery(SUB.upper()) == f'user.name:"{SUB}"'
    assert apm.user_kuery(None) == ""
    with pytest.raises(apm.KibanaError, match="Cognito sub"):
        apm.user_kuery('x" or service.name:*')


def test_window_from_end():
    start, end = apm.window(30, "2026-11-28T14:30:00Z")
    assert end == datetime(2026, 11, 28, 14, 30, tzinfo=timezone.utc)
    assert start == datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)


def test_window_rejects_bad_input():
    with pytest.raises(apm.KibanaError):
        apm.window(0)
    with pytest.raises(apm.KibanaError, match="ISO 8601"):
        apm.window(10, "yesterday")


def test_time_params_force_prod(kibana_setup):
    kibana_setup({})
    start, end = apm.window(15, "2026-11-28T14:30:00Z")
    params = apm.time_params(start, end, "x")
    assert params == {"start": "2026-11-28T14:15:00.000Z", "end": "2026-11-28T14:30:00.000Z",
                      "environment": "production", "kuery": "x"}


def test_path_parts_are_encoded(kibana_setup):
    calls = kibana_setup({"/internal/apm/services/zim-api/errors/..%2F..%2Fsecurity/samples": {"errorSampleIds": []}})
    apm.get("error_samples", {}, service="zim-api", group_id="../../security")
    assert calls[0][0].endswith("..%2F..%2Fsecurity/samples")


def test_links_are_absolute_and_prod(kibana_setup):
    kibana_setup({})
    start, end = apm.window(15, "2026-11-28T14:30:00Z")
    link = apm.service_link("zim-api", start, end)
    assert link.startswith(f"{KIBANA}/app/apm/services/zim-api/overview?")
    for part in ("environment=production", "rangeFrom=2026-11-28T14%3A15%3A00.000Z", "comparisonEnabled=true",
                 "offset=1d"):
        assert part in link
    assert "kuery=user.name%3A%22" in apm.errors_link("zim-api", start, end, apm.user_kuery(SUB))
    assert apm.trace_link("abc", start, end).startswith(f"{KIBANA}/app/apm/link-to/trace/abc?")


@pytest.mark.parametrize("status,message", [(401, "login refused"), (403, "missing APM read permission"),
                                            (404, "internal APM API changed"), (500, "returned 500")])
def test_http_errors(monkeypatch, kibana_setup, status, message):
    kibana_setup({})
    sent = {}

    def fake_get(url, params, headers, auth, timeout):
        sent.update(url=url, headers=headers, auth=auth)
        return httpx.Response(status, json={"message": "secret body"})

    monkeypatch.setattr(apm.httpx, "get", fake_get)
    monkeypatch.setattr(apm, "_http_get", _real_http_get)
    with pytest.raises(apm.KibanaError, match=message) as e:
        apm.get("environments", {})
    assert "secret body" not in str(e.value)
    assert sent["headers"]["Authorization"] == "ApiKey test-key" and sent["auth"] is None
    assert sent["url"] == f"{KIBANA}/internal/apm/environments"


def test_basic_login_replaces_key(monkeypatch, kibana_setup):
    kibana_setup({})
    monkeypatch.setattr(apm.settings, "kibana_basic_user", "reader")
    monkeypatch.setattr(apm.settings, "kibana_basic_password", "pw")
    sent = {}

    def fake_get(url, params, headers, auth, timeout):
        sent.update(headers=headers, auth=auth)
        return httpx.Response(200, json={"environments": []})

    monkeypatch.setattr(apm.httpx, "get", fake_get)
    monkeypatch.setattr(apm, "_http_get", _real_http_get)
    assert apm.get("environments", {}) == {"environments": []}
    assert sent["auth"] == ("reader", "pw") and "Authorization" not in sent["headers"]


def test_basic_login_alone_counts_as_configured(monkeypatch, kibana_setup):
    kibana_setup({}, key="")
    monkeypatch.setattr(apm.settings, "kibana_basic_user", "reader")
    monkeypatch.setattr(apm.settings, "kibana_basic_password", "pw")
    apm.check_configured()  # no error


def test_timeout_is_reported(monkeypatch, kibana_setup):
    kibana_setup({})

    def slow(*a, **k):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(apm.httpx, "get", slow)
    monkeypatch.setattr(apm, "_http_get", _real_http_get)
    with pytest.raises(apm.KibanaError, match="timed out"):
        apm.get("environments", {})


def test_window_converts_offset_naive_and_lowercase_end():
    utc = datetime(2026, 11, 28, 14, 30, tzinfo=timezone.utc)
    assert apm.window(60, "2026-11-28T15:30:00+01:00")[1] == utc
    assert apm.window(60, "2026-11-28T14:30:00")[1] == utc  # naive = UTC
    assert apm.window(60, "2026-11-28t14:30:00z")[1] == utc
    assert apm.window(60, "2026-11-28T14:30:00.987654Z")[1].microsecond == 0


def test_window_max_bounds():
    assert apm.window(20160, "2026-11-28T14:30:00Z")[0] == datetime(2026, 11, 14, 14, 30, tzinfo=timezone.utc)
    for bad in (20161, -5):
        with pytest.raises(apm.KibanaError):
            apm.window(bad)


def test_ids_reject_trailing_newline():
    with pytest.raises(apm.KibanaError):
        apm.user_kuery(SUB + "\n")
    assert not apm.GROUP_ID_RE.match("a1b2c3d4e5f6\n") and not apm.ERROR_ID_RE.match("abc123def\n")


def test_get_drops_none_params(kibana_setup):
    calls = kibana_setup({"/internal/apm/environments": {}})
    apm.get("environments", {"a": None, "kuery": ""})
    assert calls[0][1] == {"kuery": ""}


def test_connect_error_is_reported(monkeypatch, kibana_setup):
    kibana_setup({})
    def down(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(apm.httpx, "get", down)
    monkeypatch.setattr(apm, "_http_get", _real_http_get)
    with pytest.raises(apm.KibanaError, match=r"couldn't reach Kibana \(ConnectError\)"):
        apm.get("environments", {})


def test_basic_user_without_password_is_not_configured(monkeypatch, kibana_setup):
    kibana_setup({}, key="")
    monkeypatch.setattr(apm.settings, "kibana_basic_user", "reader")
    with pytest.raises(apm.KibanaNotConfiguredError):
        apm.check_configured()


def test_links_strip_trailing_slash_and_encode(kibana_setup):
    kibana_setup({}, url=KIBANA + "/")
    start, end = apm.window(15, "2026-11-28T14:30:00Z")
    link = apm.transaction_link("zim-api", "GET /v1/a b", "request", start, end)
    assert link.startswith(f"{KIBANA}/app/apm/services/zim-api/transactions/view?")
    assert "transactionName=GET%20%2Fv1%2Fa%20b" in link
    assert "/errors/a1b2c3d4e5f6?" in apm.error_group_link("zim-api", "a1b2c3d4e5f6", start, end)
    assert "comparisonEnabled" not in apm.service_link("zim-api", start, end, "")
    assert "offset=1w" in apm.service_link("zim-api", start, end, "1w")


def test_transaction_link_refuses_personal_data(kibana_setup):
    kibana_setup({})
    start, end = apm.window(15, "2026-11-28T14:30:00Z")
    assert apm.transaction_link("zim-api", "GET /m2m/subscriptions/89000000000000009010", "request", start, end) is None


def test_ms_to_iso():
    assert apm.ms_to_iso(0) == "1970-01-01T00:00:00.000Z" and apm.ms_to_iso(None) is None
