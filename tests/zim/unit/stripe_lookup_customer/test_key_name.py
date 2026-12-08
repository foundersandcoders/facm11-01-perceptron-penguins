# Tests stripe_key_name / settings.stripe_api_key: each account's key comes from its own STRIPE_API_KEY_<NAME> variable.


def test_key_name_upper_case_with_underscores(mod):
    assert mod.stripe_key_name("app-main") == "STRIPE_API_KEY_APP_MAIN"
    assert mod.stripe_key_name("app-web") == "STRIPE_API_KEY_APP_WEB"
    assert mod.stripe_key_name("app four.2") == "STRIPE_API_KEY_APP_FOUR_2"


def test_reads_that_accounts_variable_only(mod, monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY_APP_WEB", "rk_test_w")
    monkeypatch.delenv("STRIPE_API_KEY_APP_THREE", raising=False)
    assert mod.settings.stripe_api_key("app-web") == "rk_test_w"
    assert mod.settings.stripe_api_key("app_three") == ""


def test_reads_dotenv_when_not_in_the_environment(mod, monkeypatch, tmp_path):
    from app.core import config

    env = tmp_path / ".env"
    env.write_text("STRIPE_API_KEY_APP_WEB=rk_test_from_file\n")
    monkeypatch.setattr(config, "ENV_FILE", str(env))
    assert mod.settings.stripe_api_key("app-web") == "rk_test_from_file"
    monkeypatch.setenv("STRIPE_API_KEY_APP_WEB", "rk_test_env")
    assert mod.settings.stripe_api_key("app-web") == "rk_test_env"  # the environment wins, as for every setting
    monkeypatch.setenv("STRIPE_API_KEY_APP_WEB", "")
    assert mod.settings.stripe_api_key("app-web") == ""  # even empty: blanking it in the shell switches the account off


def test_guard_hides_a_real_dotenv():
    import os

    from app.core import config

    assert config.ENV_FILE == os.devnull  # tests/conftest.py: a developer's .env never reaches a test
