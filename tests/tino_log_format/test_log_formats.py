# Tests for learning log formats: the verifier's rules on small samples, saving and detection, and the tool's attempt limit inside a real graph run with a fake Claude.
import asyncio
import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from app.core.config import settings
from app.core.langgraph import graph
from app.core.langgraph.tools import analyze_log, propose_log_format, read_log_sample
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
    assert not report["ok"] and "Levels that aren't log levels: SSHD (3, first at line 1)" in report["problems"][0]


def test_a_mapping_cant_turn_a_field_into_a_level():
    fmt = LogFormat("ssh", r"(?P<timestamp>\w{3} \d+ \S+) \S+ (?P<level>\w+)\[\d+\]: (?P<message>.*)", "%b %d %H:%M:%S",
                    {"sshd": "INFO"})
    report = verify_format(fmt, SSH.splitlines())
    assert not report["ok"] and any("No line has a standard level" in p for p in report["problems"])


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


# --- logs whose unusual levels or errors only appear late ---

def late_log(errors_from: int = 3000, level: str = "ERROR") -> str:
    """Zookeeper-style lines: INFO and WARN only, then from line errors_from on, a few lines at another level."""
    lines = []
    for i in range(1, errors_from + 20):
        lvl = level if i >= errors_from and i % 5 == 0 else ("WARN" if i % 7 == 0 else "INFO")
        lines.append(f"2015-07-29 17:{i // 3600 % 60:02d}:{i // 60 % 60:02d},{i % 1000:03d} - {lvl:<5} [main:App@1] - step {i}")
    return "\n".join(lines) + "\n"


NARROW = r"(?P<timestamp>\S+ \S+) - (?P<level>INFO|WARN)\s+\[(?P<context>.*?)\] - (?P<message>.*)"
WIDE = r"(?P<timestamp>\S+ \S+) - (?P<level>\w+)\s+\[(?P<context>.*?)\] - (?P<message>.*)"
TS = "%Y-%m-%d %H:%M:%S,%f"


def test_a_pattern_that_drops_late_error_lines_is_rejected_with_the_line_number():
    report = verify_format(LogFormat("zk", NARROW, TS), late_log().splitlines())
    assert report["match_rate"] >= log_formats.MIN_MATCH_RATE  # passed before the guard, silently skipping the errors
    assert not report["ok"]
    assert "line 3000" in report["problems"][0] and "ERROR" in report["problems"][0]


def test_stack_trace_lines_dont_trip_the_guard():
    log = late_log(level="INFO") + "java.io.IOException: failed to write\n\tat org.App.run(App.java:12)\n"
    report = verify_format(LogFormat("zk", WIDE, TS), log.splitlines())
    assert report["ok"] and report["unmatched_records"] == 0


def test_an_unusual_late_level_names_its_first_line_and_a_mapping_fixes_it():
    lines = late_log(level="FAILURE").splitlines()
    report = verify_format(LogFormat("zk", WIDE, TS), lines)
    assert not report["ok"] and "FAILURE (4, first at line 3000)" in report["problems"][0]
    mapped = verify_format(LogFormat("zk", WIDE, TS, {"failure": "error"}), lines)
    assert mapped["ok"] and mapped["levels"]["ERROR"] == 4
    assert mapped["raw_levels"]["FAILURE"] == {"count": 4, "first_line": 3000}


@pytest.mark.parametrize("levels, problem", [
    ({"FAILURE": "BAD"}, "must map to one of"),
    ({"WARNING": "INFO"}, "already known levels"),
    ({"FAILURE": "INFO"}, "read like errors"),
    ({"FAILURE": "ERROR", "FINE": "DEBUG"}, "never uses: ['FINE']"),
])
def test_level_mappings_are_checked(levels, problem):
    report = verify_format(LogFormat("zk", WIDE, TS, levels), late_log(level="FAILURE").splitlines())
    assert not report["ok"] and any(problem in p for p in report["problems"])


def test_a_saved_mapping_is_used_by_analyze_log(tmp_path):
    (tmp_path / "logs" / "late.log").write_text(late_log(level="FAILURE"))
    result = json.loads(propose_log_format.invoke({"file_name": "late.log", "name": "late", "pattern": WIDE,
                                                   "timestamp_format": TS, "levels": {"FAILURE": "ERROR"},
                                                   "state": {"messages": []}}))
    assert result["ok"]
    assert json.loads((tmp_path / "log_formats" / "late.json").read_text())["levels"] == {"FAILURE": "ERROR"}
    evidence = json.loads(analyze_log.invoke({"file_name": "late.log"}))
    assert evidence["level_stats"]["ERROR"] == 4 and "FAILURE" not in evidence["level_stats"]


def test_the_varied_sample_shows_a_level_that_first_appears_late(tmp_path):
    (tmp_path / "logs" / "late.log").write_text(late_log())
    start = json.loads(read_log_sample.invoke({"file_name": "late.log", "lines": 20}))["lines"]
    varied = json.loads(read_log_sample.invoke({"file_name": "late.log", "lines": 20, "mode": "varied"}))["lines"]
    assert all("ERROR" not in item["line"] for item in start)
    assert {"line_number": 3000, "why": "column 4 is 'ERROR' on 4 lines"}.items() <= next(
        item for item in varied if item["line_number"] == 3000).items()
