import pymupdf
import pytest
from docx import Document
from pydantic import ValidationError

from app.workflows.rakesh_doc_intel.readers import tessdata_dir
from app.workflows.rakesh_doc_intel.schemas import Contract, Incident, Invoice, Log
from app.workflows.rakesh_doc_intel.tools import calculate_sla, read_document, record_document, write_digest
from app.workflows.rakesh_doc_intel.workflow import WORKFLOW
from tests.conftest import ai


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.delenv("DOC_INTEL_REPORT_SUBDIR", raising=False)
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "doc_intel_inbox"
    folder.mkdir()
    return folder


def read(name):
    return read_document.invoke({"path": name})


def test_readers(inbox):
    (inbox / "note.md").write_text("Hello")
    assert read("note.md") == "Hello"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Service agreement")
        pdf.save(inbox / "sample.pdf")
    assert read("sample.pdf") == "Service agreement"
    doc = Document()
    doc.add_paragraph("Invoice")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "4800 GBP"
    doc.save(inbox / "invoice.docx")
    assert read("invoice.docx") == "Invoice\n4800 GBP"


@pytest.mark.skipif(not tessdata_dir(), reason="requires local Tesseract")
def test_real_ocr(inbox):
    with pymupdf.open() as source:
        page = source.new_page(width=500, height=120)
        page.insert_text((30, 70), "INVOICE 4800", fontsize=40)
        png = page.get_pixmap().tobytes("png")
    (inbox / "invoice.png").write_bytes(png)
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=500, height=120)
        page.insert_image(page.rect, stream=png)
        pdf.save(inbox / "scan.pdf")
    assert "4800" in read("invoice.png")
    assert "4800" in read("scan.pdf")


@pytest.mark.parametrize("name", ["bad.pdf", "bad.docx", "bad.jpg", "bad.txt"])
def test_bad_file(inbox, name):
    (inbox / name).write_bytes(b"\xff\x00")
    assert read(name).startswith("Error:")


def test_confined(inbox):
    (inbox.parent / "private").write_text("secret")
    (inbox / "link.txt").symlink_to(inbox.parent / "private")
    for path in ["../private", "link.txt"]:
        assert "outside" in read(path)


@pytest.mark.parametrize("schema,fields", [
    (Invoice, dict(invoice_number="1", vendor="V", amount="bad", currency="GBP")),
    (Incident, dict(id="1", severity="high", duration_minutes=-1)),
    (Contract, dict(parties=[])),
    (Log, dict(service="payments", error_count=-1)),
])
def test_invalid_fields(schema, fields):
    with pytest.raises(ValidationError):
        schema.model_validate(fields)


def test_processing_validation(inbox):
    (inbox / "a.txt").touch()
    args = dict(path="a.txt", handler="incident", summary="outage", content_type="text")
    assert record_document.func("1", **args, status="classified").update["documents"]["a.txt"]["extracted"] == {}
    assert "Invalid extraction" in record_document.func("2", **args, status="processed")
    incident = dict(id="INC", severity="SEV-1", started_at="2026-11-18T14:02Z", resolved_at="2026-11-18T14:49Z")
    result = record_document.func("3", **args, status="processed", extracted=incident)
    assert result.update["documents"]["a.txt"]["extracted"]["duration_minutes"] == 47


@pytest.mark.parametrize("minutes,expected", [
    (43, "0% = 0.00"), (47, "10% = 480.00"), (216, "10% = 480.00"),
    (217, "25% = 1200.00"), (-1, "Error:"), (43201, "Error:"),
])
def test_nimbus_credit(minutes, expected):
    result = calculate_sla.invoke(dict(year=2026, month=11, downtime_minutes=minutes, hosting_fee="4800"))
    assert expected in result


async def test_workflow_privacy(inbox, fake_claude):
    email = "person@example.com"
    token = "<EMAIL_1@example.com>"
    (inbox / "a.txt").write_text(email)
    model, _ = fake_claude([
        ai(tool_calls=[dict(name="read_document", id="1", args={"path": "a.txt"})]),
        ai(tool_calls=[dict(name="record_document", id="2", args=dict(
            path="a.txt", handler="invoice", summary=token, status="processed", content_type="text",
            extracted=dict(invoice_number="123", vendor=token, currency="GBP", amount="4800"),
        ))]),
        ai(tool_calls=[dict(name="write_digest", id="3", args={"content": token})]),
        ai("done"),
    ])
    state, trace = await WORKFLOW.run()
    assert state["documents"]["a.txt"]["extracted"]["vendor"] == token
    assert (inbox / "_digest.md").read_text() == token
    assert token in str(model.history[1])
    assert email not in str(model.history)
    assert email not in trace.path.read_text()


def test_read_only_inbox_mode(inbox, monkeypatch):
    (inbox / ".reports").mkdir()
    monkeypatch.setenv("DOC_INTEL_REPORT_SUBDIR", "true")
    write_digest.invoke({"content": "summary"})
    assert not (inbox / "_digest.md").exists()
    assert (inbox.parent / "doc_intel_inbox/.reports/_digest.md").read_text() == "summary"
