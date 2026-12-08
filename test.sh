#!/usr/bin/env bash
# Opt-in: runs the offline tests with your own TEST_PII_* test data from 1Password. Without 1Password, `uv run pytest` runs the same tests on made-up data.
#
#   ./test.sh            every offline test: the harness (tests/) + every tool's unit tests (tests/zim/unit/)
#   ./test.sh -k charge  only tests whose name matches "charge" (any extra args go to pytest)
#
# Fake names/emails/addresses live in the 1Password item "Incident-Trawlers-TestData" (Employee vault), not in the repo.
# It is loaded through ./run.sh with OP_FIELD_PREFIX=TEST_PII_, so only TEST_PII_* fields reach the tests, even if
# someone adds other fields to that item. Real keys from your shell are unset first (see below).
# Point OP_TEST_ITEM / OP_VAULT at your own copy of the item to use other values.
set -uo pipefail
cd "$(dirname "$0")"

command -v uv >/dev/null || { echo "uv not found: brew install uv" >&2; exit 1; }

SUITE="tests"  # harness tests + tests/zim/unit; integration tests only run through ./integration_test.sh

# Unset real keys and settings from this shell (Stripe, AWS, Anthropic, LangSmith/LangChain tracing, Cognito, OpenAI, Kibana), so a
# test can never use one by accident or send its fake data to LangSmith.
for var in $(env | grep -oE '^(STRIPE|AWS|ANTHROPIC|LANGSMITH|LANGCHAIN|COGNITO|OPENAI|KIBANA)_[A-Z0-9_]*' || true); do unset "$var"; done

echo "Running $SUITE ..."
OP_ITEM="${OP_TEST_ITEM:-Incident-Trawlers-TestData}" OP_FIELD_PREFIX=TEST_PII_ SKIP_AWS_LOGIN=1 ./run.sh -- uv run --group semantic pytest "$SUITE" --ignore=tests/zim/integration -v --tb=short "$@"
status=$?

echo
if [ $status -eq 0 ]; then
  echo "✅ All unit tests passed."
elif [ $status -eq 5 ]; then
  echo "⚠️  No tests ran (check the -k filter)."
else
  echo "❌ Some unit tests failed (exit $status). See the failures above."
fi
exit $status
