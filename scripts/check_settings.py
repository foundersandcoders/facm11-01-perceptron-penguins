# Prints where each setting came from (environment, .env or default) and whether it's set, never a value, so you can
# check a setup: run it plainly (uv run python scripts/check_settings.py) and through 1Password
# (./run.sh -- uv run python scripts/check_settings.py); the same settings should say "set" both times.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from anywhere: app.* imports

from pydantic import ValidationError  # noqa: E402
from pydantic_settings import SettingsError  # noqa: E402

try:
    from app.core.config import setting_sources, settings  # noqa: E402
except ValidationError as e:  # name the bad settings without echoing what they hold
    for error in e.errors(include_input=False, include_url=False):
        print(f"{str(error['loc'][0]).upper():<36} invalid: {error['msg']}")
    sys.exit(1)
except SettingsError as e:  # a JSON setting that doesn't parse; the message names the field, not the value
    print(f"invalid: {e}")
    sys.exit(1)

if __name__ == "__main__":
    for name, (source, is_set) in setting_sources(settings).items():
        print(f"{name:<36} {'set' if is_set else '-':<4} {source}")
