# Unit tests for mixpanel_semantic.search: ranking by meaning, exact names first, project filter, limits, context topics, caching.
import pytest

from app.services import mixpanel_semantic as ms


def test_ranks_by_meaning(catalogue):
    result = ms.search("payment declined")
    assert result["events"][0]["event"] == "Purchase Failed"
    assert result["events"][0]["kind"] == "failure" and result["events"][0]["score"] > 0
    assert set(result["events"][0]) == set(ms.EVENT_FIELDS) | {"score"}  # no tags or source in the output


def test_exact_event_name_comes_first_for_every_project(catalogue):
    events = ms.search("login")["events"]
    assert sorted((e["event"], e["projects"][0]) for e in events[:2]) == [("Login", "app_a"), ("Login", "web_b")]


def test_project_filter(catalogue):
    events = ms.search("login", project="web-b")["events"]
    assert [e["projects"] for e in events] == [["web_b"]]


def test_unrelated_events_are_dropped(catalogue):
    names = [e["event"] for e in ms.search("payment declined")["events"]]
    assert "Install Started" not in names


def test_limit_is_clamped(catalogue):
    assert len(ms.search("payment order session install", limit=1)["events"]) == 1
    assert len(ms.search("payment order session install signed", limit=999)["events"]) <= ms.MAX_LIMIT


def test_context_topics(catalogue):
    result = ms.search("payment declined")
    assert [t["topic"] for t in result["context"]] == ["Payments"]
    assert "app_a, web_b" in result["note"] and "2026-01-01" in result["note"]


def test_empty_question(catalogue):
    with pytest.raises(ValueError):
        ms.search("  ")


def test_events_are_encoded_once(catalogue):
    ms.search("payment")
    ms.search("install")
    # one batch for events, one for topics, then one per question
    assert [len(c) for c in catalogue.calls] == [5, 2, 1, 1]


def test_business_meaning_is_returned(catalogue):
    data = {**__import__("tests.zim.unit.mixpanel_event_lookup.conftest", fromlist=["CATALOGUE"]).CATALOGUE}
    data["events"] = [{**data["events"][0], "business": "A payment didn't go through."}, *data["events"][1:]]
    catalogue(data)
    assert ms.search("payment declined")["events"][0]["business"] == "A payment didn't go through."


def test_matching_metrics_are_returned(catalogue):
    from tests.zim.unit.mixpanel_event_lookup.conftest import CATALOGUE
    catalogue({**CATALOGUE, "metrics": [
        {"metric": "plans_bought", "name": "Plans bought", "meaning": "each payment taken and order confirmed",
         "questions": ["how many plans were bought"], "counts": [{"project": "app_a", "event": "Purchase Completed"}]}]})
    result = ms.search("how many plans were bought today")
    assert result["metrics"][0]["metric"] == "plans_bought" and result["metrics"][0]["score"] > 0
    assert ms.metric("plans_bought")["counts"][0]["event"] == "Purchase Completed"
    with pytest.raises(ms.CatalogueError, match="unknown metric"):
        ms.metric("nope")
