#!/usr/bin/env bash
# Runs Incident-Trawlers with every setting loaded from 1Password at launch, so no .env with values ever sits in the project.
#
#   ./run.sh                 API on :8000 with --reload
#   ./run.sh docker          same API in Docker
#   ./run.sh -- <command>    any command with the settings, e.g. ./run.sh -- uv run python -c "..."
#
# Settings are the fields of one 1Password item (field label = env var name, e.g. ANTHROPIC_API_KEY).
# Defaults to item "Incident-Trawlers" in vault "Employee"; point OP_VAULT / OP_ITEM at your own item to use other keys.
# OP_FIELD_PREFIX (optional) loads only fields whose name starts with it, e.g. TEST_PII_ for ./test.sh; several prefixes
# separated by spaces load any of them (./integration_test.sh: "KIBANA_ STRIPE_ AWS_PROFILE COGNITO_POOLS IT_").
set -euo pipefail
cd "$(dirname "$0")"

OP_VAULT="${OP_VAULT:-Employee}"
OP_ITEM="${OP_ITEM:-Incident-Trawlers}"
OP_FIELD_PREFIX="${OP_FIELD_PREFIX:-}"

command -v op >/dev/null || { echo "1Password CLI not found: brew install 1password-cli" >&2; exit 1; }
command -v jq >/dev/null || { echo "jq not found: brew install jq" >&2; exit 1; }

case "${1:-}" in
  "")     cmd=(uv run uvicorn app.main:app --reload) ;;
  docker) cmd=(docker compose up --build) ;;
  --)     shift; [ $# -gt 0 ] || { echo "Usage: ./run.sh -- <command>" >&2; exit 1; }; cmd=("$@") ;;
  *)      echo "Usage: ./run.sh [docker | -- <command>]" >&2; exit 1 ;;
esac

# Read the item's structure (Touch ID prompt). Values are in this JSON but stay in memory; only references go to disk.
if ! item=$(op item get "$OP_ITEM" --vault "$OP_VAULT" --format json 2>/dev/null); then
  echo "Can't read 1Password item '$OP_ITEM' in vault '$OP_VAULT'." >&2
  echo "Sign in to 1Password (live data is ZIM staff only), or set OP_VAULT / OP_ITEM to your own item." >&2
  exit 1
fi

# One "NAME=op://<vault id>/<item id>/<field id>" line per field whose label looks like an env var. References only, no values.
refs=$(mktemp)
trap 'rm -f "$refs"' EXIT
jq -r --arg prefixes "$OP_FIELD_PREFIX" '.vault.id as $v | .id as $i | ($prefixes | split(" ") | map(select(. != ""))) as $p
  | .fields[] | select(.label | test("^[A-Z][A-Z0-9_]*$")) | select(.label as $l | ($p | length) == 0 or any($p[]; . as $x | $l | startswith($x))) | select((.value // "") != "")
  | "\(.label)=op://\($v)/\($i)/\(.id)"' <<<"$item" >"$refs"
aws_profile=$(jq -r '.fields[] | select(.label == "AWS_PROFILE") | .value // ""' <<<"$item")
unset item

# Cognito lookups need a live AWS SSO login. Check it (fast, read-only) and only open the browser login if it has expired.
# Skipped for Docker (no ~/.aws in the container) or with SKIP_AWS_LOGIN=1.
if [ -n "$aws_profile" ] && [ "${1:-}" != "docker" ] && [ -z "${SKIP_AWS_LOGIN:-}" ]; then
  if ! command -v aws >/dev/null; then
    echo "AWS CLI not found (brew install awscli): Cognito lookups will fail." >&2
  elif ! aws sts get-caller-identity --profile "$aws_profile" >/dev/null 2>&1; then
    echo "AWS SSO login for profile '$aws_profile' has expired; opening the browser to sign in..." >&2
    aws sso login --profile "$aws_profile" || echo "AWS login failed: Cognito lookups will fail until you run: aws sso login --profile $aws_profile" >&2
  fi
fi

echo "Loaded settings from 1Password ($OP_VAULT/$OP_ITEM): $(cut -d= -f1 "$refs" | tr '\n' ' ')" >&2

# op run resolves the references into this process's environment only, and masks the values if anything prints them.
op run --env-file="$refs" -- "${cmd[@]}"
