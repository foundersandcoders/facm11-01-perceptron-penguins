# Fakes for mixpanel_metric: a small made-up catalogue with business metrics (no real event data), and a recorder for the
# confidence log lines.
import json

import pytest

from app.services import confidence
from app.services import mixpanel_semantic as ms

CATALOGUE = {
    "events": [
        {"event": "Purchase Completed", "projects": ["app_one"], "business": "A plan was purchased in the app.",
         "meaning": "paid and validated", "caveats": "A PROCESSING order also counts."},
        {"event": "Purchase Completed", "projects": ["app_four"], "business": "A business customer's purchase was paid.",
         "meaning": "paid (server-side)"},
        {"event": "DISCOUNT_PURCHASE_<code>", "projects": ["app_one"], "business": "A plan was bought with a discount code.",
         "meaning": "one event per code"},
    ],
    "metrics": [
        {"metric": "plans_purchased", "name": "Plans purchased", "meaning": "Each one is a plan bought.",
         "also": "Add new Stripe subscriptions.",
         "counts": [{"project": "app_one", "event": "Purchase Completed"},
                    {"project": "app_four", "event": "Purchase Completed"}]},
        {"metric": "discounts_used", "name": "Discounts used", "meaning": "Each one is a checkout with a discount.",
         "counts": [{"project": "app_one", "event_prefix": "DISCOUNT_PURCHASE_"},
                    {"project": "app_one", "event": "Purchase Completed", "where": {"property": "discounted", "equals": True}},
                    {"project": "app_two", "event": "Purchase Completed"}]},
    ],
}


@pytest.fixture
def metric_catalogue(tmp_path, monkeypatch):
    path = tmp_path / "mixpanel-semantic.json"
    path.write_text(json.dumps(CATALOGUE))
    monkeypatch.setattr(ms, "CATALOGUE_PATH", path)
    monkeypatch.setattr(ms, "_cache", {"mtime": None, "catalogue": None, "event_vectors": None, "topic_vectors": None,
                                        "metric_vectors": None})
    return path


@pytest.fixture
def logged(monkeypatch):
    """Every confidence line the tools log, as (message, level)."""
    lines: list[tuple[str, str]] = []
    monkeypatch.setattr(confidence, "log", lambda message, level="info": lines.append((message, level)))
    return lines
