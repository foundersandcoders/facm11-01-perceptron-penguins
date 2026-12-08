# Tests for learning log formats: the verifier's rules on small samples, saving and detection, and the tool's attempt limit inside a real graph run with a fake Claude.
import asyncio
import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from app.core.config import settings
from app.core.langgraph import graph
from app.core.langgraph.tools import analyze_log, propose_log_format
from app.services import log_formats
from app.services.log_formats import LogFormat, verify_format
from app.workflows.tino_log_format import WORKFLOW

ZOOKEEPER = (
    "2015-07-29 17:41:44,747 - INFO  [QuorumPeer[myid=1]/0:0:0:0:0:0:0:0:2181:FastLeaderElection@774] - Notification time out: 3200\n"
    "2015-07-29 19:04:12,394 - INFO  [/10.10.34.11:3888:QuorumCnxManager$Listener@493] - Received connection request /10.10.34.11:45307\n"
    "2015-07-29 19:04:29,071 - WARN  [SendWorker:188978561024:QuorumCnxManager$SendWorker@688] - Send worker leaving thread\n"
    "2015-07-29 19:04:29,079 - ERROR [RecvWorker:188978561024:QuorumCnxManager$RecvWorker@765] - Interrupting SendWorker\n"
)
GOOD = {
    "name": "zookeeper",
    "pattern": r"(?P<timestamp>\S+ \S+) - (?P<level>[A-Z]+)\s+\[(?P<context>.*?)\] - (?P<message>.*)",
    "timestamp_format": "%Y-%m-%d %H:%M:%S,%f",
}
SSH = "Dec 10 06:55:46 LabSZ sshd[24200]: Invalid user webmaster from 173.234.31.186\n" * 3


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "zk.log").write_text(ZOOKEEPER)
    (tmp_path / "logs" / "ssh.log").write_text(SSH)
    monkeypatch.setattr(settings, "log_dir", str(tmp_path / "logs"))
    monkeypatch.setattr(settings, "log_formats_dir", str(tmp_path / "log_formats"))
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path / "tracelogs"))


def lines():
    return ZOOKEEPER.splitlines()


def test_a_correct_format_passes():
    report = verify_format(LogFormat(**GOOD), lines())
    assert report["ok"], report["problems"]
    assert report["levels"] == {"INFO": 2, "WARN": 1, "ERROR": 1}


def test_invalid_regex():
    report = verify_format(LogFormat("x", "(?P<timestamp>", "%Y"), lines())
    assert not report["ok"] and "valid regex" in report["problems"][0]


def test_missing_and_unknown_groups():
    report = verify_format(LogFormat("x", r"(?P<when>\S+ \S+) - (?P<message>.*)", "%Y"), lines())
    assert "Missing named groups: ['level', 'timestamp']" in report["problems"][0]
    assert "Unknown named groups: ['when']" in report["problems"][1]


def test_too_few_lines_match():
    pattern = GOOD["pattern"].replace("[A-Z]+", "(?:INFO|WARN)")  # misses the ERROR line
    report = verify_format(LogFormat("x", pattern, GOOD["timestamp_format"]), lines())
    assert "Only 3 of 4 lines match" in report["problems"][0]
    assert report["unmatched_examples"][0]["line_number"] == 4


def test_a_field_that_isnt_a_level_is_rejected():
    fmt = LogFormat("ssh", r"(?P<timestamp>\w{3} \d+ \S+) \S+ (?P<level>\w+)\[\d+\]: (?P<message>.*)", "%b %d %H:%M:%S")
    report = verify_format(fmt, SSH.splitlines())
    assert not report["ok"] and "Levels that aren't log levels: {'SSHD': 3}" in report["problems"][0]


def test_wrong_timestamp_format():
    report = verify_format(LogFormat(**{**GOOD, "timestamp_format": "%d/%m/%Y %H:%M"}), lines())
    assert "4 timestamps don't parse" in report["problems"][0]


def test_timestamps_going_backwards():
    report = verify_format(LogFormat(**GOOD), list(reversed(lines())))
    assert "timestamps go backwards" in report["problems"][0]


def test_level_aliases():
    assert log_formats.normalise_level("warning") == "WARN"
    assert log_formats.normalise_level("notice") == "INFO"


def test_proposing_a_good_format_saves_it_and_analyze_log_can_then_read_the_file():
    assert analyze_log.invoke({"file_name": "zk.log"}).startswith("Error: ValueError: Unknown log format")
    result = json.loads(propose_log_format.invoke({"file_name": "zk.log", **GOOD, "state": {"messages": []}}))
    assert result["ok"] and result["saved_as"].endswith("zookeeper.json")
    assert result["attempts_left"] == 2
    evidence = json.loads(analyze_log.invoke({"file_name": "zk.log"}))
    assert evidence["format"] == "zookeeper"
    assert evidence["level_stats"] == {"INFO": 2, "WARN": 1, "ERROR": 1}


def test_a_rejected_format_is_not_saved():
    result = json.loads(propose_log_format.invoke(
        {"file_name": "ssh.log", "name": "ssh", "pattern": r"(?P<timestamp>.*?) (?P<level>\S+) (?P<message>.*)",
         "timestamp_format": "%b", "state": {"messages": []}}))
    assert not result["ok"] and "saved_as" not in result
    assert "ssh" not in log_formats.load_formats()


def test_built_in_names_and_bad_names_are_refused():
    for name in ("hadoop", "../evil"):
        result = propose_log_format.invoke({"file_name": "zk.log", **GOOD, "name": name, "state": {"messages": []}})
        assert result.startswith("Error: ValueError")


class FakeClaude(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_the_tool_stops_claude_after_three_attempts(monkeypatch):
    bad = {"file_name": "ssh.log", "name": "ssh", "pattern": r"(?P<timestamp>\S+) (?P<level>\S+) (?P<message>.*)",
           "timestamp_format": "%b"}
    replies = [AIMessage(content="", tool_calls=[{"name": "propose_log_format", "args": bad, "id": f"c{i}"}])
               for i in range(4)]
    replies.append(AIMessage(content="## Result\nESCALATED: no log level."))
    monkeypatch.setattr(graph, "make_model", lambda tools, name=None: FakeClaude(responses=replies))

    state, _ = asyncio.run(WORKFLOW.run("learn ssh.log"))

    results = [m.content for m in state["messages"] if isinstance(m, ToolMessage)]
    assert [json.loads(r)["attempts_left"] for r in results[:3]] == [2, 1, 0]
    assert results[3].startswith("Error: all 3 attempts are used up")
