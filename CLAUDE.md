# CLAUDE.md

FastAPI + LangGraph + Claude agent harness: one shared agent loop runs many **workflows**, each picking its own state schema, tools and prompt, triggered over HTTP. Layout follows the fastapi-langgraph-agent-production-ready-template minus its extras (auth, DB, memory, metrics).

**Read `architecture.md` before structural changes, and update it when they happen.**

**`setUpInstruction.md` is the setup guide (install, `.env`, LangSmith, run, troubleshooting). Update it whenever you add a tool, service, API key, setting or command someone needs to set up.**

This folder is a git submodule of `ML-Apprenticship` (`.git` → `../.git/modules/Incident-Trawlers`).

## Commands

uv is the package manager. **Settings come from 1Password, never a `.env`:** `./run.sh` loads the fields of the `Incident-Trawlers` item (Employee vault) into the process at launch. See `setUpInstruction.md` §2. Run everything from the repo root (imports are absolute: `from app.core.langgraph import Workflow`).

```bash
uv sync
./run.sh                                          # :8000, docs at /docs (settings from 1Password); rebuilds Zimmer + restarts Claude Desktop (SKIP_ZIMMER=1 skips)
./run.sh -- uv run python -c "..."               # any command with the settings loaded
curl -X POST localhost:8000/api/v1/workflows/default/runs -H 'Content-Type: application/json' -d '{"prompt": "..."}'
./test.sh                                        # every offline test: the harness (tests/) + every tool (fake Stripe/AWS/Kibana/Mixpanel clients; test PII from 1Password)
cd sample_project && uv run pytest               # test target for the default workflow
./integration_test.sh                            # integration tests: real Cognito/Stripe/Kibana/Mixpanel/ZIM DB, read-only, staff only
scripts/refresh_local_db.sh <dump.sql>      # reload the local prod-testing DB from a new dump + rebuild the user -> app maps
./run.sh docker                                  # same API in a container, traces in ./tracelogs
./run.sh -- uv run python -m bench.run              # impossible bench: zim_insights shortcut rate per task (real Claude, fake tools; -n runs, -t task)
uv run python -m bench.run --dry-run              # same path with a scripted model, no Claude (also in ./test.sh)
```

**`sample_project/calculator.divide` is deliberately broken** (`return a + b`) so the default workflow has something to find. Don't fix it unless asked. Leave `sample_project/agent.py`, `LCAgent.py` and `LGAgent.py` (the original reference agents) as they are.

## Rules

