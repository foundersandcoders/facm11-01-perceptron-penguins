# Tests the .env path for settings: .env.example lists every setting, a .env is read, and the environment beats it.
import re
from pathlib import Path

import pytest

from app.core.config import Settings

EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"
INTERNAL = {"APP_NAME", "API_V1_PREFIX"}  # fixed by the code, not something anyone sets
LAUNCHER = {"OP_ACCOUNT", "OP_VAULT", "OP_ITEM", "OP_TEST_ITEM"}  # read by run.sh / test.sh, not the app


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
    assert _example_names() - fields - LAUNCHER == set(), "these aren't fields on Settings: rename or remove them"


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

