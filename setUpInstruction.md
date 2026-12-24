# Setup

Everything needed to get Incident-Trawlers running, from a fresh machine to a traced run. **Add a section here whenever a new tool, service or key is needed.**

## 1. Install

| Tool           | Why                                                  | Install                                            |
| -------------- | ---------------------------------------------------- | -------------------------------------------------- |
| uv             | Python package manager; installs Python 3.13 for you | `brew install uv`                                  |
| git            | Repo is a submodule of `ML-Apprenticship`            | `git submodule update --init` from the parent repo |
| Docker Desktop | Optional: run the API in a container                 | docker.com/products/docker-desktop                 |
| Postman        | Optional: shared request collection                  | postman.com/downloads                              |
| 1Password CLI  | Optional: load settings from 1Password, see step 2   | `brew install 1password-cli jq`                    |

```bash
uv sync                      # creates .venv and installs pyproject.toml's dependencies + the dev group
```

## 2. Settings: `.env`, or 1Password (opt-in)

Every setting is an environment variable named after a field on `Settings` in `app/core/config.py`, upper-cased. `.env.example` lists them all. Fill them in whichever way suits you; the app reads both.

**A. `.env` (default, nothing to install)**

```bash
cp .env.example .env         # gitignored; set ANTHROPIC_API_KEY, leave the rest as they are
uv run uvicorn app.main:app --reload
```

**B. 1Password (optional, no key on disk)**

Keep the settings as fields on a 1Password item, and `./run.sh` loads them at launch into the app's process only. Nothing is written to disk, and `op run` masks the values if anything prints them.

1. Install the CLI: `brew install 1password-cli jq`, then 1Password app → Settings → Developer → "Integrate with 1Password CLI".
2. Create an item (e.g. type *API Credential*). `./run.sh` looks for **`Incident-Trawlers`** in vault **`Employee`**: the team defaults in `.env.example`. To use another item, set it in your gitignored `.env` (names only, no secrets; a value exported in your shell wins over both):
   ```bash
   OP_VAULT=<your vault>
   OP_ITEM=<your item>
   # OP_ACCOUNT=<account>.1password.com   only if you're signed in to several 1Password accounts
   ```
3. Add one field per setting. **The field label is the env var name** (e.g. `ANTHROPIC_API_KEY`), and its value is the setting.
4. Run anything through `./run.sh` (Touch ID prompt):
   ```bash
   ./run.sh                    # the API, with --reload (also rebuilds Zimmer if changed and restarts Claude Desktop; SKIP_ZIMMER=1 to skip)
   ./run.sh docker             # the API in Docker
   ./run.sh -- <command>       # any command with the settings loaded
   ```
- **Add or change a setting:** edit the field in 1Password, then restart `./run.sh`.
- **AWS login is automatic:** if `AWS_PROFILE` is set and its SSO login has expired, `./run.sh` runs `aws sso login --profile <AWS_PROFILE>` (a browser sign-in) before starting. It's skipped for `./run.sh docker` or with `SKIP_AWS_LOGIN=1`.
- `./run.sh` also adds the opt-in `semantic` dependency group (torch, ~1 GB) for `mixpanel_event_lookup`. With A, add it yourself: `uv sync --group semantic`.

**Using both.** `uv run uvicorn` never touches 1Password: it reads your shell, then `.env`, then the code defaults. `./run.sh` puts the item's fields on top, so a 1Password value wins over the same name in `.env`, and anything the item doesn't have still comes from `.env` or the defaults. With 1Password you only need a `.env` to point at your own item (`OP_VAULT` / `OP_ITEM`) or to keep some settings local.

Where the ZIM sections below say "the 1Password item", a line in `.env` works the same.

