# Tests _invoice: status, amounts and retry count, with a dashboard link but never the public hosted invoice URL or PDF.
import json

from .conftest import INVOICE, PII


def test_maps_fields_and_link(mod):
    assert mod._invoice("acct_Z", dict(INVOICE)) == {
        "id": "in_1",
        "number": "INV-0001",
        "status": "open",
        "amount_due": 1299,
        "amount_paid": 0,
        "currency": "gbp",
        "attempt_count": 2,
        "created": "2023-11-14T22:13:20+00:00",
        "link": "https://dashboard.stripe.com/acct_Z/invoices/in_1",
    }


def test_no_public_links_or_email(mod):
    out = json.dumps(mod._invoice("acct_Z", dict(INVOICE)))
    assert "hosted_invoice_url" not in out and "invoice_pdf" not in out
    for secret in PII:
        assert secret not in out


def test_draft_invoice_without_number(mod):
    out = mod._invoice("acct_Z", {**INVOICE, "status": "draft", "number": None})
    assert out["status"] == "draft" and out["number"] is None
