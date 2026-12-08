# Tests the .env path for settings: .env.example lists every setting, a .env is read, and the environment beats it.
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import config
from app.core.config import Settings, setting_sources

EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"
INTERNAL = {"APP_NAME", "API_V1_PREFIX"}  # fixed by the code, not something anyone sets


@pytest.fixture(autouse=True)
def no_shell_settings(monkeypatch):
    """Settings built here read the environment, so a DEFAULT_MODEL exported in your shell mustn't change them."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def _example_names() -> set[str]:
    """Every NAME= line in .env.example, commented out or not."""
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", EXAMPLE.read_text(), flags=re.M))


def test_env_example_lists_every_setting():
    fields = {name.upper() for name in Settings.model_fields} - INTERNAL
    assert fields - _example_names() == set(), "add these to .env.example (commented out if one workflow needs them)"


def test_env_example_has_no_unknown_settings():
    fields = {name.upper() for name in Settings.model_fields}
    assert _example_names() - fields == set(), "these aren't fields on Settings: rename or remove them"


def test_a_copied_env_example_loads():
    settings = Settings(_env_file=EXAMPLE)  # blank values and commented lines must not break anything
    assert settings.default_model == "claude-sonnet-5-5" and settings.cognito_pools == {}


def test_dotenv_values_are_read(tmp_path):
    env = tmp_path / ".env"
    env.write_text('DEFAULT_MODEL=claude-opus-5-5\nCOGNITO_POOLS={"app":"eu-west-2_x"}\n# KIBANA_URL=https://commented.invalid\n')
    settings = Settings(_env_file=env)
    assert settings.default_model == "claude-opus-5-5"
    assert settings.cognito_pools == {"app": "eu-west-2_x"}  # JSON settings parse
    assert settings.kibana_url == ""  # a commented-out line is the default


def test_environment_beats_dotenv(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("DEFAULT_MODEL=claude-opus-5-5\n")
    monkeypatch.setenv("DEFAULT_MODEL", "claude-haiku-5-5")  # what ./run.sh does with a 1Password field
    assert Settings(_env_file=env).default_model == "claude-haiku-5-5"


def test_sources_say_where_each_setting_came_from_without_values(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('ANTHROPIC_API_KEY=sk-from-file\nSTRIPE_ACCOUNTS={"app-web":"acct_x"}\nSTRIPE_API_KEY_APP_WEB=rk_file\n')
    monkeypatch.setattr(config, "ENV_FILE", str(env))
    monkeypatch.setenv("LOG_LEVEL", "debug")
    sources = setting_sources(Settings(_env_file=env))
    assert sources["ANTHROPIC_API_KEY"] == (".env", True)
    assert sources["LOG_LEVEL"] == ("environment", True)
    assert sources["LANGSMITH_API_KEY"] == ("default", False)
    assert sources["STRIPE_API_KEY_APP_WEB"] == (".env", True)  # per-account keys aren't fields, but are listed
    assert "sk-from-file" not in repr(sources) and "rk_file" not in repr(sources)


def test_check_settings_never_echoes_a_bad_value():
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "RECURSION_LIMIT": "made-up-marker"}
    done = subprocess.run([sys.executable, "scripts/check_settings.py"], cwd=EXAMPLE.parent, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "RECURSION_LIMIT" in done.stdout
    assert "made-up-marker" not in done.stdout + done.stderr
