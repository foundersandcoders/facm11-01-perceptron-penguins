# Setup

Everything needed to get Incident-Trawlers running, from a fresh machine to a traced run. **Add a section here whenever a new tool, service or key is needed.**

## 1. Install

| Tool           | Why                                                  | Install                                            |
| -------------- | ---------------------------------------------------- | -------------------------------------------------- |
| uv             | Python package manager; installs Python 3.13 for you | `brew install uv`                                  |
| git            | Repo is a submodule of `ML-Apprenticship`            | `git submodule update --init` from the parent repo |
| Docker Desktop | Optional: run the API in a container                 | docker.com/products/docker-desktop                 |
| Postman        | Optional: shared request collection                  | postman.com/downloads                              |
| 1Password CLI  | **Required:** every setting is loaded from 1Password | `brew install 1password-cli jq`, then 1Password app → Settings → Developer → "Integrate with 1Password CLI" |

```bash
uv sync                      # creates .venv and installs everything in pyproject.toml
```

## 2. Settings: 1Password (no `.env`)

**There is no `.env` with values in this project.** The repo is shared with course teammates, so every setting lives as a field on one 1Password item, and `./run.sh` loads them at launch into the app's process only. Nothing is written to disk, and `op run` masks the values if anything prints them.

1. In 1Password, create an item (e.g. type *API Credential*) called **`Incident-Trawlers`** in your private **`Employee`** vault.
2. Add one field per setting below. **The field label is the env var name** (e.g. `ANTHROPIC_API_KEY`), and its value is the setting. `.env.example` lists every name.
3. Run anything through `./run.sh` (Touch ID prompt):
   ```bash
   ./run.sh                    # the API, with --reload
   ./run.sh docker             # the API in Docker
   ./run.sh -- <command>       # any command with the settings loaded
   ```
- **Your own item:** `OP_VAULT=<vault> OP_ITEM=<item> ./run.sh`. Course teammates can use this with their own keys, e.g. a Stripe **test-mode** key. Live ZIM data is for ZIM staff only.
- **Add or change a setting:** edit the field in 1Password, then restart `./run.sh`.
- **AWS login is automatic:** if `AWS_PROFILE` is set and its SSO login has expired, `./run.sh` runs `aws sso login --profile <AWS_PROFILE>` (a browser sign-in) before starting. It's skipped for `./run.sh docker` or with `SKIP_AWS_LOGIN=1`.

| Setting             | Required | Where to get it                           |
| ------------------- | -------- | ----------------------------------------- |
| `ANTHROPIC_API_KEY` | **Yes**  | console.anthropic.com → API Keys          |
| `DEFAULT_MODEL`     | No       | Default `claude-sonnet-5-5`               |
| `RECURSION_LIMIT`   | No       | Default `20` node visits per run          |
| `TRACELOG_DIR`      | No       | Default `tracelogs`                       |
| `LOG_LEVEL`         | No       | `debug` \| `info` \| `warning` \| `error` |
| `LANGSMITH_*`       | No       | See step 3                                |
| `AWS_PROFILE`       | For ZIM  | See "AWS / Cognito" below                 |
| `COGNITO_POOLS`     | For ZIM  | See "AWS / Cognito" below                 |

| `STRIPE_ACCOUNTS`   | For ZIM  | See "Stripe" below                        |
| `STRIPE_API_KEY_<NAME>` | For ZIM | One per Stripe account; see "Stripe" below |

**Never create a `.env` with real values.** `.env` is gitignored as a backstop, and `.env.example` holds names only.

### AWS / Cognito (for `zim_incident`)

The `cognito_lookup_user` tool reads users from Cognito. **It is read-only:** it only calls `ListUsers`, `AdminGetUser` and `AdminListGroupsForUser`.

1. Ask an AWS admin to assign you the **`ReadOnlyAccess`** permission set on the ZIM account. With it, AWS denies any write, so read-only doesn't rely on our code.
2. Add an SSO profile to `~/.aws/config`. Get the real account ID and start URL from your AWS admin (they're never stored in this repo):
   ```ini
   [profile <your-profile>]
   sso_session = <sso-session>
   sso_account_id = <aws-account-id>
   sso_role_name = ReadOnlyAccess
   region = <region>

   [sso-session <sso-session>]
   sso_start_url = https://<your-sso-id>.awsapps.com/start
   sso_region = us-east-1
   sso_registration_scopes = sso:account:access
   ```
3. Sign the CLI in: `aws sso login --sso-session <sso-session>`. Signing in to the web portal isn't enough. Then `aws sts get-caller-identity --profile <your-profile>` should show the `ReadOnlyAccess` role.
4. In the 1Password item, add fields:
   ```
   AWS_PROFILE=<your-profile>
   COGNITO_POOLS={"zim":"<region>_XXXXXXXXX"}
   ```
   Add more pools as more keys, e.g. `{"zim":"...","other":"..."}`. The region comes from the pool ID.
5. Check: `./run.sh -- uv run python -c "from app.core.langgraph.tools import cognito_lookup_user as t; print(t.invoke({'query':'<email>'}))"`, or with the server running:
   ```bash
   curl -X POST localhost:8000/api/v1/workflows/zim_incident/find-user \
     -H 'Content-Type: application/json' -d '{"email":"<email>"}'   # 200 user(s) | 404 not found
   ```
6. Login triage with Claude (traced in LangSmith project `incident-trawlers-zim_incident`):
   ```bash
   curl -X POST localhost:8000/api/v1/workflows/zim_incident/runs -H 'Content-Type: application/json' \
     -d '{"prompt":"User <email> says they cannot log in. What is wrong and what should support do?"}'
   ```
   The `answer` has Verdict, Evidence, Likely cause, Support fix, Confidence, Couldn't check and Links (the user's page in the Cognito console; sign in to the ZIM AWS account first).

