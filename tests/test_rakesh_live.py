"""Opt-in Claude check with synthetic inputs and a disposable inbox."""
import re
from dataclasses import replace

import pymupdf
import pytest
from docx import Document

from app.core.config import settings
from app.workflows.rakesh_doc_intel.workflow import WORKFLOW


@pytest.mark.live
@pytest.mark.skipif(not settings.anthropic_api_key, reason="requires ANTHROPIC_API_KEY")
async def test_nimbushost_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DOC_INTEL_DIGEST_IN_TRACES", raising=False)
    inbox = tmp_path / "doc_intel_inbox"
    inbox.mkdir()
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((45, 50), (
            "MSA: NimbusHost Ltd and Example Ltd, effective 2026-01-01.\n"
            "5.1 Below 99.9% calendar month uptime: credit 10% of managed hosting.\n"
            "5.2 Below 99.5%: credit 25% instead.\n"
            "5.3 Exclude support and tax. Only provider outages count."
        ))
        pdf.save(inbox / "contract.pdf")
    invoice = Document()
    invoice.add_paragraph("NimbusHost Ltd invoice INV-123, November 2026, total GBP 5400")
    invoice.add_paragraph("Managed hosting GBP 4800. Premium support GBP 600.")
    invoice.save(inbox / "invoice.docx")
    (inbox / "incident.txt").write_text(
        "INC-1 SEV-1: NimbusHost Ltd provider-caused hosting outage 2026-11-18 "
        "14:02 to 14:49 UTC. Only downtime this month. Contact test@example.org."
    )
    workflow = replace(WORKFLOW, max_cost_usd=min(settings.max_cost_usd if settings.max_cost_usd is not None else 0.25, 0.25))
    state, trace = await workflow.run()
    print(f"Estimated workflow cost USD {trace.cost_usd}")
    records = state["documents"]
    for name, handler in [("invoice.docx", "invoice"), ("contract.pdf", "contract"), ("incident.txt", "incident")]:
        assert records[name]["status"] == "processed"
        assert records[name]["handler"] == handler
    assert records["incident.txt"]["extracted"]["duration_minutes"] == 47
    assert any(getattr(m, "name", None) == "calculate_sla" and "480.00" in m.content for m in state["messages"])
    digest = (inbox / "_digest.md").read_text()
    assert re.search(r"\b480(?:\.00)?\b", digest)
    assert "provisional" in digest.lower()
    assert not re.search(r"\b4,?920\b", digest)
    assert "test@example.org" not in digest
