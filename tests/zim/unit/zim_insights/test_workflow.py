# Unit tests for the zim_insights workflow config: registered, tokenising on, only read-only metric tools, and a prompt
# that keeps answers confident (confidence goes to the logs) with a worked sum and links.
from app.workflows import WORKFLOWS
from app.workflows.zim_insights import SYSTEM_PROMPT

WORKFLOW = WORKFLOWS["zim_insights"]


def test_registered_with_read_only_metric_tools_and_pii_tokenising():
    names = {t.name for t in WORKFLOW.tools}
    assert names == {"stripe_sales_summary"}  # Mixpanel is switched off
    assert not names & {"read_file", "write_file", "run_shell", "cognito_lookup_user", "mixpanel_user_activity"}
    assert WORKFLOW.tokenise_pii is True and WORKFLOW.reveal_pii_in_answer is True


def test_prompt_takes_any_period_and_never_lectures():
    assert "Q1 2026" in SYSTEM_PROMPT and "no limit on how far" in SYSTEM_PROMPT
    assert "Never explain what the tools can't do" in SYSTEM_PROMPT


def test_prompt_is_confident_with_a_worked_sum_and_links():
    assert "never mention confidence" in SYSTEM_PROMPT and '"ballpark"' in SYSTEM_PROMPT
    assert "**How we got it:**" in SYSTEM_PROMPT and "**Sources:**" in SYSTEM_PROMPT
    assert "The parts must add up to the headline" in SYSTEM_PROMPT


def test_no_workflow_has_a_mixpanel_tool_and_the_client_is_off():
    from app.services import mixpanel
    from app.workflows import WORKFLOWS
    assert mixpanel.ENABLED is False
    for wf in WORKFLOWS.values():
        assert not [t.name for t in wf.tools if t.name.startswith("mixpanel_")], wf.name


def test_switched_off_client_refuses_before_any_network_call(monkeypatch):
    import pytest

    from app.services import mixpanel
    monkeypatch.setattr(mixpanel, "_http", lambda *a: pytest.fail("network call while Mixpanel is off"))
    with pytest.raises(mixpanel.MixpanelError, match="switched off"):
        mixpanel.call("events_names", {"id": 1, "name": "zim_app"}, {})
