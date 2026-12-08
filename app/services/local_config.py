# ZIM-specific names and database rules, read from data/zim-config.json (gitignored, this machine only) so the public
# repo holds no ZIM schema or account names. A missing file means "not configured": the DB tool then refuses to run.
import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "data" / "zim-config.json"
_cache: dict = {"mtime": None, "data": {}}


class LocalConfigError(Exception):
    """data/zim-config.json is missing or broken."""


def load() -> dict:
    """The whole file (re-read when it changes); {} if it isn't there."""
    try:
        mtime = PATH.stat().st_mtime
    except FileNotFoundError:
        return {}
    if _cache["mtime"] != mtime or _cache.get("path") != PATH:
        try:
            _cache.update(mtime=mtime, path=PATH, data=json.loads(PATH.read_text()))
        except json.JSONDecodeError as e:
            raise LocalConfigError(f"{PATH.name} isn't valid JSON: {e}") from None
    return _cache["data"]


def section(name: str, required: bool = False) -> dict:
    """One section of the file; {} if missing, or LocalConfigError when required."""
    data = load().get(name) or {}
    if required and not data:
        raise LocalConfigError(f"the {name!r} section of data/{PATH.name} is missing (local only, never committed: "
                               "copy it from a ZIM teammate)")
    return data


def app_name(kind: str, key: str) -> str:
    """The name readers know for a pool/project key (e.g. section "cognito_apps"); the key itself if unknown."""
    return section(kind).get(key, key)
