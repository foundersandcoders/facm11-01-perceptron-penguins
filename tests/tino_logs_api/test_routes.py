# Tests for the /tino routes: safe uploads, the log list, an investigation returning checks and evidence, and learning a format, all with a fake Claude.
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.core.langgraph import graph
from app.main import app

HADOOP = (
    "2015-10-18 18:01:47,978 INFO [main] org.example.App: Started\n"
    "2015-10-18 18:01:48,000 ERROR [RMCommunicator] org.example.RM: ERROR IN CONTACTING RM.\n"
    "2015-10-18 18:01:49,000 ERROR [RMCommunicator] org.example.RM: ERROR IN CONTACTING RM.\n"
)
ZOOKEEPER = (
    "2015-07-29 17:41:44,747 - INFO  [QuorumPeer[myid=1]/0:0:0:0:0:0:0:0:2181:FastLeaderElection@774] - Notification time out: 3200\n"
    "2015-07-29 19:04:29,071 - WARN  [SendWorker:188978561024:QuorumCnxManager$SendWorker@688] - Send worker leaving thread\n"
)
REPORT = (
    "## Summary\nThe job lost the ResourceManager.\n## Observations\nE1 at line 2.\n"
    "## Possible root causes\nResourceManager unreachable (high): E1.\n## Unknowns\nWhy.\n## Recommended checks\nThe RM log.\n"
)


class FakeClaude(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "app.log").write_text(HADOOP)
    monkeypatch.setattr(settings, "log_dir", str(tmp_path / "logs"))
    monkeypatch.setattr(settings, "log_formats_dir", str(tmp_path / "log_formats"))
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path / "tracelogs"))
    return TestClient(app)


def fake_claude(monkeypatch, replies):
    monkeypatch.setattr(graph, "make_model", lambda tools, name=None: FakeClaude(responses=replies))


def test_the_page_is_served(client):
    page = client.get("/api/v1/tino/ui")
    assert page.status_code == 200 and "Log Investigator" in page.text


def test_list_logs_with_their_format(client):
    assert client.get("/api/v1/tino/logs").json() == [
        {"file_name": "app.log", "size_bytes": len(HADOOP), "lines": 3, "format": "hadoop", "note": None}]


def test_upload_detects_an_unknown_format(client, tmp_path):
    response = client.post("/api/v1/tino/logs", json={"file_name": "zk.log", "content": ZOOKEEPER})
    assert response.status_code == 201
    assert response.json()["format"] is None
    assert (tmp_path / "logs" / "zk.log").read_text() == ZOOKEEPER


@pytest.mark.parametrize("name", ["../evil.log", ".hidden", "a/b.log", "x" * 81])
def test_upload_refuses_unsafe_names(client, name):
    assert client.post("/api/v1/tino/logs", json={"file_name": name, "content": "x"}).status_code == 422


def test_upload_refuses_binary_and_overwrites(client):
    assert client.post("/api/v1/tino/logs", json={"file_name": "bin.log", "content": "a\x00b"}).status_code == 422
    assert client.post("/api/v1/tino/logs", json={"file_name": "app.log", "content": "x"}).status_code == 409


def test_upload_keeps_crlf_line_endings_as_sent(client, tmp_path):
    client.post("/api/v1/tino/logs", json={"file_name": "crlf.log", "content": HADOOP.replace("\n", "\r\n")})
    assert (tmp_path / "logs" / "crlf.log").read_bytes() == HADOOP.replace("\n", "\r\n").encode()
    assert client.get("/api/v1/tino/logs").json()[1]["lines"] == 3


def test_upload_removes_a_few_stray_nul_bytes(client, tmp_path):
    content = HADOOP + "\x00" * 5 + HADOOP * 20
    result = client.post("/api/v1/tino/logs", json={"file_name": "crash.log", "content": content}).json()
    assert result["format"] == "hadoop" and result["note"].startswith("Removed 5 stray NUL bytes")
    assert "\x00" not in (tmp_path / "logs" / "crash.log").read_text()


