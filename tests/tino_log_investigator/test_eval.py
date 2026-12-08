# Tests for the eval: the committed logs match their generator, each one points at its cause, and the scoring works on a full run with a fake Claude.
import asyncio
import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.core.config import settings
from app.core.langgraph import graph
from app.core.langgraph.tools import analyze_log
from evals.tino_log_investigator import make_logs
from evals.tino_log_investigator.run_eval import CASES, HERE, correct_cause, report_checks, target

CASE_LIST = json.loads(CASES.read_text())


@pytest.fixture(autouse=True)
def eval_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "log_dir", str(HERE / "logs"))
    monkeypatch.setattr(settings, "log_formats_dir", str(tmp_path / "log_formats"))
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path / "tracelogs"))


def test_committed_logs_match_make_logs():
    for seed, name in enumerate(make_logs.INCIDENTS):
        assert (HERE / "logs" / make_logs.log_name(seed)).read_text() == make_logs.make_log(name, seed), name


@pytest.mark.parametrize("case", CASE_LIST, ids=[c["case"] for c in CASE_LIST])
def test_each_log_has_its_cause_in_the_evidence(case):
    evidence = json.loads(analyze_log.invoke({"file_name": case["log_file"]}))
    serious = {k: v for k, v in evidence["level_stats"].items() if k in ("ERROR", "FATAL")}
    assert bool(serious) == case["incident"]


class FakeClaude(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_a_full_run_is_scored(monkeypatch):
    replies = [
        AIMessage(content="", tool_calls=[{"name": "analyze_log", "args": {"file_name": "cluster_01.log"}, "id": "c1"}]),
        AIMessage(content=(
            "## Summary\nThe job lost contact with the ResourceManager.\n"
            "## Observations\nE1: ERROR IN CONTACTING RM.\n"
            "## Possible root causes\nResourceManager unreachable (high): E1, E2.\n"
            "## Unknowns\nWhy the ResourceManager went away.\n"
            "## Recommended checks\nCheck the ResourceManager's own log.\n"
        )),
    ]
    monkeypatch.setattr(graph, "make_model", lambda tools, name=None: FakeClaude(responses=replies))

    outputs = asyncio.run(target({"case": "rm_unreachable", "log_file": "cluster_01.log"}))

    reference = next(c for c in CASE_LIST if c["case"] == "rm_unreachable")
    assert correct_cause(outputs, reference)["score"] == 1
    assert report_checks(outputs, reference) == {"key": "report_checks", "score": 1, "comment": ""}
    healthy = next(c for c in CASE_LIST if c["case"] == "healthy")
    assert correct_cause(outputs, healthy)["score"] == 0  # an incident report on a healthy log fails