| Setting             | Required | Where to get it                           |
| ------------------- | -------- | ----------------------------------------- |
| `ANTHROPIC_API_KEY` | **Yes**  | console.anthropic.com → API Keys          |
| `DEFAULT_MODEL`     | No       | Default `claude-sonnet-5-5`               |
| `RECURSION_LIMIT`   | No       | Default `20` node visits per run          |
| `MAX_COST_USD`      | No       | Budget per run in $; unset = none (a workflow's `max_cost_usd` wins) |
| `MAX_TOOL_RESULT_CHARS` | No   | Default `20000`: a bigger tool result is stored and Claude reads parts of it; `0` = no limit (a workflow's `max_tool_result_chars` wins) |
| `PROMPT_CACHING`    | No       | Default `true`: cheaper multi-step runs   |
| `TRACELOG_DIR`      | No       | Default `tracelogs`                       |
| `LOG_LEVEL`         | No       | `debug` \| `info` \| `warning` \| `error` |
| `LANGSMITH_*`       | No       | See step 3                                |
| `AWS_PROFILE`       | For ZIM  | See "AWS / Cognito" below                 |
| `COGNITO_POOLS`     | For ZIM  | See "AWS / Cognito" below                 |
| `STRIPE_ACCOUNTS`   | For ZIM  | See "Stripe" below                        |
| `STRIPE_API_KEY_<NAME>` | For ZIM | One per Stripe account; see "Stripe" below |
| `KIBANA_URL`        | For ZIM  | See "Kibana APM" below                    |
| `KIBANA_API_KEY`    | For ZIM  | See "Kibana APM" below                    |
| `KIBANA_BASIC_USER` / `KIBANA_BASIC_PASSWORD` | For ZIM | The nginx login in front of Kibana (the browser pop-up); replaces the key when set |
| `KIBANA_APM_ENVIRONMENT` | No  | Default `prod` (what the three services report as) |
| `KIBANA_APM_SERVICES` | No     | Default `["zim-api","zim-provider-connector","zim-timeseries"]` |
| `MIXPANEL_SERVICE_ACCOUNT_USERNAME` / `MIXPANEL_SERVICE_ACCOUNT_SECRET` | For ZIM | See "Mixpanel" below |
| `MIXPANEL_API_HOST` | No | Default `https://eu.mixpanel.com` (ZIM's projects are EU). Leave it out of 1Password: `op run` would conceal it in every link |
| `MIXPANEL_PROJECTS` | For ZIM | See "Mixpanel" below |

**`.env` is gitignored, so its values never reach git.** Never put a key anywhere else in the project.

### AWS / Cognito (for `zim_incident`)

The `cognito_lookup_user` tool reads users from Cognito. **It is read-only:** it only calls `ListUsers`, `AdminGetUser` and `AdminListGroupsForUser`. `cognito_user_counts` (users per app for `zim_insights`) also needs `DescribeUserPool`.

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
   The `answer` is short: Summary (what happened, category, confidence), Facts (UTC timeline, one link each, e.g. the user's page in the Cognito console; sign in to the ZIM AWS account first), Next steps ("needs sign-off" on anything that changes data) and Couldn't check.

- **SSO profile expired?** Run `aws sso login --profile <name>`.
- **Docker:** the container has no `~/.aws`, so this tool only works when you run the app locally.
- **User details are tokenised:** Claude, `tracelogs/`, the terminal and the API answer see `<EMAIL_1@gmail.com>`, `<NAME_1>`, `<PHONE_1>`. The real values only go to LangSmith (if tracing is on). See §3 for how to look a token up. The one exception is `POST /workflows/zim_incident/find-user`, which returns the real Cognito user directly (no Claude run).

### Stripe (for `zim_incident`, ZIM staff only)

**Each ZIM app has its own Stripe account** in one Stripe organisation. They are separate accounts, not Connect accounts, and **a key only works in the account that created it**. So there's one key per account, configured like `COGNITO_POOLS`:

| 1Password field | Value |
|---|---|
| `STRIPE_ACCOUNTS` | `{"app-one":"acct_...","app-two":"acct_..."}`: name → account ID |
| `STRIPE_API_KEY_APP_ONE` | that account's restricted key (one field per name: upper case, non-letters → `_`) |

The `stripe_lookup_customer` tool searches every configured account (or one, with `account=`), finds a Stripe customer by email (or by `stripe_id`: a `cus_` customer or `pi_`/`ch_` payment id from the database) and returns their recent subscriptions, charges (with refunds and disputes) and invoices, each with a dashboard link. **It's read-only in two layers:** a restricted key that Stripe allows only to read, and code that only calls `list`, `search` and `retrieve`. Output has the customer's email, name and phone (tokenised for Claude by the PII vault, real in the answer) but no addresses, card details or public invoice URLs.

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

### Kibana APM (for `zim_incident`, ZIM staff only)

ZIM's Kibana tracks `zim-api`, `zim-provider-connector` and `zim-timeseries` with Elastic APM. Four read-only tools read **production only** (`KIBANA_APM_ENVIRONMENT`), through Kibana's internal APM API (the same calls the APM pages make):

| Tool | Gives |
|---|---|
| `apm_service_health` | Throughput, avg latency and failure rate per service, now vs 1 day (or 1 week) earlier |
| `apm_errors` | Error groups (type, masked message, culprit, count, last seen), optionally for one user |
| `apm_error_detail` | The latest sample of one error group: app stack frames (file, line, code), request route/status, trace id |
| `apm_endpoints` | Endpoints worst first by p95 latency, failure rate or throughput, optionally for one user |

`zim-api` records each request's user as `user.name` = their **Cognito sub**, so `user_sub=` chains from `cognito_lookup_user`. The other two services don't record users. Every result has Kibana links with absolute times (a Kibana login is needed to open them).

**Create the key** (Kibana → Stack Management → Security → API keys → Create API key):

1. Name `incident-trawlers-readonly`, set an expiry, and turn on **Control security privileges** with these role descriptors (nothing else):
   ```json
   {"incident-trawlers-apm-read": {
     "indices": [{"names": ["traces-apm*", "logs-apm*", "metrics-apm*", "apm-*"], "privileges": ["read", "view_index_metadata"]}],
     "applications": [{"application": "kibana-.kibana", "privileges": ["feature_apm.read"], "resources": ["*"]}]
   }}
   ```
2. Copy the encoded key into a new field `KIBANA_API_KEY` on the 1Password item yourself. Never paste it in chat or a file.
3. Add `KIBANA_URL` (the Kibana base URL, e.g. `https://<kibana-host>`, no trailing path). It's an internal host, so it lives in 1Password, not the repo.
4. Restart `./run.sh`.

**nginx in front of Kibana:** ZIM's Kibana sits behind nginx basic auth (the browser pop-up), which uses the same `Authorization` header as an API key, so the key alone gets a 401 from nginx. Until nginx lets `ApiKey` requests through, set `KIBANA_BASIC_USER`/`KIBANA_BASIC_PASSWORD` in 1Password; they replace the key. Use a read-only user, not `elastic` (superuser): with `elastic`, only the code's GET allow-list keeps the tools read-only.

Check: `./run.sh -- uv run python -c "from app.core.langgraph.tools import apm_service_health as t; print(t.invoke({}))"`.

- **Read-only in two layers:** the key can only read (Kibana refuses writes with 403), and the code only sends GETs to an allow-list of paths (`PATHS` in `app/services/kibana_apm.py`).
- **Masked:** emails become `j***@domain`, and tokens, JWTs, keys and query strings are removed. Request bodies, headers, cookies, frame variables and user fields other than the sub are never returned.
- **Errors:** 401 means the key is invalid or expired, and 403 means it's missing APM read. "Internal APM API changed" means Kibana was upgraded and a path in `PATHS` moved, so check it against the APM page's network calls.
- **No `KIBANA_URL`/`KIBANA_API_KEY`?** The tools return `Error: Kibana isn't configured`, and Claude lists Kibana under "Couldn't check".

### Mixpanel (switched off)

**Mixpanel is switched off** (`ENABLED = False` in `app/services/mixpanel.py`): Mixpanel restricted our service account, and ZIM asked us not to risk the company account. No workflow uses these tools and their integration tests skip. The setup below is kept for if ZIM agrees to turn it back on.

ZIM's apps send their events to Mixpanel (EU data residency, one project per app). Four read-only tools read **production events only** through Mixpanel's Query API, and a fifth looks up what the events mean:

| Tool | Gives |
|---|---|
| `mixpanel_failures_overview` | Every failure event (Purchase Failed, User Registration Failed...) in every project, this period vs the previous one, spikes flagged |
| `mixpanel_events` | Every event in one project with its count, failures first |
| `mixpanel_event_counts` | One event per day or hour vs the previous period, optionally by app version, platform, provider, plan... |
| `mixpanel_user_activity` | One user's events (found by email): time, event, app version, platform, provider, plan |
| `mixpanel_event_lookup` | What events mean, searched by meaning ("charged but no eSIM"): exact names, business meaning, kind, before/after the backend call, caveats, plus the matching business metric. Reads the local catalogue; no Mixpanel queries |
| `mixpanel_metric` | A business number (plans purchased, discounts used, invite sign-ups...) summed across apps, each part with a link (for `zim_insights`) |
| `mixpanel_top_inviters` | Who brought in the most new customers through Invite a Friend (for `zim_insights`) |
| `mixpanel_query` | Any read-only Mixpanel report (segmentation with any filter or breakdown, sums, funnels, retention, saved reports) over any period |

**Create the service account** (Mixpanel → Organization Settings → Service Accounts → Add):

1. Name `incident-trawlers-readonly`, the longest expiry offered, role **Consumer** (read-only) on every ZIM project.
2. Copy the secret into a new field `MIXPANEL_SERVICE_ACCOUNT_SECRET` on the 1Password item yourself (it's shown once). Never paste it in chat or a file. Add the username as `MIXPANEL_SERVICE_ACCOUNT_USERNAME`.
3. Add `MIXPANEL_PROJECTS` (JSON): project name → `{"id", "workspace", "tz", "env"}`, where `tz` is the project time zone (Project Settings → Overview) and `env` is the event property holding the environment (`Environment` in the apps, `environment` in B2B, `null` if none).
4. Restart `./run.sh`.

Check: `./run.sh -- uv run python -c "from app.core.langgraph.tools import mixpanel_failures_overview as t; print(t.invoke({}))"`.

- **Read-only in two layers:** the Consumer role can't change anything, and the code only calls the Query API paths in `PATHS` (`app/services/mixpanel.py`).
- **Masked:** only app-context properties are returned (`SAFE_PROPERTIES`: app version, platform, OS, provider, plan, payment method, country, model). Emails, names, ids, city and promo codes never are.
- **Rate limit:** Mixpanel allows 60 queries an hour. The client caches answers for 5 minutes and stops at 50 queries an hour.
- **Tests:** unit tests run in `./test.sh` (fake Mixpanel); integration tests in `./integration_test.sh -k mixpanel` (about 35 queries of the 60 Mixpanel allows an hour).
- **Not configured?** The tools return `Error: Mixpanel isn't configured`, and Claude lists Mixpanel under "Couldn't check".

**Event catalogue for `mixpanel_event_lookup` (local only, ZIM staff):**
- **The file:** `data/mixpanel-semantic.json` holds what each event means (validated by ZIM). `data/` is gitignored, so it never leaves your machine, and teammates without it get `Error: no Mixpanel catalogue`.
  - Ask a ZIM engineer for a copy.
  - It is the source of truth for event meanings, so edit it when a meaning changes. The tool picks the change up without a restart.
- **The model:** embeddings come from `sentence-transformers` (dependency group `semantic`, installed by `uv sync`). The first call downloads `all-MiniLM-L6-v2` (~90 MB) to `~/.cache/huggingface`.
  - The first call in a process takes about 30 s, while torch and the model load. Later calls are near-instant.
- **Docker:** the image leaves the `semantic` group out (torch is ~1 GB) and has no `data/`, so the tool returns an error there.
- **Tests:**
  - Unit tests use a fake encoder (offline).
  - `./integration_test.sh -k mixpanel_event_lookup` uses the real model, plus 1 Mixpanel query to check the catalogue against the live events.

### ZIM database copy (for both ZIM workflows, ZIM staff only)

`db_query` and `db_schema_lookup` read a **local** Postgres copy of production (`prod-testing`, Docker, refreshed by hand weekly). The tool only ever connects to this machine. Claude may run any SQL, but every call runs as a non-superuser read-only role and is rolled back, so the data never changes.

1. Get `data/zim-config.json` from a ZIM teammate (local only, never committed: this repo is public). Its `db` section holds the schema rules (read-only role, blocked and tokenised columns, id prefixes, the `data_as_of` query) and the container's port, database and user; without it the DB tool refuses to run. It also holds the app display names.
2. Run the copy on the port in that file. Publish it on loopback only: `-p 127.0.0.1:<port>:5432`, not `<port>:5432` (that is reachable from your network).
3. Add to the `Incident-Trawlers` 1Password item: `ZIM_DB_PASSWORD` (the container's `POSTGRES_PASSWORD`). Optional overrides: `ZIM_DB_HOST` (default 127.0.0.1), `ZIM_DB_PORT`, `ZIM_DB_NAME`, `ZIM_DB_USER`.
4. To refresh from a new dump (replaces the whole database, then rebuilds the user -> app maps from Cognito + Stripe, read-only, a few minutes):
   ```bash
   scripts/refresh_local_db.sh ~/Documents/ProdDBDumps/<dump>.sql
   ```
   The maps go to `data/zim-db-user-apps.csv` and `data/zim-db-stripe-customers.csv` (local only). To rebuild only the maps: `./run.sh -- uv run python scripts/build_user_apps.py`.
5. The catalogue `data/zim-db-semantic.json` (what each table and status means + verified SQL) is local only: ZIM staff keep their own copy. `MD DOCS/IncidentTrawlers/ZIM_DB.md` is the readable version.

- **Nothing identifying leaves the tool:** user, account, order and payment ids, Stripe ids, Cognito subs, discount codes and account names come back as tokens (`<ID_1>`, `<NAME_1>`), even renamed or inside text. Claude, the trace files and test reports only see tokens; the person asking gets real values in the final answer. The tool won't run outside a tokenising workflow.
- **If the refresh drops the read-only role**, the tool refuses to run ("never runs as a superuser"): restore the role with the dump.
- **Tests:** `./test.sh` (fake connection, made-up test config); `./integration_test.sh -k db_tool` (the real local copy; checks an UPDATE leaves the data unchanged). ZIM integration tests in `tests/zim/integration/` are local only (gitignored): get them from a ZIM teammate.

### Business numbers: `zim_insights` (ZIM staff only)

Leadership questions ("how many plans were sold last month?", "who is our top inviter?") go to the `zim_insights` workflow. It answers with a confident number, a "How we got it" sum and sources.

```bash
curl -s -X POST localhost:8000/api/v1/workflows/zim_insights/runs -H 'Content-Type: application/json' \
  -d '{"prompt": "How many plans were sold last month, by app?"}' | jq -r .answer
```

- **Needs:** the ZIM database copy (above) for counts (plans sold, domestic subscriptions, top-ups, sign-ups, referrals, discounts used), Stripe for money and active subscriptions (`stripe_sales_summary` and `stripe_active_subscriptions`, same keys as `stripe_lookup_customer`; read access to subscriptions, charges and products), and Cognito for users per app (`cognito_user_counts`) and to name people.
- **Definitions** (what counts as a plan sold, and so on) live in the DB catalogue's `metrics` (local only). Change what a number counts there.
- **Confidence** of the Stripe numbers is in the logs, not the answer: `confidence 0.85 (high): ...` lines in the terminal, `tracelogs/zim_insights/` and LangSmith.
- **Tests:** `./test.sh` (fakes); `./integration_test.sh -k "db_tool or sales_summary"`.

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
- **LangSmith is the only place with real personal data, so the workspace must be ZIM staff only** (never course teammates).
- **Looking up a token** (e.g. `<EMAIL_1@gmail.com>` in an answer): open the run by its `langsmith_run_id`. The top run (`<workflow>`) shows the real prompt, the real answer and the `token_map`. Each `<tool> (real values)` step shows what the tool really sent and got. The `ChatAnthropic` steps show tokens, because that's all Claude saw.
- Failed runs show as errors and carry a `failed:<kind>` tag (e.g. `failed:output`); filter the run list by tag to see one kind.

## 4. Run

```bash
uv run uvicorn app.main:app --reload             # http://localhost:8000/docs (or ./run.sh with 1Password)
```

```bash
curl localhost:8000/health                                   # {"status":"ok"}
curl localhost:8000/api/v1/workflows                         # list workflows
curl -X POST localhost:8000/api/v1/workflows/default/runs \
  -H 'Content-Type: application/json' -d '{}'                # run with its default prompt
```

To survey documents: put files and folders in `doc_intel_inbox/`, then `POST /api/v1/workflows/rakesh_doc_intel/runs` with `{}`. Its contents are gitignored. The run records each document in its state (visible in the trace) and writes `doc_intel_inbox/_digest.md` locally or `doc_intel_inbox/.reports/_digest.md` with Docker Compose. The report contains findings across documents. It takes a minute or two for a handful of files.

**Check:** a new file appears in `tracelogs/default/`, and (if on) a run in LangSmith project `incident-trawlers-default`.

### Or with Docker

```bash
docker compose up --build                        # same API on http://localhost:8000 (or ./run.sh docker with 1Password)
docker compose down
```

- Settings come from `.env` (`env_file:` in `docker-compose.yml`). With `./run.sh docker`, the names under `environment:` are passed from 1Password instead and win.
- Compose expands `$NAME` inside `.env` values. A value with a literal `$` (some passwords) needs single quotes, `KEY='pa$$word'`, or Docker gets a different value than `uv run` does.
- Traces are written to `./tracelogs` on your machine via a volume.
- **The agent's `run_shell` / `write_file` run inside the container**, so it can't touch your real files.
- **Only this machine can reach it:** compose publishes `127.0.0.1:8000`, because the API has no login. Don't change it to `8000:8000`.
- Live code edits: uncomment the `./app` volume and `--reload` command in `docker-compose.yml`.

### From Claude Desktop: @Zimmer (ZIM staff only)

The separate `zimmer-mcp` project (`~/Documents/GitHub/zimmer-mcp`, see its README) is a tiny MCP server. With this API running, writing `@Zimmer <question>` in Claude Desktop sends the question to `zim_insights` (business numbers) or `zim_incident` (a customer's problem) and shows the answer unchanged.

## 5. Postman

1. Postman → Import → `postman/Incident-Trawlers.postman_collection.json`.
2. Collection variables: `baseUrl` (default `http://localhost:8000`) and `workflow` (default `default`).
3. Run any request. Run requests save `lastTraceFile` and `lastLangsmithRunId` to the collection variables.
4. To read a run's status, typed output and answer at a glance, open the response's **Visualize** tab. It shows them as plain text, never rendered HTML, so an answer can't load images or run script.

**Share with the team:** commit the JSON file, or in Postman use Share → Via JSON link / a team workspace. Add a request here whenever a route is added.

## 6. Tests

There are two kinds of test, one folder each, and one subfolder per tool in both:

| Kind | Folder | Run | What it touches |
|---|---|---|---|
| **Unit** | `tests/zim/unit/<tool>/` | `uv run pytest` (or `./test.sh`) | Nothing real: fake Cognito, Stripe and Kibana. Safe for anyone. |
| **Integration** | `tests/zim/integration/<tool>/` | `./integration_test.sh` | The real services (prod Cognito, every Stripe account, prod Kibana APM), read-only. ZIM staff only. |

### Unit tests

```bash
uv run pytest                 # every offline test: the harness (tests/) + every tool (tests/zim/unit/); nothing to set up
uv run pytest -k cognito      # only tests matching "cognito"
./test.sh                     # opt-in: the same with your own TEST_PII_* from 1Password; prints ✅ / ❌ at the end
```

- **Offline.** Fake Stripe, boto3 and Kibana clients, so no keys, AWS login or network are needed. Any real `STRIPE_*`/`AWS_*`/`KIBANA_*` variables are unset first.
- **Test personal data is made up.** `tests/pii.py` defaults to placeholders on reserved domains and numbers (nobody real).
  - To test other values, set the six `TEST_PII_*` variables: `EMAIL`, `NAME`, `PHONE`, `ADDRESS`, `CARD_LAST4` and `URL_TOKEN`.
  - `./test.sh` loads them from the 1Password item `OP_TEST_ITEM` (default `Incident-Trawlers-TestData` in vault `OP_VAULT`; override either in `.env`). Never put real customer data there.
- **Tests that need the `semantic` group** (embedding search) skip without it; `uv sync --group semantic` or `./test.sh` runs them.
- **Layout:** one folder per tool, one `test_<operation>.py` per function, fakes in each folder's `conftest.py`.
  - `tests/zim/unit/stripe_lookup_customer/`
  - `tests/zim/unit/cognito_lookup_user/`
  - one folder for each `apm_*` tool
  - `tests/zim/unit/kibana_apm/`: the shared Kibana client, `mask_text` and helpers
  - The fake Kibana (`kibana_setup`, in `tests/zim/unit/apm_fakes.py`) fails on any path a test didn't expect.
- **What they check:**
  - field mapping
  - links
  - read-only calls
  - every error path, as `"Error: ..."` text and never a raise
  - that **no personal data** reaches the output: emails, names, phones, addresses, cards, ICCIDs, tokens, query strings

  Cognito output isn't masked yet, so `test_output_has_no_pii` and `test_no_match_message_has_no_email` are strict xfails.
- **Always-on guards:**
  - `tests/conftest.py` (every test): every key removed (`*_KEY`/`*_SECRET`/`*_TOKEN`/`*_PASSWORD` and `AWS_*`/`STRIPE_*`/`ANTHROPIC_*`/`LANGSMITH_*`), LangSmith off and the network blocked.
  - `tests/zim/conftest.py` (ZIM tests): `COGNITO_*`/`KIBANA_*`/`MIXPANEL_*` removed, AWS config pointed at `/dev/null`, and boto3, `StripeClient`, Kibana and Mixpanel blocked. A test that forgets its fake fails with `RealServiceBlocked`.
  - Tests marked `live` or `integration` skip both.

### Integration tests (ZIM staff only)

```bash
./integration_test.sh              # every tool's integration test + the cross-tool scenarios
./integration_test.sh -k stripe    # one tool
```

- **Read-only** calls to the real services. The run loads only `KIBANA_*`, `STRIPE_*`, `AWS_PROFILE`, `COGNITO_POOLS` and `IT_*` from the 1Password item (never Anthropic or LangSmith keys), and signs you in to AWS SSO if needed.
- **Known account:** the Cognito and Stripe tests look up **your own ZIM account**, `IT_ACCOUNT_EMAIL` in the item. It is never in the repo.
- **Report:** each run writes `tests/output/integration-<time>.md`: a results table, what each test found, and clickable links. `tests/output/` is gitignored because it holds prod data, so don't share it.
- **One test per tool, each a made-up support issue:**

| Tool | Issue | Checks |
|---|---|---|
| `cognito_lookup_user` | "Jake can't log in" | your account: 1 user, CONFIRMED, enabled, found again by sub, console link, APM by sub; an unknown email gives "No user" |
| `stripe_lookup_customer` | "I paid but can't see my plan" | every account's key works, the output is masked, every link uses its own `acct_`; **each key is refused a write** |
| `apm_service_health` | "Is the backend down?" | all 3 services have data in the last hour, and the connector's/timeseries' queue handlers are flowing (not < 30% of yesterday); the outage window failed more than today |
| `apm_errors` | "Usage frozen on my old Bondio eSIM" | Bondio 410 groups exist, ICCIDs masked, every service answered; one user's activity and failed requests split by 5xx/401/403/other 4xx/404 |
| `apm_error_detail` | "Notifications won't turn on: where in the code?" | outage group → `dynamic.service.ts` line, 500, route, user, trace link |
| `apm_endpoints` | "Plans screen slow, Bondio import broken" | `GET /plans` p95 > 2 s, `/orders/validate` 4–15 s; the CDR cron (`cli`) is failing |

- **Cross-tool scenarios** (`tests/zim/integration/scenarios/`): 7 real prod incidents found by research, each as a support ticket:
  1. push outage
  2. slow screens
  3. usage not updating
  4. Bondio
  5. one customer
  6. user refused at login (APM → Cognito → Stripe, reporting whether a card decline explains it)
  7. hidden connector failures
- **Real data changes,** so a failure can mean a bug was fixed, got worse, or aged out of APM's retention (request and error events are kept about 5 weeks). Read the message. The tests on the 19-26 Nov outage skip once it's gone.

### Workflow evaluations

Run these commands from the project root. The included cases use synthetic data and temporary inboxes.

```bash
uv run pytest tests/evals -q --eval-report                # offline, scripted model
uv run pytest tests/evals -q --eval-runs=3 -k outage     # repeat one case with fresh fixtures
uv run pytest tests/evals -q -m live --eval-live --eval-report  # paid Claude calls, requires ANTHROPIC_API_KEY
```

The live examples set a budget of $0.25 per run, respecting lower configured limits. A run can exceed
its budget by one graph step. Repetitions are billed separately. The optional report replaces
`tests/output/evaluations.json` (gitignored). See [how to add a case](tests/evals/README.md).

### Test target for the default workflow

```bash
uv run pytest                                    # every offline test: fake Claude and fake services, no keys, no network
uv run pytest -m live                            # one real run of the default workflow (needs ANTHROPIC_API_KEY, ~2 cents)
cd sample_project && uv run pytest               # test target: fails on purpose, calculator.divide is broken
```

## Troubleshooting

| Symptom                            | Fix                                                              |
| ---------------------------------- | ---------------------------------------------------------------- |
| `Can't read 1Password item ...`    | Unlock 1Password, enable CLI integration, check `OP_VAULT`/`OP_ITEM` (and `OP_ACCOUNT`) in `.env` |
| Settings empty / 401 on every run  | No `.env` (copy `.env.example`), or with 1Password: started with `uv run uvicorn` instead of `./run.sh` |
| `Error: Stripe not configured`     | Add `STRIPE_ACCOUNTS` + `STRIPE_API_KEY_<NAME>` to `.env` or the 1Password item, restart |
| `Error: Kibana isn't configured`   | Add `KIBANA_URL` + `KIBANA_API_KEY` to `.env` or the 1Password item, restart |
| `Kibana's internal APM API changed` | Kibana was upgraded: update `PATHS` in `app/services/kibana_apm.py` |
| Postman: `ECONNREFUSED`            | Server not running, or `baseUrl` points at the wrong port        |
| `uv: command not found`            | `brew install uv`, then open a new terminal                      |
| `ModuleNotFoundError: app`         | Run from the repo root, not inside `app/`                        |
| `"status": "failed"`, `error.kind` `model`  | `ANTHROPIC_API_KEY` missing or wrong in `.env` / the 1Password item (see `error.message`) |
| `"status": "failed"`, `error.kind` `limit`  | `error.message` says which: raise `RECURSION_LIMIT`, the workflow's `max_cost_usd` (or `MAX_COST_USD`), or tighten the prompt |
| `"status": "failed"`, `error.kind` `output` | Claude's answer didn't fit the workflow's `output_schema`; read the trace's `respond` step |
| 422 on a run                       | `input` doesn't match the workflow's `input_schema` (see `GET /api/v1/workflows`) |
| Nothing in LangSmith               | `LANGSMITH_TRACING=true`, key set, EU endpoint, server restarted |
