# Unit tests for the mixpanel_event_lookup @tool: JSON out, and every error returned as "Error: ..." text, never raised.
import json

from app.core.langgraph.tools.mixpanel_tool import mixpanel_event_lookup
from app.services import mixpanel_semantic as ms


def test_returns_json(catalogue):
    out = json.loads(mixpanel_event_lookup.invoke({"question": "payment declined", "project": "app_a"}))
    assert out["project"] == "app_a" and out["events"][0]["event"] == "Purchase Failed"


def test_missing_catalogue_is_an_error_message(catalogue):
    catalogue.path.unlink()
    assert mixpanel_event_lookup.invoke({"question": "login"}).startswith("Error: no Mixpanel catalogue")


def test_empty_question_is_an_error_message(catalogue):
    assert mixpanel_event_lookup.invoke({"question": ""}).startswith("Error: question is required")


def test_missing_embeddings_library_is_an_error_message(catalogue, monkeypatch):
    def unavailable(texts):
        raise ms.EmbeddingsUnavailableError("sentence-transformers isn't installed: run uv sync (group 'semantic')")

    monkeypatch.setattr(ms, "_encode", unavailable)
    assert "uv sync" in mixpanel_event_lookup.invoke({"question": "login"})


def test_unexpected_errors_are_text(catalogue, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("bad")

    monkeypatch.setattr(ms, "search", boom)
    assert mixpanel_event_lookup.invoke({"question": "login"}) == "Error: RuntimeError: bad"
