"""Exercise the real FastAPI route and shared graph without a network or live credentials."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.langgraph import graph
from app.main import app
from app.workflows import WORKFLOWS
from app.workflows.rakesh_doc_intel import WORKFLOW
from app.workflows.rakesh_doc_intel.tools import list_inbox, read_document, record_document, write_digest
from tests.conftest import FakeModel, ai

URL = "/api/v1/workflows/rakesh_doc_intel/runs"


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DOC_INTEL_REPORT_SUBDIR", raising=False)
    root = tmp_path / "doc_intel_inbox"
    root.mkdir()
    (root / "ok.txt").write_text("local document")
    (tmp_path / "foreign.txt").write_text("outside sentinel")
    return root


def test_same_boundary_for_listing_reading_and_recording(inbox):
    outside = inbox.parent / "foreign.txt"
    (inbox / "alias.txt").symlink_to(outside)
    (inbox / "hard.txt").hardlink_to(outside)
    (inbox / "parent").symlink_to(inbox.parent)
    (inbox / "architecture.md").write_text("shared application guide")
    (inbox / "source.py").write_text("source")
    (inbox / "docker-compose.yml").write_text("config")
    (inbox / ".reports").mkdir()
    (inbox / ".reports/_digest.md").write_text("previous docker run")
    (inbox / "_digest.md").write_text("previous local run")
    assert list_inbox.invoke({}) == "ok.txt (14 bytes)"
    for path in ["../foreign.txt", str(outside), "alias.txt", "hard.txt", "parent/foreign.txt",
                 "architecture.md", "source.py", "docker-compose.yml", ".reports/_digest.md", "_digest.md", str(inbox / "ok.txt")]:
        assert read_document.invoke({"path": path}).startswith("Error:")
        result = record_document.func("id", path, "classified", "text", "test", "unknown")
        assert isinstance(result, str) and result.startswith("Error:")


def test_digest_does_not_follow_links(inbox, monkeypatch):
    outside = inbox.parent / "foreign.txt"
    (inbox / "_digest.md").symlink_to(outside)
    write_digest.invoke({"content": "report"})
    assert outside.read_text() == "outside sentinel"
    monkeypatch.setenv("DOC_INTEL_REPORT_SUBDIR", "true")
    (inbox / ".reports").symlink_to(inbox.parent)
    assert write_digest.invoke({"content": "report"}).startswith("Error:")
    assert not (inbox.parent / "_digest.md").exists()


def test_redirected_inbox_fails_closed(inbox):
    inbox.rename("other")
    inbox.symlink_to("other")
    assert list_inbox.invoke({}).startswith("Error:")
    assert read_document.invoke({"path": "ok.txt"}).startswith("Error:")
    assert write_digest.invoke({"content": "report"}).startswith("Error:")


def call(name, ident, **args):
    return {"name": name, "id": ident, "args": args}


def test_endpoint_isolated(inbox, monkeypatch):
    # Leave the real router in place, but make all foreign workflows unavailable.
    for name in list(WORKFLOWS):
        if name != WORKFLOW.name:
            monkeypatch.delitem(WORKFLOWS, name)
    own = {"list_inbox", "read_document", "record_document", "calculate_sla", "write_digest"}
    assert {tool.name for tool in WORKFLOW.tools} == own
    assert all(tool.func.__module__.startswith("app.workflows.rakesh_doc_intel.tools.") for tool in WORKFLOW.tools)
    bound = []
    model = FakeModel([
        ai(tool_calls=[call("list_inbox", "a"), call("read_document", "b", path="ok.txt")]),
        ai(tool_calls=[call("read_document", "c", path="../foreign.txt"),
                       call("db_query", "d"), call("run_shell", "e"), call("stripe_lookup_customer", "f")]),
        ai(tool_calls=[call("write_digest", "g", content="local report")]),
        ai("done"),
    ])

    def capture(tools, model_name=None):
        bound.extend(t.name for t in tools)
        return model

    monkeypatch.setattr(graph, "make_model", capture)
    response = TestClient(app).post(URL, json={"prompt": "Inspect the inbox"})
    assert response.status_code == 200
    result = response.json()
    assert result["workflow"] == "rakesh_doc_intel" and result["status"] == "succeeded", result
    assert set(bound) == own | {"read_result", "search_result"}
    messages = {m.tool_call_id: m for m in model.seen if hasattr(m, "tool_call_id")}
    assert messages["b"].content == "local document"
    assert messages["c"].content.startswith("Error:")
    assert all(messages[key].status == "error" for key in "def")
    assert "outside sentinel" not in str(model.history)
    assert (inbox / "_digest.md").read_text() == "local report"
    assert Path(result["trace_file"]).parent.name == WORKFLOW.name


def test_result_cache_does_not_cross_requests(inbox, fake_claude):
    (inbox / "large.txt").write_text("first-run-only " * 2500)
    model, _ = fake_claude([
        ai(tool_calls=[call("read_document", "a", path="large.txt")]),
        ai(tool_calls=[call("read_result", "b", result_id="r1", chunk=1)]),
        ai("done"),
        ai(tool_calls=[call("read_result", "c", result_id="r1", chunk=1)]),
        ai("done"),
    ])
    client = TestClient(app)
    assert client.post(URL, json={}).json()["status"] == "succeeded"
    assert "first-run-only" in str(model.seen)
    assert client.post(URL, json={}).json()["status"] == "succeeded"
    assert "first-run-only" not in str(model.seen)
    assert model.seen[-1].content.startswith("Error:")