- **SSO profile expired?** Run `aws sso login --profile <name>`.
- **Docker:** the container has no `~/.aws`, so this tool only works when you run the app locally.
- **User details (email, phone, name) land in `tracelogs/`**, and in LangSmith if tracing is on.

### Stripe (for `zim_incident`, ZIM staff only)

**Each ZIM app has its own Stripe account** in one Stripe organisation. They are separate accounts, not Connect accounts, and **a key only works in the account that created it**. So there's one key per account, configured like `COGNITO_POOLS`:

| 1Password field | Value |
|---|---|
| `STRIPE_ACCOUNTS` | `{"app-one":"acct_...","app-two":"acct_..."}`: name → account ID |
| `STRIPE_API_KEY_APP_ONE` | that account's restricted key (one field per name: upper case, non-letters → `_`) |

The `stripe_lookup_customer` tool searches every configured account (or one, with `account=`), finds a Stripe customer by email and returns their recent subscriptions, charges (with refunds and disputes) and invoices, each with a dashboard link. **It's read-only in two layers:** a restricted key that Stripe allows only to read, and code that only calls `list`. Output is minimised: the email is masked (`j***@domain`), and there are no names, addresses, card details or public invoice URLs.

**To add an account** (no code change):
1. In **that** account, in **Live mode**: Developers → API keys → Create restricted key, named `incident-trawlers-readonly`.
   - **Read:** Customers, Subscriptions, Charges and Refunds, Payment Intents, Payment Disputes, Invoices, Products, Prices.
   - **Everything else: None**, including every Connect permission.
2. Paste the key **straight into 1Password** as a new field `STRIPE_API_KEY_<NAME>`. Never put it in chat, Slack or a file.
3. Add `"<name>":"acct_..."` (from Stripe → Settings → Business) to `STRIPE_ACCOUNTS`. Dashboard links use it.
4. For Docker only: add `STRIPE_API_KEY_<NAME>` to `environment:` in `docker-compose.yml`.
5. Restart `./run.sh`.
Check: `./run.sh -- uv run python -c "from app.core.langgraph.tools import stripe_lookup_customer as t; print(t.invoke({'email':'<email>'}))"`.

- **Per-account errors** (the other accounts still answer):
  - `not configured` means that account has no key.
  - `missing Stripe permission for <x>` means the key lacks a Read permission.
  - `invalid or revoked key` means the key was rolled or deleted.
  - `resource_missing` means the object may be in a different account; it doesn't mean it was deleted.
- **Rate limits:** the keys share live limits with production. The SDK retries 429s twice with backoff.
- **No `STRIPE_ACCOUNTS` at all?** The tool returns `Error: Stripe not configured`, and Claude lists Stripe under "Couldn't check".
- **Dashboard links need a Stripe login**, so they're safe in traces. Amounts are in the smallest unit (1299 = 12.99).

## 3. LangSmith (optional: monitoring and debugging)

1. Sign in at https://eu.smith.langchain.com (**EU region**).
2. Settings → API Keys → create a key.
3. In the 1Password item, add fields:
   ```
   LANGSMITH_TRACING=true
   LANGSMITH_API_KEY=lsv2_...
   LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com
   LANGSMITH_PROJECT=incident-trawlers
   ```
4. Restart the server. The terminal says `LangSmith tracing on`.

- **Projects are created automatically**, one per workflow: `incident-trawlers-<workflow>`.
- Find a run by the `langsmith_run_id` in the API response or the trace file header.

## 4. Run

```bash
./run.sh                                          # http://localhost:8000/docs
```

```bash
curl localhost:8000/health                                   # {"status":"ok"}
curl localhost:8000/api/v1/workflows                         # list workflows
curl -X POST localhost:8000/api/v1/workflows/default/runs \
  -H 'Content-Type: application/json' -d '{}'                # run with its default prompt
```

To survey documents: put files and folders in `doc_intel_inbox/`, then `POST /api/v1/workflows/rakesh_doc_intel/runs` with `{}`. Its contents are gitignored.

**Check:** a new file appears in `tracelogs/default/`, and (if on) a run in LangSmith project `incident-trawlers-default`.

### Or with Docker

