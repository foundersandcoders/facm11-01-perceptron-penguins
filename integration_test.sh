#!/usr/bin/env bash
# Runs the INTEGRATION tests (tests/zim/integration/): real, read-only calls to Cognito, Stripe, prod Kibana APM and Mixpanel. ZIM staff only.
#
#   ./integration_test.sh               every tool's integration test + the cross-tool scenarios
#   ./integration_test.sh -k stripe     only tests matching "stripe" (extra args go to pytest)
#   ./integration_test.sh -k mixpanel   only the Mixpanel tests (Mixpanel allows 60 queries an hour: about 35 per run)
#   Report of each run: tests/output/integration-<time>.md (gitignored: prod data, clickable links)
#
# Loads only the fields these tests need from 1Password (no Anthropic or LangSmith keys), and signs in to AWS SSO if
# needed (Cognito). Never part of ./test.sh: real data changes, so a failure can mean a bug was fixed, not broken code.
set -uo pipefail
cd "$(dirname "$0")"

for var in $(env | grep -oE '^(STRIPE|AWS|ANTHROPIC|LANGSMITH|LANGCHAIN|COGNITO|OPENAI|KIBANA|MIXPANEL|IT)_[A-Z0-9_]*' || true); do unset "$var"; done

echo "Running tests/zim/integration against real Cognito, Stripe, Kibana APM and Mixpanel (read-only) ..."
OP_FIELD_PREFIX="KIBANA_ STRIPE_ MIXPANEL_ AWS_PROFILE COGNITO_POOLS IT_" ./run.sh -- uv run --group semantic pytest tests/zim/integration -m integration -v -s --tb=short "$@"
status=$?
echo
if [ $status -eq 0 ]; then echo "✅ All integration tests passed."
elif [ $status -eq 5 ]; then echo "⚠️  No integration tests ran (check the -k filter)."
else echo "❌ Some integration tests failed (exit $status). See above and tests/output/."; fi
exit $status
