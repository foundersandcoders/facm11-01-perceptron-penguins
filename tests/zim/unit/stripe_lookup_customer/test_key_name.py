# Tests stripe_key_name / settings.stripe_api_key: each account's key comes from its own STRIPE_API_KEY_<NAME> variable.


def test_key_name_upper_case_with_underscores(mod):
    assert mod.stripe_key_name("zimconnections") == "STRIPE_API_KEY_ZIMCONNECTIONS"
    assert mod.stripe_key_name("zim-website") == "STRIPE_API_KEY_ZIM_WEBSITE"
    assert mod.stripe_key_name("zim b2b.2") == "STRIPE_API_KEY_ZIM_B2B_2"


def test_reads_that_accounts_variable_only(mod, monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY_ZIM_WEBSITE", "rk_test_w")
    monkeypatch.delenv("STRIPE_API_KEY_AKWAABASIM", raising=False)
    assert mod.settings.stripe_api_key("zim-website") == "rk_test_w"
    assert mod.settings.stripe_api_key("akwaabasim") == ""
