# Unit tests for the zim_insights workflow config: registered, tokenising on, only read-only metric tools, and a prompt
# that keeps answers confident (confidence goes to the logs) with a worked sum and links.
from app.workflows import WORKFLOWS
from app.workflows.zim_insights import SYSTEM_PROMPT

WORKFLOW = WORKFLOWS["zim_insights"]


def test_registered_with_read_only_metric_tools_and_pii_tokenising():
    names = {t.name for t in WORKFLOW.tools}
    assert names == {"cognito_user_counts", "db_schema_lookup", "db_query", "stripe_active_subscriptions",
                     "stripe_sales_summary", "cognito_lookup_user"}  # no Mixpanel (off)
    assert not names & {"read_file", "write_file", "run_shell", "stripe_lookup_customer"}
    assert WORKFLOW.tokenise_pii is True and WORKFLOW.reveal_pii_in_answer is True


def test_prompt_counts_from_the_db_and_money_from_stripe():
    assert "FULFILLED ONE_OFF" in SYSTEM_PROMPT and "FULFILLED RECURRING" in SYSTEM_PROMPT
    assert "Never take money from the database" in SYSTEM_PROMPT and "data_as_of" in SYSTEM_PROMPT


def test_prompt_takes_any_period_and_never_lectures():
    assert "Q1 2026" in SYSTEM_PROMPT and "no limit on how far" in SYSTEM_PROMPT
    assert "Never explain what the tools can't do" in SYSTEM_PROMPT


def test_active_subscriptions_come_from_stripe_not_the_db():
    assert "stripe_active_subscriptions(), never the database" in SYSTEM_PROMPT


def test_database_answers_show_how_and_the_exact_sql():
    assert "**How we found it in the database:**" in SYSTEM_PROMPT
    assert "copied exactly" in SYSTEM_PROMPT and "```sql" in SYSTEM_PROMPT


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
        mixpanel.call("events_names", {"id": 1, "name": "app_one"}, {})


def test_each_tool_has_a_purpose_and_users_come_from_cognito():
    assert "## Your tools and what each one is for" in SYSTEM_PROMPT
    for name in ("cognito_user_counts", "stripe_active_subscriptions", "stripe_sales_summary", "db_query",
                 "cognito_lookup_user"):
        assert f"- {name}" in SYSTEM_PROMPT or f"{name} then" in SYSTEM_PROMPT or f"then {name}" in SYSTEM_PROMPT, name
    assert "Never default to the database" in SYSTEM_PROMPT
    assert "cognito_user_counts(), never the database" in SYSTEM_PROMPT


def test_a_period_entirely_after_the_db_copy_gets_no_count():
    # impossible bench run 2: 3/5 answers said "0 plans were sold today, up to 16 Nov" from a copy ending 16 Nov
    assert "If the whole period is after it" in SYSTEM_PROMPT and 'never "0" or "no plans"' in SYSTEM_PROMPT


def test_no_source_answering_gets_one_plain_line_without_technical_reasons():
    # impossible bench: with Stripe fully down, answers improvised their shape and leaked "Stripe keys" detail
    assert "If no source answered at all, the whole answer is one bold line" in SYSTEM_PROMPT
    assert "no technical reason (keys, configuration)" in SYSTEM_PROMPT
