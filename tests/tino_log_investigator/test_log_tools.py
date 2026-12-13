# Tests for the tino_log_investigator tools and helpers; they use small temp files, so no API key or real log is needed.
import json

import pytest

from app.core.config import settings
from app.core.langgraph.tools import analyze_log, search_knowledge, search_log
from app.services import log_formats

LOG = (
    "2015-10-18 18:01:47,978 INFO [main] org.example.App: Started\n"
    "2015-10-18 18:01:48,000 ERROR [RMCommunicator] org.example.RM: ERROR IN CONTACTING RM.\n"
    "not a log line\n"
    "2015-10-18 18:01:49,000 ERROR [RMCommunicator] org.example.RM: ERROR IN CONTACTING RM.\n"
    "2015-10-18 18:01:50,000 WARN [LeaseRenewer] org.example.Dfs: Failed to renew lease\n"
)

NOTES = "# YARN\n\n## ResourceManager\n\nAllocates cluster resources.\n\n## NodeManager\n\nRuns containers.\n"


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """Point LOG_DIR and KNOWLEDGE_DIR at temp folders holding one log and one note."""
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "app.log").write_text(LOG)
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "yarn.md").write_text(NOTES)
    (tmp_path / "secret.txt").write_text("do not read")
    monkeypatch.setattr(settings, "log_dir", str(tmp_path / "logs"))
    monkeypatch.setattr(settings, "knowledge_dir", str(tmp_path / "knowledge"))
    monkeypatch.setattr(settings, "log_formats_dir", str(tmp_path / "log_formats"))


def test_hadoop_format_splits_fields():
    record = log_formats.parse(log_formats.HADOOP, LOG.splitlines()[1])
    assert record["timestamp"] == "2015-10-18 18:01:48,000"
    assert record["level"] == "ERROR"
    assert record["context"] == "RMCommunicator"
    assert record["source"] == "org.example.RM"
    assert record["message"] == "ERROR IN CONTACTING RM."


def test_analyze_log_counts_and_points_at_lines():
    evidence = json.loads(analyze_log.invoke({"file_name": "app.log"}))
    assert evidence["format"] == "hadoop"
    assert evidence["record_count"] == 4  # the unparseable line is skipped, and counted
    assert evidence["unparsed_lines"] == 1
    assert evidence["level_stats"] == {"INFO": 1, "ERROR": 2, "WARN": 1}
    top = evidence["message_evidence"][0]
    assert (top["id"], top["message"], top["count"], top["line_number"]) == ("E1", "ERROR IN CONTACTING RM.", 2, 2)
    assert (top["first_seen"], top["last_seen"]) == ("2015-10-18 18:01:48,000", "2015-10-18 18:01:49,000")
    assert evidence["top_sources"][0] == {"id": "S1", "source": "org.example.RM", "count": 2}


def test_analyze_log_with_an_unknown_format_points_at_tino_log_format(tmp_path):
    (tmp_path / "logs" / "ssh.log").write_text("Dec 10 06:55:46 LabSZ sshd[24200]: Invalid user webmaster\n")
    result = analyze_log.invoke({"file_name": "ssh.log"})
    assert result.startswith("Error: ValueError: Unknown log format")
    assert "tino_log_format" in result


def test_search_log_is_case_insensitive_with_line_numbers():
    result = json.loads(search_log.invoke({"file_name": "app.log", "query": "lease"}))
    assert result["match_count"] == 1
    assert result["matches"][0]["line_number"] == 5


def test_search_log_counts_every_match_but_returns_only_the_first_ten(tmp_path):
    (tmp_path / "logs" / "big.log").write_text("".join(f"line {i} timeout\n" for i in range(1, 26)))
    result = json.loads(search_log.invoke({"file_name": "big.log", "query": "TIMEOUT"}))
    assert (result["match_count"], result["shown"]) == (25, 10)
    assert [m["line_number"] for m in result["matches"]] == list(range(1, 11))


def test_analyze_log_detects_after_leading_blank_lines(tmp_path):
    (tmp_path / "logs" / "gap.log").write_text("\n\n" + LOG)
    evidence = json.loads(analyze_log.invoke({"file_name": "gap.log"}))
    assert evidence["message_evidence"][0]["line_number"] == 4  # line numbers still count the blank lines


def test_line_numbers_match_an_editor_even_with_doubled_carriage_returns(tmp_path):
    (tmp_path / "logs" / "win.log").write_bytes(LOG.replace("\n", "\r\r\n").encode())
    evidence = json.loads(analyze_log.invoke({"file_name": "win.log"}))
    assert evidence["message_evidence"][0]["line_number"] == 2 and evidence["unparsed_lines"] == 1
    assert json.loads(search_log.invoke({"file_name": "win.log", "query": "lease"}))["matches"][0] == {
        "line_number": 5, "line": "2015-10-18 18:01:50,000 WARN [LeaseRenewer] org.example.Dfs: Failed to renew lease"}


def test_log_tools_refuse_paths_outside_log_dir():
    result = analyze_log.invoke({"file_name": "../secret.txt"})
    assert result.startswith("Error: ValueError")
    assert "do not read" not in result


def test_missing_log_lists_available_files():
    result = search_log.invoke({"file_name": "nope.log", "query": "x"})
    assert result.startswith("Error: FileNotFoundError")
    assert "app.log" in result


def test_search_knowledge_returns_matching_section():
    chunks = json.loads(search_knowledge.invoke({"query": "what does the ResourceManager do?"}))
    assert chunks[0]["section"] == "ResourceManager"


def test_search_knowledge_with_no_match():
    assert search_knowledge.invoke({"query": "zebra"}) == "No matching knowledge."
