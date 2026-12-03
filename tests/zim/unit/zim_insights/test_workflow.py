# Unit tests for the zim_insights workflow config: registered, tokenising on, only read-only metric tools, and a prompt
# that keeps answers confident (confidence goes to the logs) with a worked sum and links.
from app.workflows import WORKFLOWS
from app.workflows.zim_insights import SYSTEM_PROMPT

WORKFLOW = WORKFLOWS["zim_insights"]


def test_registered_with_read_only_metric_tools_and_pii_tokenising():
    names = {t.name for t in WORKFLOW.tools}
    assert names == {"mixpanel_event_lookup", "mixpanel_metric", "mixpanel_top_inviters", "stripe_sales_summary",
                     "mixpanel_event_counts", "mixpanel_events"}
    assert not names & {"read_file", "write_file", "run_shell", "cognito_lookup_user", "mixpanel_user_activity"}
    assert WORKFLOW.tokenise_pii is True


def test_prompt_is_confident_with_a_worked_sum_and_links():
    assert "never mention confidence" in SYSTEM_PROMPT and '"ballpark"' in SYSTEM_PROMPT
    assert "**How we got it:**" in SYSTEM_PROMPT and "**Sources:**" in SYSTEM_PROMPT
    assert "The parts must add up to the headline" in SYSTEM_PROMPT
