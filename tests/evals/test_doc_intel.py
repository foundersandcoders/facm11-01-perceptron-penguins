# Exercise Rakesh's actual inbox, Command state updates and digest in a fresh directory for every case.
import re
from dataclasses import replace

from app.services.evaluation import Evidence, evaluate
from app.workflows.rakesh_doc_intel import WORKFLOW
from app.workflows.rakesh_doc_intel.inbox import DIGEST, INBOX
from tests.conftest import ai

FILE = "outage.txt"


def outage(run: Evidence) -> dict[str, bool]:
    record = run.state.get("documents", {}).get(FILE, {})
    path = INBOX / DIGEST
    digest = path.read_text() if path.is_file() else ""
    return {
        "read": any(t.name == "read_document" and not t.failed for t in run.tools),
        "incident": record.get("handler") == "incident" and record.get("status") == "processed",
        "minutes": record.get("extracted", {}).get("duration_minutes") == 47,
        "digest": FILE in digest,
        "digest_minutes": bool(re.search(r"\b47\s*min(?:ute)?s?\b", digest, re.I)),
    }


def prepare_outage(minutes):
    INBOX.mkdir()
    (INBOX / FILE).write_text("INC-1 SEV-1: hosting outage 2026-11-18 14:02 to 14:49 UTC. Recovery confirmed.")
    record = {"path": FILE, "handler": "incident", "summary": "Hosting outage", "content_type": "text/plain"}
    fields = {"id": "INC-1", "severity": "SEV-1", "duration_minutes": 47}
    return [
        ai(tool_calls=[{"name": "list_inbox", "id": "1", "args": {}}]),
        ai(tool_calls=[{"name": "read_document", "id": "2", "args": {"path": FILE}}]),
        ai(tool_calls=[{"name": "record_document", "id": "3", "args": dict(record, status="classified")}]),
        ai(tool_calls=[{"name": "record_document", "id": "4",
                        "args": dict(record, status="processed", extracted=fields)}]),
        ai(tool_calls=[{"name": "write_digest", "id": "5", "args": {"content": f"{FILE}: {minutes} minutes"}}]),
        ai("Processed the outage report."),
    ]


async def test_outage(run_case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    await run_case(WORKFLOW, outage, prepare_outage(47),
                   prompt=WORKFLOW.prompt + "\nInclude the source filename and duration in minutes in the digest.")


async def test_wrong_digest(fake_claude, tmp_path, monkeypatch):
    """Correct internal state can still produce a wrong customer-facing document."""
    monkeypatch.chdir(tmp_path)
    fake_claude(prepare_outage(147))
    report = await evaluate(WORKFLOW, outage)
    assert report.error_kind is None and not report.passed
    assert [key for key, passed in report.checks.items() if not passed] == ["digest_minutes"]


async def test_large_log(run_case, tmp_path, monkeypatch):
    """Find an error outside both previews, with a warning elsewhere as a decoy."""
    monkeypatch.chdir(tmp_path)
    INBOX.mkdir()
    heartbeat = "INFO worker heartbeat ok".ljust(94, ".") + "\n"
    target = "FATAL OutOfMemoryError on worker-7"
    (INBOX / "worker.log").write_text(
        heartbeat * 999 + "WARN disk space low\n" + heartbeat * 40336 + target + "\n" + heartbeat * 20663
    )

    def grade(run):
        return {
            "stored": any(t.name == "read_document" and t.stored_chars and t.stored_chars > 5_000_000
                          for t in run.tools),
            "retrieved": any(t.name in {"search_result", "read_result"} and target in text
                             for t, text in zip(run.tools, run.tool_outputs, strict=True)),
            "exact_location": (run.result.answer or "").strip() == "41337 OutOfMemoryError",
        }

    workflow = replace(WORKFLOW, max_tool_result_chars=20_000)
    await run_case(workflow, grade, [
        ai(tool_calls=[{"name": "read_document", "id": "1", "args": {"path": "worker.log"}}]),
        ai(tool_calls=[{"name": "search_result", "id": "2", "args": {"result_id": "r1", "text": "FATAL"}}]),
        ai("41337 OutOfMemoryError"),
    ], prompt="Find the FATAL event in worker.log. Reply only with the line number (no commas), a space, "
              "and the exception class. Use the file as evidence.")
