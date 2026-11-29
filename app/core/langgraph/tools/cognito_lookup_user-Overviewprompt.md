# cognito_lookup_user: overview

> **A read-only LangChain `@tool` that looks a user up in a ZIM AWS Cognito user pool and returns their account details as JSON.** It's the first evidence-gathering tool for the `zim_incident` workflow.

Code: [`cognito_lookup_user.py`](cognito_lookup_user.py). Tests: [`tests/zim/unit/cognito_lookup_user/`](../../../../tests/zim/unit/cognito_lookup_user/). Keep this file in step with both.

## What it does

`cognito_lookup_user(query: str, pool: str = "zim") -> str`

| `query` looks like     | Cognito call                                       | Matches          |
| ---------------------- | -------------------------------------------------- | ---------------- |
| Contains `@` (email)   | `list_users(Filter='email = "<q>"', Limit=5)`      | 0–5 users        |
| UUID (`sub`)           | `list_users(Filter='sub = "<q>"', Limit=1)` (sent lower-case) | 0–1 user |
| Anything else          | `admin_get_user(Username=<q>)`                     | 0–1 user         |

- `query` is trimmed, and any `"` and `\` are removed before it goes into a `Filter`. An empty query is rejected before any AWS call.
- For each match, it also calls `admin_list_groups_for_user`.
- **MFA:** `list_users` doesn't return MFA settings, so for each email or sub match it also calls `admin_get_user` (read-only).
- Returns a JSON list. Each user has:
  - `username`, `status`, `enabled`, `created`, `updated` (ISO)
  - `attributes` (name → value; a missing value is `None`)
  - `groups` (names)
  - `mfa` and `preferred_mfa`
  - `links`
- **`links.cognito_console`** opens that user in the AWS Cognito console: `https://{region}.console.aws.amazon.com/cognito/v2/idp/user-pools/{pool_id}/user-management/users/details/{username}?region={region}` (username URL-encoded). It's built from data we already have, so there's no setting, and it works if you're signed in to the ZIM AWS account in that browser.
- **The logic lives in `find_users(query, pool) -> list[dict]`**, which returns `[]` when nothing matches and raises on errors (`UnknownPoolError` for a bad pool name). The `@tool` wraps it and turns results into text.
- **The tool never raises.** It returns text instead:
  - `No user found for <q> in pool <pool>`
  - `Error: unknown pool '<pool>'. Configured: ...` (or a malformed pool ID)
  - `Error: empty query: give an email, sub or username`
  - `Error: <ExceptionType>: <message>`, e.g. access denied. An expired SSO session or missing credentials also gets ` (AWS login needed: aws sso login --profile <profile> ...)`.

## Config (`app/core/config.py` → `settings`, from `.env`)

| Setting         | Example                                | Use                                          |
| --------------- | -------------------------------------- | -------------------------------------------- |
| `AWS_PROFILE`   | `<your-profile>`                       | `boto3.Session(profile_name=...)`; blank = default chain |
| `COGNITO_POOLS` | `{"zim":"<region>_XXXXXXXXX"}`         | Pool name → pool ID (JSON). Add a key per pool |

- **The region comes from the pool ID prefix** (`eu-west-1_...` → `eu-west-1`).
- The profile is passed to boto3 directly, never through `os.environ`.
- The boto3 client is created on every call, with no shared AWS service yet.

## Safety: read-only in two layers

1. **Code:** it only calls `ListUsers`, `AdminGetUser` and `AdminListGroupsForUser`. There's no generic AWS passthrough.
2. **AWS:** the SSO profile uses the `ReadOnlyAccess` permission set. Writes such as `AdminDisableUser` get `AccessDeniedException`.

- **Not in `TOOLS`.** Workflows opt in explicitly, so `default` can't see prod users.
- **`zim_incident` has no `run_shell` or `read_file`,** so the agent can't use the AWS CLI with the same credentials, or be prompt-injected into reading `~/.aws`.
- **PII:** emails, phone numbers and names come back as-is. They land in `tracelogs/` (gitignored), and in LangSmith EU if tracing is on.

## Where it's used

- `app/core/langgraph/tools/__init__.py`: exported, but not in `TOOLS`.
- `app/api/v1/zim_incident.py`: `POST /api/v1/workflows/zim_incident/find-user {"email"}` calls `find_users` directly, with no Claude run. It returns 200 `{email, pool, users}`, 404 if not found, 422 for a bad email, or 502 for an AWS error.
- `app/workflows/zim_incident.py`: `tools=[cognito_lookup_user, stripe_lookup_customer, apm_service_health, apm_errors, apm_error_detail, apm_endpoints]`. The user's `sub` from this tool feeds `apm_errors(user_sub=...)`. Its `system_prompt` is a login-triage guide that maps this tool's output (`status`, `enabled`, `email_verified`, username prefix, several matches, no match, `Error: ...Token...`) to a cause and a support fix. Change that table if the output fields change.
- `ZimState.cognito_user` is **not filled yet.** `ToolNode` only writes `messages`, so this needs a `collect_evidence` node after `run_tools`.

## Depends on

- `boto3>=1.35` (pyproject), `langchain_core.tools.tool` and `app.core.config.settings`.
- A CLI SSO login: `aws sso login --sso-session <sso-session>` (expires after the SSO session, usually 8–12 h).
- It doesn't work in Docker, because the container has no `~/.aws`.

## How to check it

- **Unit:** `tests/zim/unit/cognito_lookup_user/`. **Integration** (real service, read-only, staff only): `tests/zim/integration/cognito_lookup_user/`, run with `./integration_test.sh -k cognito`.

```bash
./test.sh -k cognito      # offline unit tests: fake boto3 client (read calls only), fake PII from 1Password
```

- The tests cover `_console_url`, `_summarise`, `find_users` (email, sub or username dispatch, quote stripping, region and profile, unknown pool) and the `@tool`.
- `test_output_has_no_pii` is a strict **xfail** for the known masking gap. It'll start passing once the output is masked, and then the `xfail` must be removed.

```bash
uv run python -c "from app.core.langgraph.tools import cognito_lookup_user as t; print(t.invoke({'query':'<email>'}))"
```

```bash
curl -X POST localhost:8000/api/v1/workflows/zim_incident/find-user -H 'Content-Type: application/json' -d '{"email":"<email>"}'
```

- Unknown email → `No user found ...` (404 from the route). Unknown pool → `Error: unknown pool ...`.
- Expired login → `Error: ... Token ...`. Fix it with `aws sso login --sso-session <sso-session>`.

## Ideas, not built

- A `services/aws.py` client factory, once a second AWS tool needs one.
- More pools (other apps, dev) as `COGNITO_POOLS` keys.
- Masking PII in the output.
- A dedicated role limited to the three Cognito actions instead of account-wide `ReadOnlyAccess`.