- **New or changed route → update `postman/Incident-Trawlers.postman_collection.json`** so the team's collection stays complete.
- **Routes hold no agent logic.** `app/api/` validates, looks up `WORKFLOWS[name]` and returns `app/schemas/run.py` types.
- **Graph wiring lives only in `app/core/langgraph/`.** `build_agent` creates the model inside the function, so each workflow's Claude only sees its own tools. Don't add a module-level model.
- **Keep `app/core/` thin:** add to it only once two workflows need something.
- **Workflows are config.** `app/workflows/<name>.py` defines `WORKFLOW = Workflow(...)` and must be added to `WORKFLOWS` in `app/workflows/__init__.py`.
- **State schemas extend `AgentState`** (`app/schemas/graph.py`); extra fields need starting values in `initial_state`. `ToolNode` only writes `messages`, so other fields need a node of their own.
- **Tools:** one `@tool` per file in `app/core/langgraph/tools/`. Catch exceptions and return `"Error: ..."`, never raise.
- **A workflow that gets prod-data tools gets no file or shell tools** (`read_file`, `write_file`, `run_shell`): it reads attacker-influenced text (e.g. a Cognito name), so a prompt injection must have nothing to call.
- **The API has no login:** Docker publishes it on `127.0.0.1` only, and Postman shows answers as plain text (`textContent`), never rendered HTML.
- **Tool tests come in two kinds, one subfolder per tool in each.** **Unit** (`tests/zim/unit/<tool>/`, `./test.sh`): one `test_<operation>.py` per function, fakes in `conftest.py`. **Integration** (`tests/zim/integration/<tool>/`, `./integration_test.sh`): one made-up support issue per tool against the real service, read-only, discovering ids at run time (your account comes from `IT_ACCOUNT_EMAIL` in 1Password); its report goes to `tests/output/` (gitignored). New tool → both. Unit tests: Never call real services or use real keys: `tests/conftest.py` blanks every key, turns LangSmith off and blocks the network for every test, and `tests/zim/conftest.py` blocks boto3, `StripeClient`, Kibana, Mixpanel and `psycopg.connect` (with `tests.guard.blocked`), so a forgotten fake fails loudly. Only tests marked `live` or `integration` skip the guards. **No personal values in test files:** names, emails, phones and addresses come from `TEST_PII_*` in the 1Password item `Incident-Trawlers-TestData` (see `tests/pii.py`); generic placeholders like `a@b.com` are fine. Change the tool → run `./test.sh`.
- **Settings:** `app/core/config.settings`, never `os.environ`. New setting → field on `Settings` + a field on the 1Password item.
- **Secrets never go in the project.** No `.env` with values, no keys in code, docs, Postman or chat. This repo is shared with course teammates.
- **PII tokenising is opt-in, and `zim_incident` and `zim_insights` turn it on** (`Workflow(tokenise_pii=True)`, `app/services/pii_vault.py`). `build_agent` then wraps every tool, so a new tool needs no code: Claude gets tokens (`<EMAIL_1@domain>`, `<NAME_1>`, `<PHONE_1>`, `<ADDRESS_1>`, `<BIRTHDATE_1>`, `<ID_1>`), the tool gets real values, and the trace file and terminal only ever hold tokens. **Claude never sees real values; the people asking do.** `reveal_pii_in_answer=True` (both ZIM workflows) swaps the real values back into the API answer only (`state["answer"]`, after the trace is written), for ZIM staff asking through the API or Zimmer. Real values also go to LangSmith (parent run: real prompt, answer and token map; `<tool> (real values)` steps), and the LangSmith workspace is ZIM staff only. Detection: email/phone regex + the `PII_FIELDS` JSON keys (a plain `name` only next to a person key; Mixpanel `distinct_id`/`$device_id`/`$city` too). A tool returning a new kind of personal field → add its key to `PII_FIELDS`. Tools still leave out what nobody needs (cards, addresses, secrets, public invoice URLs). Tests: `tests/pii_vault/` and `tests/zim/unit/pii_vault/`.
- **Prod-data tools are read-only and minimised.** `cognito_lookup_user`, `cognito_user_counts`, `stripe_lookup_customer`, `stripe_sales_summary`, `stripe_active_subscriptions`, the `apm_*`, the `db_*` and the `mixpanel_*` tools only call read APIs, aren't in `TOOLS`, and return links as evidence. Stripe output has the customer's email, name and phone (tokenised by the vault) but never addresses, cards or public invoice URLs.
- **Kibana APM tools (`apm_*`, in `app/core/langgraph/tools/apm_tool/`) are read-only, prod-only and masked.** They go through `app/services/kibana_apm.py`: GETs only to the `PATHS` allow-list, `environment` always `KIBANA_APM_ENVIRONMENT`, services only from `KIBANA_APM_SERVICES`, and free text through `mask_text`. Never return frame vars, headers, bodies or query strings. A new APM call means a new `PATHS` entry plus a test. Request and error events are only kept about 5 weeks (`RAW_RETENTION_DAYS`): older windows return a `retention` warning so an empty result reads as "deleted", never "no activity".
- **DB tools (`db_query`, `db_schema_lookup`, in `app/core/langgraph/tools/db_tool/`) read Jake's local `prod-testing` Postgres** (Docker on loopback, a prod copy refreshed by hand weekly) through `app/services/zim_db.py`.
  - **No ZIM schema in the repo (it's public):** table, column, role and database names, the blocked/tokenised column lists, id prefixes and the `data_as_of` query live in the `db` section of `data/zim-config.json` (local only, `app/services/local_config.py`). Without it the DB tool refuses to run. The same file holds the app display names (`cognito_apps`, `mixpanel_apps`, ...). Unit tests use the made-up `TEST_CONFIG` in `tests/zim/conftest.py`; never put real table, column, account or project names in tracked files. ZIM integration tests (`tests/zim/integration/`) are local only too (gitignored).
  - **Full freedom, clean data:** Claude may run any SQL (temp tables, several statements), but the core data must never change. Every call runs as a read-only role (no writes, not a superuser; the tool refuses to run if it's missing) and is **always rolled back**. Role/transaction escapes (`RESET ROLE`, `SET ROLE`, `set_config`, `COMMIT`, `DO`, `COPY`, file/backend functions) are refused up front. Don't add SELECT-only limits. Every SQL `db_query` runs (or refuses) is logged with its row count via `log()` (terminal + trace file, tokenised).
  - **This machine only:** `ZIM_DB_HOST` must be loopback.
  - **Never returned:** eSIM activation fields, provider payloads, secrets, hashes, notification payloads and invite/reward codes (`blocked_columns` in the local config). **Everything identifying is tokenised inside `zim_db.run`, before it leaves the module, and it refuses to run without a PII vault (only inside `tokenise_pii=True` workflows; tests set one):** source columns in `tokenised_columns` (user/account/order/payment ids, Stripe ids, Cognito subs, discount and campaign codes, account names), found by the table they really come from (Postgres reports it through aliases), plus id-shaped values anywhere (`id_value_re()`: UUIDs, Stripe ids, ZIM public ids, also inside free text and computed columns) and emails/phones. Catalogue values (countries, plan ids, statuses) stay readable. The semantic catalogue is refused if it contains any email, phone or id. A new identifying column → add it to `tokenised_columns` in the local config (+ a generic unit test).
  - **Which app:** the DB doesn't store it. `scripts/build_user_apps.py` (read-only, run after each refresh) writes `data/zim-db-user-apps.csv` (Cognito sub -> app, one pool per app) and `data/zim-db-stripe-customers.csv`; every call loads them as the session tables `user_apps` and `stripe_customers`.
  - **`data/zim-db-semantic.json`** (local only, never committed) is the source of truth for what tables, columns and statuses mean, plus verified example SQL per business metric; `db_schema_lookup` searches it by meaning (`app/services/zim_db_semantic.py`, no DB call). Keep `MD DOCS/IncidentTrawlers/ZIM_DB.md` in step.
  - Unit tests `tests/zim/unit/db_tool/` (fake connection); integration `tests/zim/integration/db_tool/`.
- **Mixpanel is switched off** (`ENABLED = False` in `app/services/mixpanel.py`): Mixpanel restricted our service account and ZIM asked us not to risk the company account. `call()` refuses before any request, no workflow has a `mixpanel_*` tool, and Mixpanel integration tests skip. Don't turn it back on without ZIM's OK. The code stays for later:
- **Mixpanel tools (`mixpanel_*`, in `app/core/langgraph/tools/mixpanel_tool/`) have full read access, prod only.** They go through `app/services/mixpanel.py`: every GET report in `PATHS` (Query API only, EU host, so nothing can be written), a Consumer service account, local/dev events filtered out, any date range (`app/services/periods.py`), any property breakdown, and a query budget per project under Mixpanel's 60/hour. `mixpanel_query` runs any of those reports. Personal values (emails, names, distinct/device ids, `$city`) are returned and tokenised by the vault; promo codes are shown as they are. Unit tests in `tests/zim/unit/mixpanel/` + one folder per tool (fake: `mixpanel_setup`); integration tests in `tests/zim/integration/mixpanel_*/`.
- **`mixpanel_event_lookup` searches `data/mixpanel-semantic.json` by meaning (embeddings) and makes no Mixpanel calls.**
  - `data/` is gitignored and local-only. Never commit the catalogue, and never copy its contents into tracked files.
  - The JSON is the source of truth for what events mean. Keep `MD DOCS/IncidentTrawlers/MIXPANEL_EVENTS.md` in step with it.
  - It describes what events mean today; don't add proposed events.
  - Every event has a plain `business` meaning, and `metrics` define the leadership numbers (e.g. `plans_purchased` = which events in which apps). Change a definition there, not in code.
- **`zim_insights` answers leadership's business questions.** Its prompt opens with one purpose per tool and never defaults to the DB: **signed-up users and the list of apps from `cognito_user_counts`** (live; the DB misses people who never finished setting up), counts of what happened from the DB copy (`db_schema_lookup` + `db_query`: plans sold, domestic subscriptions, top-ups as their own line, sign-ups in a period, referrals, discounts used), money from `stripe_sales_summary` (the DB only has charged amounts from Sep 2026 and its prices are wholesale cost), and **active subscriptions right now from `stripe_active_subscriptions`, never the DB** (the DB's subscription statuses lag Stripe, so it over- or under-counts). The prompt picks the source per question rather than sending everything to the DB. Default exclusions: soft-deleted rows, fraudulent users, test/demo accounts. People are named with `cognito_lookup_user`.
  - Answers are confident: a number, a "How we got it" sum and source links, with no hedging or caveats. Database numbers end with "How we found it in the database": how the query was built, plus the exact SQL that was run (no link: the DB is a local copy).
  - Each tool's real confidence (0–1 plus reasons, `app/services/confidence.py`) goes to the logs via `log()`, never into the answer.
  - Every tool takes any period: "today", "last_month", "Q1 2026", "2026", "2026-01-01..2026-03-31" (`app/services/periods.py`). No limit on how far back.
  - `stripe_sales_summary` and `stripe_active_subscriptions` return only counts, totals and dashboard links, never customer data. `stripe_active_subscriptions` counts active + trialing plan subscriptions per account (metered ZIM Business usage billing and past_due kept apart) by product (one Stripe account can serve two apps).
- **One Stripe key per Stripe account.** Each ZIM app is a separate account (not Connect), and a key never works across accounts. Add accounts through `STRIPE_ACCOUNTS` + `STRIPE_API_KEY_<NAME>` in 1Password, never with the `Stripe-Account` header.
- **Logging:** use `log(message, level)` from `app/services/trace_logger.py`, never `print`. It goes to the terminal and the current run's trace file.
- `Workflow.run()` returns `(state, trace)` and writes every step to `tracelogs/<workflow>/workflow<datetime>.md`.
- **LangSmith:** set up only in `app/core/monitoring.py` (the one allowed `os.environ` write) and `Workflow.run()`. Each workflow traces to its own project, `<LANGSMITH_PROJECT>-<workflow>`. Off unless `LANGSMITH_TRACING=true`.

## Conventions

- Every file starts with a one-line `#` comment saying what it is and why it's set up that way.
- Comments use a single `#`.