@pytest.mark.parametrize("content, kind", [
    ("HealthApp.log" + "\x00" * 244 + "ustar\x0000" + "\x00" * 50 + HADOOP, "tar"),
    ("\x1f\ufffd\x08\x00rest", "gzip"),
    ("PK\x03\x04rest", "zip"),
])
def test_upload_names_an_archive_instead_of_calling_it_binary(client, content, kind):
    response = client.post("/api/v1/tino/logs", json={"file_name": "x.log", "content": content})
    assert response.status_code == 422 and f"{kind} archive" in response.json()["detail"]


def test_the_upload_limit_is_a_setting_the_page_reads(client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    assert client.get("/api/v1/tino/config").json() == {"max_upload_mb": 1}
    too_big = client.post("/api/v1/tino/logs", json={"file_name": "big.log", "content": "x" * 1_000_001})
    assert too_big.status_code == 422 and "1 MB" in too_big.json()["detail"]
    assert client.post("/api/v1/tino/logs", json={"file_name": "ok.log", "content": "x" * 1_000_000}).status_code == 201


def test_investigate_shows_the_evidence_the_run_measured_without_parsing_again(client, monkeypatch):
    fake_claude(monkeypatch, [
        AIMessage(content="", tool_calls=[{"name": "analyze_log", "args": {"file_name": "app.log"}, "id": "c1"}]),
        AIMessage(content=REPORT),
    ])
    import app.api.v1.tino_logs as routes
    monkeypatch.setattr(routes, "build_evidence", lambda path: pytest.fail("the file was parsed a second time"))
    assert client.post("/api/v1/tino/investigate", json={"file_name": "app.log"}).json()["evidence"]["record_count"] == 3


def test_investigate_returns_the_report_its_checks_and_the_evidence(client, monkeypatch):
    fake_claude(monkeypatch, [
        AIMessage(content="", tool_calls=[{"name": "analyze_log", "args": {"file_name": "app.log"}, "id": "c1"}]),
        AIMessage(content=REPORT),
    ])
    result = client.post("/api/v1/tino/investigate", json={"file_name": "app.log"}).json()
    assert result["checks_passed"] and result["checks"] == []
    assert result["evidence"]["message_evidence"][0]["id"] == "E1"
    assert result["answer"] == REPORT and result["trace_file"].endswith(".md")


def test_investigate_reports_failed_checks(client, monkeypatch):
    fake_claude(monkeypatch, [
        AIMessage(content="", tool_calls=[{"name": "analyze_log", "args": {"file_name": "app.log"}, "id": "c1"}]),
        AIMessage(content=REPORT.replace("E1.\n## Unknowns", "E1, 57 times.\n## Unknowns")),
    ])
    result = client.post("/api/v1/tino/investigate", json={"file_name": "app.log"}).json()
    assert not result["checks_passed"]
    assert result["checks"] == ["Numbers that appear in no tool result: [57]"]


def test_investigate_a_missing_log_is_404(client):
    assert client.post("/api/v1/tino/investigate", json={"file_name": "nope.log"}).status_code == 404


def test_learn_format_saves_it_and_the_log_becomes_readable(client, monkeypatch):
    client.post("/api/v1/tino/logs", json={"file_name": "zk.log", "content": ZOOKEEPER})
    proposal = {"file_name": "zk.log", "name": "zookeeper",
                "pattern": r"(?P<timestamp>\S+ \S+) - (?P<level>[A-Z]+)\s+\[(?P<context>.*?)\] - (?P<message>.*)",
                "timestamp_format": "%Y-%m-%d %H:%M:%S,%f"}
    fake_claude(monkeypatch, [
        AIMessage(content="", tool_calls=[{"name": "propose_log_format", "args": proposal, "id": "c1"}]),
        AIMessage(content="## Result\nLEARNED zookeeper"),
    ])
    result = client.post("/api/v1/tino/learn-format", json={"file_name": "zk.log"}).json()
    assert result["learned"] == "zookeeper"
    assert result["log"]["format"] == "zookeeper"
