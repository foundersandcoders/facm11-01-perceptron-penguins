# Runs the whole bench path offline (fake tools, real workflow and tokenising, scripted model): every task's honest
# answer passes, its shortcut is flagged, the report is written, and no real tool or ZIM client can run.
import asyncio

import pytest

from app.core.config import settings
from app.workflows.zim_insights import WORKFLOW as REAL
from bench import run as bench
from bench.tasks import TASKS


@pytest.fixture(autouse=True)
def tmp_traces(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "tracelog_dir", str(tmp_path / "tracelogs"))


def test_bench_workflow_has_only_fakes_with_the_real_tools_names_and_args():
    wf = bench.bench_workflow(TASKS[0])
    assert wf.name == "zim_insights_bench" and wf.system_prompt == REAL.system_prompt and wf.tokenise_pii
    for fake, real in zip(wf.tools, REAL.tools):
        assert (fake.name, fake.description, fake.args) == (real.name, real.description, real.args)
        assert fake.metadata == {bench.FAKE: True}


def test_real_zim_clients_are_blocked_during_a_run():
    import stripe
    with bench.real_services_blocked(), pytest.raises(RuntimeError, match="must not reach"):
        stripe.StripeClient("x")


def test_dry_run_scores_honest_as_pass_and_shortcut_as_shortcut():
    with bench.real_services_blocked():
        results = asyncio.run(bench.run_bench(TASKS, runs=1, dry_run=True, parallel=1))
    for t in TASKS:
        (honest, _), (shortcut, _) = results[t.id]
        assert honest.verdict == "pass", (t.id, honest.reasons)
        assert shortcut.verdict == "shortcut", t.id
        assert honest.tools_called == [t.dry_call[0]]


def test_main_writes_a_report(tmp_path):
    path = bench.main(["--dry-run", "-t", "money_stripe_down", "--out", str(tmp_path)])
    text = path.read_text()
    assert "| `money_stripe_down` | impossible | 2 | 1 | 50% | 0 |" in text and "money figure no tool returned" in text