```bash
./run.sh docker                                  # same API on http://localhost:8000
docker compose down
```

- Settings are passed through from `./run.sh` (1Password) by name; see `environment:` in `docker-compose.yml`.
- Traces are written to `./tracelogs` on your machine via a volume.
- **The agent's `run_shell` / `write_file` run inside the container**, so it can't touch your real files.
- **Only this machine can reach it:** compose publishes `127.0.0.1:8000`, because the API has no login. Don't change it to `8000:8000`.
- Live code edits: uncomment the `./app` volume and `--reload` command in `docker-compose.yml`.

## 5. Postman

1. Postman → Import → `postman/Incident-Trawlers.postman_collection.json`.
2. Collection variables: `baseUrl` (default `http://localhost:8000`) and `workflow` (default `default`).
3. Run any request. Run requests save `lastTraceFile` and `lastLangsmithRunId` to the collection variables.
4. To read a run's answer formatted, open the response's **Visualize** tab (a collection script renders the Markdown; it loads `marked` from jsDelivr, so it needs internet).

**Share with the team:** commit the JSON file, or in Postman use Share → Via JSON link / a team workspace. Add a request here whenever a route is added.

## 6. Tests

```bash
./test.sh                     # unit tests for every tool (tests/tools/); prints ✅ / ❌ at the end
./test.sh -k cognito          # only tests matching "cognito" (extra args go to pytest)
```

- **Offline:** fake Stripe and boto3 clients, so no keys, AWS login or network are needed. Any real `STRIPE_*`/`AWS_*` variables are unset first.
- **Test personal data comes from 1Password, not the repo.** `./test.sh` loads the item `Incident-Trawlers-TestData` (Employee vault) through `./run.sh`. That item holds only fake `TEST_PII_*` fields: `EMAIL`, `NAME`, `PHONE`, `ADDRESS`, `CARD_LAST4` and `URL_TOKEN`. Edit the values freely and the tests adapt; never put real customer data there.
- **Teammates without that vault:** create your own Secure Note with the same six `TEST_PII_*` fields (any fake values), then run `OP_VAULT=<vault> OP_TEST_ITEM=<item> ./test.sh`. Plain `uv run pytest` stops with "Test data missing".
- Tests live in `tests/tools/stripe_lookup_customer/`, one file per operation: `_mask_email`, `_when`, `_link`, `_id`, `_list`/`_safe_list`, `_subscription`, `_charge`, `_invoice`, `_account_evidence`, `find_stripe_evidence`, the `@tool`, and the key-name lookup. Shared fakes and sample objects are in `conftest.py`.
- They check field mapping, links per account, list-only calls, per-account errors (403/401/429/`resource_missing`/no key), and that **no PII** (full email, name, phone, address, card, public invoice links) ever appears in the output.
- `tests/tools/cognito_lookup_user/`: `_console_url`, `_summarise`, `find_users` (email, sub or username dispatch, quote stripping, region and profile, unknown pool, read calls only) and the `@tool`. `test_output_has_no_pii` is a strict xfail until Cognito output is masked.
- Shared test PII loading is in `tests/pii.py`. A new tool's tests import from it.
- **Always-on guard (`tests/conftest.py`):** every test runs with `AWS_*`/`STRIPE_*`/`ANTHROPIC_*`/`LANGSMITH_*` removed, AWS config pointed at `/dev/null`, tracing off, and boto3, `StripeClient` and the network blocked. A test that forgets its fake fails with `RealServiceBlocked` instead of reaching production.
- `./test.sh` loads only the `TEST_PII_*` fields of the test item (`OP_FIELD_PREFIX=TEST_PII_`), and first unsets any Stripe, AWS, Anthropic, LangSmith or Cognito variables in your shell.

### Test target for the default workflow

```bash
cd sample_project && uv run pytest               # fails on purpose: calculator.divide is broken
```

## Troubleshooting

| Symptom                            | Fix                                                              |
| ---------------------------------- | ---------------------------------------------------------------- |
| `Can't read 1Password item ...`    | Unlock 1Password, enable CLI integration, check `OP_VAULT`/`OP_ITEM` |
| Settings empty / 401 on every run  | Started with `uv run uvicorn` instead of `./run.sh`              |
| `Error: Stripe not configured`     | Add `STRIPE_ACCOUNTS` + `STRIPE_API_KEY_<NAME>` to the 1Password item, restart `./run.sh` |
| Postman: `ECONNREFUSED`            | Server not running, or `baseUrl` points at the wrong port        |
| `uv: command not found`            | `brew install uv`, then open a new terminal                      |
| `ModuleNotFoundError: app`         | Run from the repo root, not inside `app/`                        |
| 502 with `AuthenticationError`     | `ANTHROPIC_API_KEY` missing or wrong in the 1Password item       |
| 502 with `GraphRecursionError`     | Raise `RECURSION_LIMIT` or tighten the prompt                    |
| Nothing in LangSmith               | `LANGSMITH_TRACING=true`, key set, EU endpoint, server restarted |
