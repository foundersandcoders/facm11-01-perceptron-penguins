# apm_error_detail: latest sample with app frames only, no vars/headers/body/query, masked, with links; legacy Kibana fallback.
import json
import sys

import app.core.langgraph.tools  # noqa: F401
from app.services.kibana_apm import KibanaError
from tests.pii import EMAIL, EMAIL_LOCAL, MASKED_EMAIL, NAME, PHONE, URL_TOKEN
from tests.zim.unit.apm_fakes import GROUP, SUB

MODULE = sys.modules["app.core.langgraph.tools.apm_tool.apm_error_detail"]
BASE = f"/internal/apm/services/zim-api/errors/{GROUP}"
END = "2026-11-28T14:30:00Z"


def error_doc():
    return {"error": {
        "@timestamp": "2026-11-28T14:20:00.000Z",
        "service": {"version": "1.2.3"},
        "trace": {"id": "4bf92f3577b34da6a3ce929d0e0e4736"},
        "transaction": {"id": "00f067aa0ba902b7", "name": "POST /v1/orders"},
        "http": {"request": {"method": "POST", "headers": {"Authorization": "Bearer x"}, "body": {"original": PHONE}},
                 "response": {"status_code": 500}},
        "url": {"path": "/v1/orders", "full": f"https://api/v1/orders?token={URL_TOKEN}"},
        "user": {"name": SUB, "email": EMAIL},
        "error": {"culprit": "OrdersService.create (src/orders/orders.service.ts)", "exception": [{
            "type": "TypeError", "message": f"Cannot read 'id' of undefined for {EMAIL}", "handled": False,
            "stacktrace": [
                {"filename": "node_modules/typeorm/x.js", "library_frame": True, "line": {"number": 1}},
                {"filename": "src/orders/orders.service.ts", "function": "create", "library_frame": False,
                 "line": {"number": 42, "context": "  const id = plan.id;"},
                 "context": {"pre": ["a", "b", "c"], "post": ["d", "e", "f"]}, "vars": {"name": NAME}},
            ]}]},
    }}


def test_sample_detail(kibana_setup):
    calls = kibana_setup({f"{BASE}/samples": {"errorSampleIds": ["abc123def"], "occurrencesCount": 7},
                          f"{BASE}/error/abc123def": error_doc()})
    out = MODULE.error_detail("zim-api", GROUP, 60, END)
    text = json.dumps(out)
    assert out["stack"] == [{"file": "src/orders/orders.service.ts", "line": 42, "function": "create",
                             "code": ["b", "c", "  const id = plan.id;", "d", "e"]}]
    assert out["more_frames"] == 1
    assert out["request"] == {"transaction": "POST /v1/orders", "method": "POST", "path": "/v1/orders", "status": 500}
    assert out["user_sub"] == SUB and out["type"] == "TypeError" and out["service_version"] == "1.2.3"
    assert out["occurrences_in_window"] == 7  # from the samples list
    for leaked in (f"{EMAIL_LOCAL}@", NAME, PHONE, URL_TOKEN, "Bearer"):
        assert leaked not in text
    assert "/app/apm/link-to/trace/4bf92f3577b34da6a3ce929d0e0e4736?" in out["links"]["trace"]
    assert all(c[1]["environment"] == "production" for c in calls)


def test_status_falls_back_to_the_transaction(kibana_setup):
    doc = error_doc()
    del doc["error"]["http"]
    kibana_setup({f"{BASE}/samples": {"errorSampleIds": ["abc123def"]},
                  f"{BASE}/error/abc123def": {**doc, "transaction": {"http": {"response": {"status_code": 500}}}}})
    assert MODULE.error_detail("zim-api", GROUP, 60, END)["request"]["status"] == 500


def test_user_falls_back_to_the_transaction(kibana_setup):
    doc = error_doc()
    del doc["error"]["user"]
    kibana_setup({f"{BASE}/samples": {"errorSampleIds": ["abc123def"]},
                  f"{BASE}/error/abc123def": {**doc, "transaction": {"user": {"name": SUB}}}})
    assert MODULE.error_detail("zim-api", GROUP, 60, END)["user_sub"] == SUB


def test_legacy_kibana_fallback(kibana_setup):
    kibana_setup({f"{BASE}/samples": KibanaError("Kibana's internal APM API changed (404 ...)"),
                  BASE: {**error_doc(), "occurrencesCount": 2}})
    out = MODULE.error_detail("zim-api", GROUP, 60, END)
    assert out["found"] and out["occurrences_in_window"] == 2


