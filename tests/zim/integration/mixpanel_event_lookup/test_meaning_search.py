# Integration: mixpanel_event_lookup with the real local catalogue (data/mixpanel-semantic.json) and the real embedding model,
# plus one Mixpanel query to check the catalogue hasn't drifted from the events zim_app actually sends (./integration_test.sh).
import pytest

from app.core.langgraph.tools.mixpanel_tool import mixpanel_event_lookup
from app.core.langgraph.tools.mixpanel_tool._common import event_names
from app.services import mixpanel as mp
from app.services import mixpanel_semantic as ms
from tests.zim.integration.conftest import call, show


@pytest.fixture(autouse=True)
def needs_catalogue():
    if not ms.CATALOGUE_PATH.exists():
        pytest.skip("no data/mixpanel-semantic.json on this machine (local-only, ZIM staff)")


def names(out: dict) -> list[str]:
    return [e["event"] for e in out["events"]]


def test_support_questions_find_the_right_events():
    """Ticket (support): "Which Mixpanel events tell me about these complaints, and what do they really mean?"
    Plain-English questions land on the events our playbooks rely on, with their caveats."""
    charged = call(mixpanel_event_lookup, question="customer charged but got no eSIM")
    cancel = call(mixpanel_event_lookup, question="can't cancel subscription", project="zim_app")
    invite = call(mixpanel_event_lookup, question="invite sent", project="zim_b2b")
    login = call(mixpanel_event_lookup, question="Login")
    assert "Purchase Failed / Cancelled" in names(charged)[:3], names(charged)
    assert names(cancel)[0] == "plan_cancellation_feedback_submitted", names(cancel)
    assert "before" in cancel["events"][0]["timing"]
    assert {"Team Member Invited", "Add User"} & set(names(invite)), names(invite)
    assert all("zim_b2b" in e["projects"] for e in invite["events"])
    logins = [e for e in login["events"] if e["event"] == "Login"]
    assert logins == login["events"][:len(logins)] and len(logins) == 2  # exact name first, one per meaning
    show("mixpanel_event_lookup: questions → events", [
        f"charged but no eSIM → {names(charged)[:3]}",
        f"can't cancel subscription (zim_app) → {names(cancel)[:3]}",
        f"invite sent (zim_b2b) → {names(invite)[:3]}",
        f"Login → {[(e['event'], e['projects'][0]) for e in logins]}"])


def test_catalogue_matches_live_zim_app_events():
    """Developer: "Is the catalogue still in step with what the ZIM app sends?" Every zim_app event the catalogue marks
    live is in Mixpanel's event names for the last 31 days (one query)."""
    live = set(event_names(mp.project("zim_app")))
    live_labels = {mp.group_label(n) for n in live}
    expected = {e["event"] for e in ms.load_catalogue()["events"] if e.get("live") and "zim_app" in e["projects"]}
    missing = sorted(expected - live - live_labels)
    untracked = sorted(live_labels - {e["event"] for e in ms.load_catalogue()["events"]})
    assert not missing, f"catalogue says live but Mixpanel hasn't seen: {missing}"
    show("mixpanel_event_lookup: catalogue drift (zim_app)", [
        f"{len(expected)} live catalogue events all seen in Mixpanel",
        f"in Mixpanel but not in the catalogue: {untracked or 'none'}"])
