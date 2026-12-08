#!/usr/bin/env bash
# Opt-in launcher: runs Incident-Trawlers with every setting loaded from 1Password at launch, so no key sits on disk.
# Without 1Password, use .env instead: cp .env.example .env, then uv run uvicorn app.main:app --reload.
#
#   ./run.sh                 API on :8000 with --reload
#   ./run.sh docker          same API in Docker
#   ./run.sh -- <command>    any command with the settings, e.g. ./run.sh -- uv run python -c "..."
#
# Settings are the fields of one 1Password item (field label = env var name, e.g. ANTHROPIC_API_KEY).
# Which item: OP_VAULT and OP_ITEM (OP_TEST_ITEM for ./test.sh; OP_ACCOUNT if you're signed in to several accounts).
# The team defaults are in .env.example; your gitignored .env overrides them, and your shell overrides both.
# OP_FIELD_PREFIX (optional) loads only fields whose name starts with it, e.g. TEST_PII_ for ./test.sh; several prefixes
# separated by spaces load any of them (./integration_test.sh: "KIBANA_ STRIPE_ AWS_PROFILE COGNITO_POOLS IT_").
set -euo pipefail
cd "$(dirname "$0")"

config() {  # NAME's value from .env, else its default in .env.example; quotes stripped, empty if neither has it
  local file value
  for file in .env .env.example; do
    [ -f "$file" ] || continue
    value=$(sed -n "s/^$1=//p" "$file" | tail -n1 | sed -E 's/^["'"'"'](.*)["'"'"']$/\1/')
    [ -z "$value" ] || { echo "$value"; return; }
  done
}
for name in OP_ACCOUNT OP_VAULT OP_ITEM OP_TEST_ITEM; do
  value="${!name:-$(config "$name")}"
  [ -z "$value" ] || export "$name=$value"  # op reads OP_ACCOUNT itself
done
[ -z "${OP_USE_TEST_ITEM:-}" ] || OP_ITEM="${OP_TEST_ITEM:-}"  # ./test.sh: the item with your TEST_PII_* fields
OP_FIELD_PREFIX="${OP_FIELD_PREFIX:-}"

command -v op >/dev/null || { echo "1Password CLI not found: brew install 1password-cli (or skip run.sh and use .env: see setUpInstruction.md §2)" >&2; exit 1; }
command -v jq >/dev/null || { echo "jq not found: brew install jq" >&2; exit 1; }
[ -n "${OP_VAULT:-}" ] && [ -n "${OP_ITEM:-}" ] || {
  echo "Set OP_VAULT and OP_ITEM (OP_TEST_ITEM for ./test.sh) in .env: your 1Password vault and item (see .env.example)." >&2; exit 1; }

case "${1:-}" in
  "")     cmd=(uv run --group semantic uvicorn app.main:app --reload) ;;
  docker) cmd=(docker compose up --build) ;;
  --)     shift; [ $# -gt 0 ] || { echo "Usage: ./run.sh -- <command>" >&2; exit 1; }; cmd=("$@") ;;
  *)      echo "Usage: ./run.sh [docker | -- <command>]" >&2; exit 1 ;;
esac

# Read the item's structure (Touch ID prompt). Values are in this JSON but stay in memory; only references go to disk.
if ! item=$(op item get "$OP_ITEM" --vault "$OP_VAULT" --format json 2>/dev/null); then
  echo "Can't read 1Password item '$OP_ITEM' in vault '$OP_VAULT'." >&2
  echo "Sign in to 1Password (live data is ZIM staff only), and check OP_VAULT / OP_ITEM (and OP_ACCOUNT) in .env." >&2
  echo "No 1Password? Use .env instead: cp .env.example .env, then uv run uvicorn app.main:app --reload" >&2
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

# Zimmer (Claude Desktop's @Zimmer MCP server) is started by Claude Desktop, not by us, and Desktop doesn't restart it if
# it drops. So when the API starts: rebuild Zimmer if its code changed, then quit and reopen Claude Desktop so it starts
# a fresh Zimmer with the latest tool descriptions. Only on a Mac that has the zimmer-mcp checkout; SKIP_ZIMMER=1 skips it.
ZIMMER_DIR="${ZIMMER_DIR:-$HOME/Documents/GitHub/zimmer-mcp}"
if [ -z "${1:-}" ] && [ -z "${SKIP_ZIMMER:-}" ] && [ -d "$ZIMMER_DIR" ] && [ "$(uname)" = Darwin ]; then
  if command -v go >/dev/null && [ -n "$(find "$ZIMMER_DIR" -maxdepth 1 \( -name '*.go' -o -name go.mod -o -name go.sum \) -newer "$ZIMMER_DIR/zimmer-mcp" 2>/dev/null)$( [ -e "$ZIMMER_DIR/zimmer-mcp" ] || echo missing)" ]; then
    echo "Rebuilding Zimmer ($ZIMMER_DIR)..." >&2
    (cd "$ZIMMER_DIR" && go build -o zimmer-mcp .) || echo "Zimmer build failed: Claude Desktop keeps the old one." >&2
  fi
  if pgrep -xq Claude; then
    echo "Restarting Claude Desktop so it starts a fresh Zimmer..." >&2
    osascript -e 'quit app "Claude"' >/dev/null 2>&1 || true
    for _ in $(seq 20); do pgrep -xq Claude || break; sleep 0.5; done
  else
    echo "Opening Claude Desktop (it starts Zimmer)..." >&2
  fi
  open -a Claude || echo "Couldn't open Claude Desktop: start it yourself to use @Zimmer." >&2
fi

# op run resolves the references into this process's environment only, and masks the values if anything prints them.
op run --env-file="$refs" -- "${cmd[@]}"
