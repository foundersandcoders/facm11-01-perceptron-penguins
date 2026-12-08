# Tests ./run.sh (the opt-in 1Password launcher) against a fake `op` CLI: the app gets the same settings as from a .env.
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if not (shutil.which("bash") and shutil.which("jq")):
    pytest.skip("run.sh needs bash and jq", allow_module_level=True)

# Stands in for the 1Password CLI: `op item get` prints FAKE_OP_ITEM, `op run` resolves the op:// references in the
# env file from it and runs the command. It tests our run.sh, not 1Password itself.
FAKE_OP = r"""#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  item)  # op item get <item> --vault <vault> --format json
    [ "$3" = "Trawlers" ] && [ "$5" = "Test" ] || { echo "no item $3 in $5" >&2; exit 1; }
    cat "$FAKE_OP_ITEM" ;;
  run)   # op run --env-file=<refs> -- <command...>
    refs="${2#--env-file=}"; shift 3
    while IFS='=' read -r name ref; do
      [ -n "$name" ] || continue
      [[ "$ref" == op://vault1/item1/* ]] || { echo "bad reference for $name" >&2; exit 3; }  # vault and item ids too
      export "$name=$(jq -r --arg id "${ref##*/}" '.fields[] | select(.id == $id) | .value' "$FAKE_OP_ITEM")"
    done < "$refs"
    exec "$@" ;;
  *) echo "fake op: unexpected $*" >&2; exit 2 ;;
esac
"""
FIELDS = {  # 1Password field label -> value; labels that aren't env var names and empty values must be skipped
    "ANTHROPIC_API_KEY": "sk-ant-made-up",
    "DEFAULT_MODEL": "claude-opus-5-5",
    "COGNITO_POOLS": '{"app":"eu-west-2_madeup"}',
    "STRIPE_ACCOUNTS": '{"app-web":"acct_madeup"}',
    "STRIPE_API_KEY_APP_WEB": "rk_made_up",
    "TEST_PII_EMAIL": "jane.doe@example.com",
    "OLD_TEST_PII_EMAIL": "x@example.com",  # has the prefix inside, not at the start
    "KIBANA_URL": "",
    "notesPlain": "not a setting",
}
# What the app sees. Every probe runs in a temp folder with a minimal environment, never the checkout, so a developer's
# real .env and exported settings can't reach it (nor a failing test's output); it prints only made-up values.
PROBE = (
    "import json, os; from app.core.config import settings as s; "
    "print(json.dumps({'settings': s.model_dump(mode='json'), 'stripe': s.stripe_api_key('app-web') == 'rk_made_up', "
    "'env': sorted(k for k in os.environ if k in %r)}))" % (list(FIELDS),)
)


def _base_env(home: Path) -> dict:
    return {"PATH": os.environ["PATH"], "HOME": str(home), "PYTHONPATH": str(ROOT)}  # app.* from the checkout


@pytest.fixture
def run(tmp_path):
    """run(**env) runs ./run.sh -- python <probe> with the fake op first on PATH; returns the CompletedProcess."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "op").write_text(FAKE_OP)
    (bin_dir / "op").chmod(0o755)
    item = tmp_path / "item.json"
    item.write_text(json.dumps({"id": "item1", "vault": {"id": "vault1"},
                                "fields": [{"id": f"f{i}", "label": k, "value": v}
                                           for i, (k, v) in enumerate(FIELDS.items())]}))

    launcher = tmp_path / "launch"  # run.sh cds to its own folder: a copy here keeps it out of the checkout's .env
    launcher.mkdir()
    shutil.copy(ROOT / "run.sh", launcher / "run.sh")

    def go(path_dirs=None, **extra):
        env = {**_base_env(tmp_path), "PATH": os.pathsep.join(path_dirs or [str(bin_dir), os.environ["PATH"]]),
               "OP_VAULT": "Test", "OP_ITEM": "Trawlers", "SKIP_ZIMMER": "1", "SKIP_AWS_LOGIN": "1",
               "FAKE_OP_ITEM": str(item), **extra}
        return subprocess.run(["bash", str(launcher / "run.sh"), "--", sys.executable, "-c", PROBE],
                              env=env, capture_output=True, text=True, timeout=60)

    return go


def test_the_app_gets_the_same_settings_as_from_a_dotenv(run, tmp_path):
    done = run()
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout)

    folder = tmp_path / "dotenv"  # the same values as a .env, read by the same probe in an equally clean process
    folder.mkdir()
    (folder / ".env").write_text("".join(f"{k}={v}\n" for k, v in FIELDS.items() if k.isupper() and v))
    plain = subprocess.run([sys.executable, "-c", PROBE], cwd=folder, env=_base_env(tmp_path),
                           capture_output=True, text=True, timeout=60)
    assert plain.returncode == 0, plain.stderr
    assert seen["settings"] == json.loads(plain.stdout)["settings"]
    assert seen["settings"]["cognito_pools"] == {"app": "eu-west-2_madeup"}  # JSON fields survive
    assert seen["stripe"] is True  # per-account keys too


def test_skips_empty_fields_and_labels_that_arent_env_names(run):
    seen = json.loads(run().stdout)
    assert "KIBANA_URL" not in seen["env"] and "notesPlain" not in seen["env"]


def test_prefix_loads_only_matching_fields(run):
    done = run(OP_FIELD_PREFIX="TEST_PII_")  # what ./test.sh does
    assert json.loads(done.stdout)["env"] == ["TEST_PII_EMAIL"]


def test_several_prefixes_load_any_of_them(run):
    done = run(OP_FIELD_PREFIX="KIBANA_ STRIPE_")  # what ./integration_test.sh does (KIBANA_URL is empty: skipped)
    assert json.loads(done.stdout)["env"] == ["STRIPE_ACCOUNTS", "STRIPE_API_KEY_APP_WEB"]


def test_values_never_reach_stderr(run):
    assert "sk-ant-made-up" not in run().stderr  # it lists the names it loaded, not the values


def test_a_missing_item_points_to_dotenv(run):
    done = run(OP_ITEM="Missing")
    assert done.returncode == 1 and "use .env instead" in done.stderr.lower()


def test_without_the_op_cli_it_points_to_dotenv(run, tmp_path):
    dirs = [str(Path(shutil.which("jq")).parent), "/usr/bin", "/bin"]  # jq and bash, no fake op
    if shutil.which("op", path=os.pathsep.join(dirs)):
        pytest.skip("a real op CLI is installed next to jq")
    done = run(path_dirs=dirs)
    assert done.returncode == 1 and ".env" in done.stderr