def test_no_sample(kibana_setup):
    kibana_setup({f"{BASE}/samples": {"errorSampleIds": []}})
    out = MODULE.error_detail("zim-api", GROUP, 60, END)
    assert out["found"] is False and GROUP in out["link"]


def test_other_errors_are_not_swallowed(kibana_setup):
    kibana_setup({f"{BASE}/samples": KibanaError("missing APM read permission (403)")})
    assert MODULE.apm_error_detail.invoke({"service": "zim-api", "group_id": GROUP}) == \
        "Error: missing APM read permission (403)"


def test_rejects_bad_ids(kibana_setup):
    kibana_setup({})
    assert "hex group_id" in MODULE.apm_error_detail.invoke({"service": "zim-api", "group_id": "../x"})
    kibana_setup({f"{BASE}/samples": {"errorSampleIds": ["../../x"]}})
    assert "unexpected error id" in MODULE.apm_error_detail.invoke({"service": "zim-api", "group_id": GROUP})


def _detail(kibana_setup, doc, samples=None, minutes=60):
    calls = kibana_setup({f"{BASE}/samples": samples if samples is not None else {"errorSampleIds": ["abc123def"]},
                          f"{BASE}/error/abc123def": doc})
    return MODULE.error_detail("zim-api", GROUP, minutes, END), calls


def test_log_stacktrace_fallback(kibana_setup):
    frame = {"filename": "src/x.ts", "function": "run", "line": {"number": 7}}
    out, _ = _detail(kibana_setup, {"error": {"error": {"log": {"message": f"failed for {EMAIL}", "stacktrace": [frame]}}}})
    assert out["stack"][0]["file"] == "src/x.ts" and out["message"] == f"failed for {MASKED_EMAIL}"


def test_all_library_frames_are_shown(kibana_setup):
    frames = [{"filename": f"node_modules/x{i}.js", "library_frame": True, "line": {"number": i}} for i in range(2)]
    out, _ = _detail(kibana_setup, {"error": {"error": {"exception": [{"type": "E", "stacktrace": frames}]}}})
    assert len(out["stack"]) == 2 and out["more_frames"] == 0


def test_caps_app_frames(kibana_setup):
    frames = [{"filename": f"src/f{i}.ts", "library_frame": False, "line": {"number": i}} for i in range(20)]
    out, _ = _detail(kibana_setup, {"error": {"error": {"exception": [{"type": "E", "stacktrace": frames}]}}})
    assert len(out["stack"]) == MODULE.MAX_FRAMES and out["more_frames"] == 5


def test_frame_abs_path_and_no_code(kibana_setup):
    out, _ = _detail(kibana_setup, {"error": {"error": {"exception": [{"stacktrace": [{"abs_path": "/app/src/a.ts",
                                                                                       "line": {"number": 3}}]}]}}})
    assert out["stack"] == [{"file": "/app/src/a.ts", "line": 3, "function": None, "code": None}]


def test_non_sub_user_is_dropped(kibana_setup):
    doc = error_doc()
    doc["error"]["user"] = {"name": EMAIL}
    out, _ = _detail(kibana_setup, doc)
    assert out["user_sub"] is None and f"{EMAIL_LOCAL}@" not in json.dumps(out)


def test_no_trace_id_no_trace_link(kibana_setup):
    doc = error_doc()
    del doc["error"]["trace"]
    out, _ = _detail(kibana_setup, doc)
    assert out["trace_id"] is None and "trace" not in out["links"]


def test_samples_without_ids_and_sample_without_doc(kibana_setup):
    assert _detail(kibana_setup, {}, samples={})[0]["found"] is False
    assert _detail(kibana_setup, {})[0]["found"] is False


def test_null_nested_transaction(kibana_setup):
    out, _ = _detail(kibana_setup, {**error_doc(), "transaction": {"transaction": None}})
    assert out["found"] is True


def test_transaction_name_is_masked(kibana_setup):
    doc = error_doc()
    doc["error"]["transaction"]["name"] = "GET /m2m/subscriptions/89000000000000009010"
    out, _ = _detail(kibana_setup, doc)
    assert "89000000000000009010" not in json.dumps(out)


def test_window_params_sent(kibana_setup):
    _, calls = _detail(kibana_setup, error_doc())
    assert calls[0][1]["start"] == "2026-11-28T13:30:00.000Z" and calls[0][1]["environment"] == "production"
