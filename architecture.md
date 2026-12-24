# Architecture

> **A FastAPI server around one shared agent loop that runs many workflows.** A workflow is just config: which state, which tools, which prompt.

Folder layout follows [fastapi-langgraph-agent-production-ready-template](https://github.com/wassim249/fastapi-langgraph-agent-production-ready-template), without auth, database, memory or metrics.

## To run the app

```shell
uv run uvicorn app.main:app --reload   # settings from .env; docs at localhost:8000/docs
docker compose up --build              # same API in a container, traces in ./tracelogs
./run.sh  /  ./run.sh docker           # the same two, with settings from 1Password (opt-in)
```

Run from the repo root: imports are absolute, and the `default` and `rakesh_doc_intel` prompts use paths relative to it.

## Layout

```
Incident-Trawlers/
  pyproject.toml · uv.lock · .python-version   # uv project, Python version
  .env.example              # every setting; copy to .env (gitignored)
  run.sh                    # opt-in: loads every setting from 1Password (op run) and starts the API / Docker / any command
  .github/workflows/tests.yml   # CI: uv sync + uv run pytest on a fresh checkout, no secrets
  Dockerfile · docker-compose.yml · .dockerignore   # one `api` service; ./tracelogs mounted, ./doc_intel_inbox mounted read-only
  README.md · CLAUDE.md · architecture.md · setUpInstruction.md   # overview, agent rules, this file, setup guide
  postman/                  # shareable request collection for every route
  test.sh · tests/zim/unit/     # uv run pytest: unit tests, one folder per tool (offline, fake Stripe/boto3/Kibana/Mixpanel clients; one file per operation; made-up PII from tests/pii.py). ./test.sh: the same with TEST_PII_* from 1Password
  integration_test.sh · tests/zim/integration/  # ./integration_test.sh: one real-service issue test per tool + 7 cross-tool prod scenarios (read-only); report in tests/output/ (gitignored)
  app/
    main.py                 # FastAPI app: mounts /api/v1 + GET /health, sets up logging + LangSmith
    api/v1/
      api.py                #   joins the routers below
      workflows.py          #   GET  /api/v1/workflows
      runs.py               #   POST /api/v1/workflows/{name}/runs
      zim_incident.py       #   POST /api/v1/workflows/zim_incident/find-user (direct Cognito lookup, no Claude)
    core/
      config.py             #   Settings from env vars or .env (run.sh can fill them from 1Password)
      logging.py            #   terminal logger ("trawlers")
      monitoring.py         #   LangSmith on/off + one project per workflow
      langgraph/            #   the engine, shared by every workflow
        graph.py            #     build_agent(state_schema, tools, model_name, tokenise) + _tokenising tool wrapper + should_continue
        workflow.py         #     Workflow dataclass + run(): system_prompt, opt-in PII tokenising
        tools/              #     one @tool per file: read_file, write_file, run_shell (TOOLS = these three), cognito_lookup_user, cognito_user_counts, stripe_lookup_customer, stripe_sales_summary, stripe_active_subscriptions
          apm_tool/         #       Kibana APM tools: apm_service_health, apm_errors, apm_error_detail, apm_endpoints (client: services/kibana_apm.py)
          db_tool/          #       db_query (any SQL on the local prod-testing copy, read-only role, always rolled back; services/zim_db.py), db_schema_lookup (catalogue: services/zim_db_semantic.py)
          mixpanel_tool/    #       Mixpanel tools: mixpanel_failures_overview, mixpanel_events, mixpanel_event_counts, mixpanel_user_activity (client: services/mixpanel.py); mixpanel_event_lookup, mixpanel_metric (catalogue: services/mixpanel_semantic.py), mixpanel_top_inviters, mixpanel_query (any read report)
    schemas/
      run.py                #   API types: RunRequest, RunResult (+ RunError, Usage), WorkflowInfo
      zim_incident.py       #   API types: FindUserRequest, FindUserResponse
      graph.py              #   state: AgentState (base), ZimState, RAK_doc_intel_state (+ DocumentRecord, DocStatus)
      default.py            #   the default workflow's typed input and output
    services/
      llm.py                #   make_model(tools), with prompt caching
      evaluation.py         # local post-run scores and tool diagnostics for workflow authors
      trace_logger.py       #   TraceLogger + log() (writes tokens only)
      pricing.py            #   $ per million tokens per model, for usage.cost_usd and budgets
      pii_vault.py          #   PiiVault: per-run PII tokens; Claude and logs see tokens, LangSmith and (reveal_pii_in_answer) the API answer see real values
      periods.py            #   any period in words ("Q1 2026", "last_month", "2026-01-01..2026-03-31") -> first and last day
      kibana_apm.py         #   read-only Kibana internal APM client for the apm_* tools: GET allow-list, prod only, masking, links
      mixpanel.py           #   read-only Mixpanel Query API client for the mixpanel_* tools: path allow-list, prod filter, safe properties, budget, links
      confidence.py         #   Confidence: a 0-1 score + reasons the zim_insights tools log (never shown in answers)
      local_config.py       #   data/zim-config.json (local only): ZIM schema rules and app names kept out of the public repo
      zim_db.py             #   local prod-testing Postgres: loopback only, read-only role, always rolled back, blocked secret columns (schema rules from data/zim-config.json, local only), every identifier tokenised (needs a PII vault), user_apps session tables
      zim_db_semantic.py    #   embeddings search over data/zim-db-semantic.json (table meanings + verified metric SQL); no DB calls
      mixpanel_semantic.py  #   embeddings search (all-MiniLM-L6-v2) over data/mixpanel-semantic.json for mixpanel_event_lookup; no Mixpanel calls
    workflows/              #   default.py, zim_incident.py, zim_insights.py + WORKFLOWS registry in __init__.py
      rakesh_doc_intel/     #     a package: workflow.py + its own tools/, sealed off from other workflows
  tests/                    # conftest.py keeps every test off real services and keys; harness tests use a fake Claude; zim/ = ZIM unit + integration tests
  tracelogs/                # gitignored, tracelogs/<workflow>/workflow<datetime>.md, one per run
  sample_project/           # test target + original reference agents
  doc_intel_inbox/          # drop docs here for rakesh_doc_intel (contents gitignored, .gitkeep tracked)
  scripts/                  # refresh_local_db.sh <dump>: reload the local DB copy + build_user_apps.py (Cognito/Stripe -> data/zim-db-*.csv user->app maps)
  data/                     # local-only data (contents gitignored, .gitkeep tracked): mixpanel-semantic.json, zim-db-semantic.json (DB catalogue), zim-db-user-apps.csv, zim-db-stripe-customers.csv
```

## How a request flows

```
POST /api/v1/workflows/{name}/runs  {"prompt": "...", "input": {...}}   (both optional: {} uses the workflow's defaults)
  │
  ▼
api/v1/runs.py ──WORKFLOWS[name] (404 if missing)──▶ workflows/<name>.py
                                                        │ await workflow.execute(input, prompt)  (422 if input doesn't fit)
                                                        │   └─ run(prompt + input as JSON)
                                                        ▼
                                    core/langgraph/workflow.py ──build_agent──▶ graph.py ──make_model──▶ services/llm.py ──▶ Claude
                                                        │
                                                        ▼
              START → call_model ──tool calls?──yes──▶ run_tools ─┐
                          ▲            │ no                       │
                          │            ▼                          │
                          │   respond (only with output_schema)   │
                          │            ▼                          │
                          │           END                         │
                          └───────────────────────────────────────┘
                                                        │ every step ──▶ trace_logger ──▶ tracelogs/ + terminal
                                                        ▼
            RunResult {workflow, run_id, status, output, answer, error, usage, trace_file, langsmith_run_id}
```

- `call_model` sends `state["messages"]` to Claude and appends the reply.
- `should_continue` goes to `run_tools` if the reply has tool calls, otherwise `respond` (typed workflows) or `END`. An answer cut off at `max_tokens` goes straight to `END` (`error.kind: limit`).
- `respond` asks a tool-less Claude for an `output_schema` instance and writes it to `state["output"]`; see below.
- `run_tools` is LangGraph's `ToolNode`: runs the tools, appends the results.
- `recursion_limit` (setting, default 20; a workflow can override it) caps node visits. `max_tool_result_chars` caps what one tool result puts in the context; see "Context" below. `max_cost_usd` caps cost; see "Cost controls" below.
- **Model:** `DEFAULT_MODEL` (default `claude-sonnet-5-5`) unless the workflow sets `model_name`.
- `GET /api/v1/workflows` lists the same `WORKFLOWS` registry.
- **`POST /api/v1/workflows/zim_incident/find-user {"email"}` skips the loop:** it calls `find_users` (from `cognito_lookup_user.py`) directly. It returns 200 `{email, pool, users}`, 404 if not found, 422 for a bad email, or 502 for an AWS error, and writes no trace file. The email goes in the body, so it stays out of URLs and logs.

## Workflows

**Registered in `app/workflows/__init__.py` → `WORKFLOWS`.** Each is a `Workflow(...)`; the shared loop does the rest.

| Workflow           | State                 | Tools                                  | Does                                                                     |
| ------------------ | --------------------- | -------------------------------------- | ------------------------------------------------------------------------ |
| `default`          | `AgentState`          | `read_file`, `write_file`, `run_shell` | Inspects the project, runs the tests, explains failures                  |
| `zim_incident`     | `ZimState`            | `cognito_lookup_user`, `stripe_lookup_customer`, `db_schema_lookup`, `db_query`, `apm_service_health`, `apm_errors`, `apm_error_detail`, `apm_endpoints` (no file or shell tools; Mixpanel tools removed while Mixpanel is switched off) | Login/payment triage ("X can't log in" → verdict + support fix + links), or gathers evidence and summarises an incident |
| `zim_insights`     | `AgentState`          | `cognito_user_counts`, `stripe_active_subscriptions`, `stripe_sales_summary`, `db_schema_lookup`, `db_query`, `cognito_lookup_user` (Mixpanel tools removed while Mixpanel is switched off) | Business numbers for leadership (the prompt gives each tool one purpose: users from Cognito, money and live subscriptions from Stripe, the DB copy only for what only it has): a confident number, how it adds up, sources |
| `rakesh_doc_intel` | `RAK_doc_intel_state` | its own: `list_inbox`, `read_document`, `record_document`, `calculate_sla`, `write_digest` | Walks `doc_intel_inbox/`, triages and handles each file, writes a digest (see below) |

- `Workflow` fields: `name`, `state_schema`, `tools`, `prompt` (default user message), `initial_state`, `model_name` (None = `DEFAULT_MODEL`), `recursion_limit` (None = `RECURSION_LIMIT`), `system_prompt` (None = none).
- **`system_prompt` is sent as a system message on every run, even when the request sends its own `prompt`** (which replaces only the default user message). It's written to the trace file under `## System prompt`. `zim_incident` uses it for its triage guide: a method (identity → Stripe → APM → Mixpanel → UTC timeline → classify; absence isn't proof), playbooks per flow (login, cancel/still charged A–E, payment, eSIM/usage, promo/referral, outage) written as evidence signatures in our tools, and a short answer format (Summary, Facts with links, Next steps, Couldn't check). Every user from `cognito_lookup_user` / `find-user` carries `links.cognito_console`, a link to their page in the AWS console.
- `rakesh_doc_intel`: a `DocumentRecord` holds one file's `path`, `extension`, `size_bytes`, `status`, `content_type`, `summary`, `handler`, `extracted`, `error`. `status` goes `classified → processed` (or `failed`); see "rakesh_doc_intel: a workflow with its own tools" below.
- **`cognito_lookup_user(query, pool="zim")` is read-only** (`ListUsers`, `AdminGetUser`, `AdminListGroupsForUser`). It finds users by email, sub or username in any pool in `COGNITO_POOLS` (name → pool ID; the region comes from the ID), signs in with `AWS_PROFILE`, and isn't in `TOOLS`, so only workflows that pick it can see prod users. `zim_incident` has no `run_shell` or `read_file` for the same reason: it reads attacker-influenced text next to prod credentials.
- **`stripe_lookup_customer(email, account=None, stripe_id=None)` is read-only and minimised.** With no email, `stripe_id` looks the customer up by `cus_` (a user's Stripe id in the DB) or `pi_`/`ch_` (a payment's Stripe id in the DB), and a payment id also returns that payment under `payment` (status, refunded, refunds), so zim_incident can check every affected customer it finds in the database, not only the one who complained; an id that isn't in an account is simply not found there. Each ZIM app is a separate Stripe account (not Connect), and a key only works in its own account. So `STRIPE_ACCOUNTS` maps name → `acct_` ID (like `COGNITO_POOLS`), and each account has its own key, `STRIPE_API_KEY_<NAME>`, read by `settings.stripe_api_key(name)`. `account=None` searches every account, and results are grouped per account. Errors are per account too (not configured, missing permission, revoked key, `resource_missing` = maybe another account), so one bad account doesn't hide the rest. The SDK retries 429s twice. Each key is a restricted key with Read only (Stripe refuses writes), and the code only calls `list`/`search`/`retrieve`. Customers are matched by email ignoring case: `list` is case-sensitive, so `search` is merged in, up to 10 per account. Plan names come from one `products.list(ids=...)`, because Stripe can't expand `data.items.data.price.product` (5 levels; the maximum is 4): customers by email → subscriptions, charges (+ refunds and disputes), invoices. It returns the customer's email, name and phone (the PII vault tokenises them for Claude) but no addresses, cards or `hosted_invoice_url`, and gives every object a `dashboard.stripe.com/<acct_ of its account>/...` link (a login is needed to open it). With no `STRIPE_ACCOUNTS` it returns `Error: Stripe not configured`. Logic is in `find_stripe_evidence`, like Cognito's `find_users`.
- **The `apm_*` tools read Kibana APM, prod only, read-only and masked.** `apm_service_health`, `apm_errors`, `apm_error_detail` and `apm_endpoints` share `app/services/kibana_apm.py`. It sends GETs only to the allow-listed internal APM paths in `PATHS`, with `Authorization: ApiKey` (a key with `feature_apm.read` + read on the apm indices) and always `environment=KIBANA_APM_ENVIRONMENT`. Services are limited to `KIBANA_APM_SERVICES`. `user_sub` must be a UUID and becomes `user.name:"<sub>"`, because zim-api records the Cognito sub as the APM user. Free text is masked (`mask_text`). Error detail returns app stack frames with a few code lines, but never frame vars, headers, bodies or query strings. Every result carries Kibana links with absolute `rangeFrom`/`rangeTo`. The internal API isn't stable across Kibana upgrades: a 400/404 becomes "internal APM API changed", and `apm_error_detail` falls back to the pre-8.9 single-call path.
- **The `mixpanel_*` tools have full read access to Mixpanel, prod events only.** They share `app/services/mixpanel.py`: basic auth with a **Consumer** service account, the EU host (`MIXPANEL_API_HOST`), and every Query API report in `PATHS` (events, segmentation and its sum/average, event properties, funnels, retention, saved Insights reports, stream; all GET). `mixpanel_query` runs any of them; the other tools are ready-made shapes. Periods are any range (`app/services/periods.py`). Projects come from `MIXPANEL_PROJECTS` (name → id, workspace, time zone, environment property). `segmentation` filters out local/dev events through the project's environment property; `events` can't filter, so `mixpanel_events` and `mixpanel_failures_overview` say their counts include every environment (local/dev are under 0.3%). The app identifies users by their zim-api public user id, not the Cognito sub, so `mixpanel_user_activity` finds the user with a segmentation filter on the profile `user["$email"]` (Consumer can't use the Engage profiles API; only ids come back) among users active in the window, and returns that user's events with `SAFE_PROPERTIES` plus their ids and city (tokenised by the PII vault). Promo-code events (`DISCOUNT_PURCHASE_<code>`) show the code. A 5-minute cache and a 55-queries-an-hour budget per project keep it under Mixpanel's 60/hour per project. Links go to Lexicon and the user's profile page. Unit tests: `tests/zim/unit/mixpanel/` + one folder per tool (fake `mixpanel_setup`); integration tests: `tests/zim/integration/mixpanel_*/` (SBB iPhone Apple Pay failures, ZIM 4.3.1 verification failures, failures overview, checkout events, your own timeline).
- **`mixpanel_event_lookup` tells the agent what events mean, without calling Mixpanel.**
  - **Data:** `app/services/mixpanel_semantic.py` loads the local, gitignored `data/mixpanel-semantic.json`. Each event entry has its projects, system, kind, meaning, before/after timing, backend route, properties, caveats and tags; `topics[]` holds flow-level context.
  - **Embedding:** each entry is embedded once with `all-MiniLM-L6-v2` (`sentence-transformers`, dependency group `semantic`, left out of Docker). The model loads lazily, once per process, and vectors are re-embedded only when the file's mtime changes.
  - **Ranking:** an exact event name ranks first, then cosine similarity (cut-off 0.2). The search can be filtered by project and returns the 2 closest topics.
  - **Same name, different meaning:** names reused across projects with different meanings (`Login`, `Purchase Completed`) are separate entries.
  - **Prompt:** the `zim_incident` prompt says to use it at any step before reading or counting events.
  - **Tests:** unit tests in `tests/zim/unit/mixpanel_event_lookup/` (fake encoder); integration tests in `tests/zim/integration/mixpanel_event_lookup/` (local only; real model plus a drift check against live events).
- **`zim_insights` turns leadership questions into numbers with evidence.**
  - **Definitions:** the catalogue's `metrics` say which events in which apps make up each number (`plans_purchased`, `discounts_used`, `invite_signups`, `invites_sent`, `signups`, `b2b_purchases`); `mixpanel_event_lookup` returns the matching metric for a question.
  - **`mixpanel_metric(metric, period)`:** one segmentation count per part (production filter + optional catalogue `where`), per-code promo events summed through `/events` without listing codes, total + "how" sum + a link per part.
  - **`mixpanel_top_inviters(period)`:** `Referral Redeemed` by `shareCode`, then each top code matched to its inviter through `Referral Invite Sent` by `user["$name"]`/`user["$email"]` (segmentation only). Names and emails are tokenised for Claude and real in the answer.
  - **`stripe_sales_summary(period)`:** per Stripe account, new subscriptions, successful payments, takings after refunds and refunds, any period, paged up to 20,000 items, with dashboard links; no customer data. Adds the UK subscriptions the apps never send to Mixpanel.
  - **`cognito_user_counts()`:** signed-up users per app, live: one read-only `DescribeUserPool` per prod pool in `COGNITO_POOLS` (`_dev`/`_old` skipped), Cognito's own user count plus a console link; no user data. The source of truth for "how many users" (the DB misses people who never finished setting up). ZIM Business users are inside ZIM's pool.
  - **`stripe_active_subscriptions(account)`:** subscriptions running right now per Stripe account, live: active plan subscriptions (active + trialing), how many cancel at period end, metered ZIM Business usage billing and past_due apart, counts by product name, a dashboard link; no customer data. The source of truth for "how many active domestic subscriptions" (the DB copy's statuses lag).
  - **Confidence:** each tool scores itself (`app/services/confidence.py`: failed sources, catalogue caveats, partial day, paging cap) and logs it with `log()`, so it's in the terminal, trace file and LangSmith. The prompt keeps it out of the answer, which states the number plainly, adds up the parts and links each source.

## Secrets

**No settings live in git.** The repo is shared with course teammates. `Settings` reads environment variables, then the gitignored `.env`; the app doesn't know or care how they were filled.
- **Default: `.env`**, copied from `.env.example`. Docker reads it through `env_file:`.
- **Opt-in: 1Password.** `run.sh` reads the fields of a 1Password item (field label = env var name) and starts the command under `op run`. Values exist only in that process's environment, and `op run` masks them in output. Which item: `OP_VAULT`/`OP_ITEM`/`OP_TEST_ITEM` (and `OP_ACCOUNT`), team defaults in `.env.example`, overridden by your gitignored `.env`, then by the shell. Nothing is hardcoded in the scripts. Docker gets them through the `environment:` pass-through names, which win over `.env`.
- Nothing shared may need 1Password: `uv run pytest` and the API run on a fresh clone with just a `.env`, and CI checks it on every PR.
- **Both paths are tested:** `tests/test_settings.py` (`.env.example` lists every `Settings` field; a `.env` is read; the environment wins) and `tests/test_run_sh.py` (`run.sh` against a fake `op`: the app gets the same settings as from the equivalent `.env`, prefixes filter, values never printed). Real 1Password isn't in CI (it would need a service-account token); check it by hand by starting the API with `./run.sh`.
- **The API has no login**, so Docker publishes it on `127.0.0.1:8000` only (inside the container uvicorn binds `0.0.0.0` for the port mapping).
- `doc_intel_inbox/` only exists in Docker through the compose mount (the Dockerfile copies only `app` and `sample_project`).

## Why it's split like this

| Folder            | Why                                                             |
| ----------------- | --------------------------------------------------------------- |
| `api/`            | **Routes only.** Check the request, hand off                    |
| `schemas/`        | **Types in one place:** API bodies and graph state              |
| `core/langgraph/` | **Write the loop once.** Keep it to what every workflow shares  |
| `services/`       | **Shared helpers** the engine and tools call (model, tracing, Kibana APM, Mixpanel) |
| `workflows/`      | **New workflow = new config file**, instantly on the API        |
| `tools/`          | **Pick-and-mix.** Claude only sees the tools its workflow chose |

## RunResult, typed input and output

**Every run returns a `RunResult`, succeeded or failed, so callers (Postman, evals, other workflows later) handle every workflow the same way.**

| Field | What it is |
| --- | --- |
| `status` | `succeeded` or `failed`: did the run finish. **Not the verdict**: "no bug found" is a success, and the verdict goes in `output` |
| `output` | The workflow's `output_schema` as JSON; `None` if it has none or the run failed |
| `answer` | Claude's last text, for humans. Kept on failure, so a cut-off run still shows what it found |
| `error` | `{kind, message}` when failed. `model`: Claude API failed. `limit`: recursion limit, `max_tokens` or cost budget. `output`: result didn't fit `output_schema`. `internal`: harness bug |
| `usage` | `steps`, `message_count`, tokens (including `respond`; `input_tokens` counts cached ones too), `cache_read_tokens`, `cache_write_tokens`, `cost_usd`, `tool_errors` (tool results starting `Error:`; not a run failure), `duration_ms` |
| `run_id`, `trace_file`, `langsmith_run_id` | Where to look next |

HTTP: **404** unknown workflow, **422** input that doesn't fit `input_schema` (checked before Claude is called), **200** for every run that started, failed or not.

**Typed workflows** opt in with two Pydantic models; workflows without them work as before (`{"prompt": "..."}`, `output: null`):

```python
WORKFLOW = Workflow(
    name="default", state_schema=AgentState, tools=TOOLS,
    prompt="Inspect the project in the folder given as project_dir and run its test suite...",
    input_schema=DefaultInput,   # body {"input": {...}}; {} = all defaults
    output_schema=SuiteReport,   # RunResult.output
)
```

- **Input** is validated, then appended to the prompt as a fenced JSON block. No `{placeholders}`: JSON keeps lists and dates intact and can't break on braces. `prompt` in the request replaces the instructions; the input is still appended, and the result must still fit `output_schema`, so a custom prompt should ask for the same kind of result.
- **Output** comes from the `respond` node: after the loop, a Claude with no tools reads the conversation and fills `output_schema` (`with_structured_output`). One retry with the validation error; then `status: failed`, `error.kind: output`, `answer` kept. Its reply isn't added to `messages`, so `answer` stays the prose report.
- `GET /api/v1/workflows` publishes each workflow's `input_schema` and `output_schema` as JSON Schema.
- `Workflow.run()` still returns `(state, trace)` for code that wants the raw state; `execute()` wraps it.

## Evaluating a workflow

`app/services/evaluation.py` runs a workflow once and gives a local scoring function access to its
`RunResult`, final graph state and tool evidence. `Workflow.execute_with_state()` shares the validation,
execution and error handling used by `execute()`. Only the latter feeds the HTTP routes. A model, output
or budget failure skips scoring. A failed check fails the evaluation and leaves the original run status alone.

Tool diagnostics count completed tool messages, matching unnamed replies to calls by id. For stored text,
`text_chars` measures the receipt and `stored_chars` measures the original tool text after any tokenisation.
Scorers see the evidence in the conversation, including searches and chunk reads. The full store expires
at the end of execution. See [the examples and scoring contract](tests/evals/README.md).

## Cost controls

**Every run reports what it cost (`usage.cost_usd`); a budget is opt-in.**

```python
WORKFLOW = Workflow(..., max_cost_usd=0.10)   # or MAX_COST_USD in .env for every run
```

- **Cost** = tokens × the model's price in `app/services/pricing.py` (cache reads and writes priced separately). A model missing from that table has `cost_usd: null`, and a budget on it fails the run before Claude is called (`internal`), because it couldn't be checked.
- **Budget:** checked after every graph step, so a run can go over by one step: one Claude call, or two when `respond` retries. Over it → `status: failed`, `error.kind: limit`, the answer so far kept.
- **Prompt caching** (`PROMPT_CACHING`, on by default): each call in the loop caches its prompt, so the next call reads the repeated part at ~5% of the input price (the first write costs 1.25×). On `default` (3 Claude calls) it cut a run from $0.0204 to $0.0182; longer runs save more.

## Context: tool results too big for the context

**One tool result can't fill Claude's context: over `MAX_TOOL_RESULT_CHARS` (default 20,000 characters, about 5,000 tokens) the harness stores it and Claude gets a receipt.** `read_file` on a 50 MB log, `run_shell` output or a long document would otherwise go to Claude whole on every later call, into `respond`'s transcript and into the trace file, and a big enough one fails the run.

```
tool returns 5 MB ──▶ _cap_result hook ──▶ ResultStore (this run only): r1, split into numbered chunks
                            │
                            ▼
Claude sees: "[Result r1 from read_file is too big: 5,212,004 characters, 48,310 lines, 520 chunks.
              Find lines with search_result(...) or read one chunk with read_result(...)]" + first and last lines
                            │
Claude calls search_result("r1", "FATAL") ──▶ matching lines, each with its line and chunk number
Claude calls read_result("r1", chunk=212)  ──▶ that chunk, with line numbers
```

- **Where:** LangGraph's own hook on the tool step (`ToolNode(awrap_tool_call=_cap_result)` in `graph.py`), so every workflow and every tool is covered without code of its own. Workflows don't change.
- **Store:** `app/services/result_store.py`, opened in `Workflow.run()` next to the PII vault and dropped when the run ends. It keeps the text once and each chunk as an offset into it (a 50 MB result costs about 1 MB extra). Chunks split at line breaks; a line longer than a chunk is split too. A chunk with its line numbers is at most half the limit. Splitting runs off the event loop.
- **Tools:** `search_result(result_id, text)` (case-insensitive; match count and the first 20 lines with line and chunk numbers) and `read_result(result_id, chunk)`. `build_agent` adds them to every workflow with a limit. Everything the store hands back (receipt, a chunk, search matches) stays under the limit, so they need no special case.
- **With PII tokenising** the hook runs after `_tokenising`, so the store only holds tokens, and the two tools aren't wrapped: Claude searches with the tokens it sees.
- **Left alone:** results under the limit (byte for byte), `Command` results (e.g. `record_document`), content blocks.
- **Deliberately not built:** model-written summaries (extra calls, can invent), embeddings over chunks, trimming old messages. Many chunks read in one run still add up: the recursion limit and the cost budget are the backstop.
- **Per workflow:** `Workflow(max_tool_result_chars=...)`; `0` turns it off (no store, no extra tools). The trace logs each stored result: size, id, chunks and receipt size.
- Tests: `tests/test_big_results.py` (a planted line far into a large result reaches Claude only through `search_result`; a decoy never reaches Claude, `respond` or the trace).

## State

- A node returns only the fields it changes.
- **No reducer → overwritten** (e.g. `cognito_user`, `inbox_path`). **Reducer → merged** (`messages` via `add_messages`, `kibana_logs`/`errors` via `operator.add`, `documents` via `operator.or_`: one file's record replaces only its own key).
- Extra fields need starting values in the workflow's `initial_state` (also shown in the trace header).
- `ToolNode` only updates `messages`. To fill other fields, add a node after `run_tools`.

## Trace logs and `log()`

**Every run writes `tracelogs/<workflow>/workflow<YYYY-MM-DD_HH-MM-SS>.md`**, one step at a time, so a crashed run still leaves its trace. Two runs in the same second get `_2`, `_3`. The path comes back as `trace_file` in the RunResult, failed runs included.

- File: header (start time, model, initial state, LangSmith project + run id when on), system prompt (if any), prompt, `## Step N: <node>` per node (Claude's text, tool calls, tool results, tokens, any non-`messages` state updates), then `## Result` (answer, status, duration, steps, tokens and cost; error on failure).
- Terminal: a one-line summary per step. `LOG_LEVEL` sets how much.

```python
from app.services.trace_logger import log
log("Found 3 matching users")                  # debug | info | warning | error
```

- Prints `HH:MM:SS LEVEL [workflow] message` to the terminal (`[workflow]` only during a run).
- During a run, also adds it to that run's trace. A `ContextVar` (`current_trace`) keeps concurrent runs in their own files.

## PII tokenisation

**With `Workflow(tokenise_pii=True)`, Claude never sees personal values; LangSmith is the only place that does.** Opt-in (off by default); `zim_incident` turns it on.

- `Workflow.run()` opens a `PiiVault` (ContextVar `current_vault`, in memory, one per run) and tokenises the prompt.
- `build_agent` wraps every tool in `_tokenising`: same name and schema for Claude; it swaps tokens in the args back to real values, runs the real tool in a `@traceable` step `<tool> (real values)`, and returns the output tokenised.
- Detection: email regex (token keeps the domain, e.g. `<EMAIL_1@privaterelay.appleid.com>`), phone regex (leading `+`, 8+ digits), and `PII_FIELDS` JSON keys at any depth. Once a value is known, every copy is replaced, raw, URL-encoded or JSON-escaped. Not tokenised: Cognito subs, Stripe/other ids, names in free text (tools minimise those themselves).
- `trace_logger` tokenises everything it writes (file, `log()`, errors). `RunResult.answer` and `output` hold tokens, unless the workflow sets `reveal_pii_in_answer` (then real values, added after the trace is written).
- The graph runs inside a parent `@traceable` run named `<workflow>` with id `langsmith_run_id`: input = real prompt, output = real answer + token map.

## LangSmith (monitoring)

**Set `LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` (in `.env` or the 1Password item) and every run also goes to LangSmith** (`LANGSMITH_ENDPOINT`, default EU: `eu.api.smith.langchain.com`). Off by default; the local trace files work either way.

- **One project per workflow:** `<LANGSMITH_PROJECT>-<workflow>`, e.g. `incident-trawlers-default`. Each gets its own run list and Monitor charts (latency, tokens, errors).
- Each run is named after its workflow, tagged with it, and carries `workflow`, `model` + `trace_file` as metadata. The LangGraph steps sit under it as `<workflow> graph`.
- **LangSmith agrees with `RunResult`.** LangSmith only marks a run red when Python raises, so `Workflow.run()` marks it itself: a run that failed on `output` or `limit` gets an error, and every run gets a tag: `succeeded`, or `failed` plus `failed:<kind>` (`failed:output`, `failed:limit`, `failed:model`, `failed:internal`). Filter on the tag to list one kind of failure. Its outputs are `answer` and the typed `output`.
- **Same run id everywhere:** `Workflow.run()` makes it, and it shows in the trace file header, the terminal and `RunResult.run_id` / `RunResult.langsmith_run_id`.
- `app/core/monitoring.py` copies the settings into `os.environ` at startup (the SDK only reads env vars); `Workflow.run()` wraps the stream in one `@traceable` run inside `tracing_context(project_name=...)`. Tests turn tracing off in `tests/conftest.py`.

## Adding things

| To add     | Do this                                                                                                    |
| ---------- | ---------------------------------------------------------------------------------------------------------- |
| A tool     | `app/core/langgraph/tools/<name>.py` with `@tool`, export from its `__init__.py`; add to `TOOLS` only if `default` should get it |
| A state    | Class extending `AgentState` in `app/schemas/graph.py`; give extra fields starting values in the workflow's `initial_state` |
| A workflow | `app/workflows/<name>.py` with `WORKFLOW = Workflow(...)`, add to `WORKFLOWS`                              |
| Typed I/O  | Pydantic `input_schema`/`output_schema` in `app/schemas/<name>.py`, set on the `Workflow`                  |
| A route    | Router in `app/api/v1/<name>.py`, include it in `app/api/v1/api.py`; update the Postman collection         |
| A setting  | Field on `Settings` in `app/core/config.py` + line in `.env.example`; note it in `setUpInstruction.md` |

## rakesh_doc_intel: a workflow with its own tools

Each teammate owns a workflow and shares only the harness. `rakesh_doc_intel` is a package (`app/workflows/rakesh_doc_intel/`), not a single file, so its tools live with it instead of in the shared `tools/`. No other workflow can see them, and document reads are confined to `doc_intel_inbox/` (`inbox.py` checks every path).

| Tool              | Does                                                                                           |
| ----------------- | ---------------------------------------------------------------------------------------------- |
| `list_inbox`      | Lists every file in the inbox, skipping dotfiles and `_digest.md`                              |
| `read_document`   | Reads UTF-8 text, DOCX paragraphs and tables, PDFs and images                                              |
| `record_document` | Returns `Command(update=...)` to save a `DocumentRecord` into `documents` (the reducer merges) |
| `calculate_sla`   | Computes NimbusHost monthly uptime and credit using eligible minutes and hosting fees |
| `write_digest`    | Saves a masked digest in `doc_intel_inbox/_digest.md` locally or `doc_intel_inbox/.reports/_digest.md` in Compose                         |

One run: **triage** (read, pick a handler, status `classified`) → **handle** (the handler's fields go into `extracted`, status `processed`) → **intel** (link documents across the inbox) → **digest**. The handlers (`incident`, `invoice`, `log`, `contract`, `unknown`) are listed in `HANDLERS` in `workflow.py`; add a handler there and to `DocHandler` in `app/schemas/graph.py`.

The shared server registers all workflows at startup. A Rakesh request binds only the five tools above and, when result storage is enabled, the core per-request `read_result` and `search_result` helpers. Other workflows cannot be invoked through these tools. The inbox accepts TXT, MD, LOG, CSV, TSV, JSON, JSONL, PDF, DOCX, PNG, JPEG, TIFF and WebP. Listing, reading and recording reject links, hidden paths, the digest and the demo inbox’s root `architecture.md` (shared application documentation). Directory-relative file access requires POSIX (macOS or Linux, including Docker). The inbox and latest report are shared by callers of this workflow. This is application-level isolation within one server process.

Run `uv sync` and `uv run pytest tests/test_rakesh_doc_intel.py tests/test_rakesh_isolation.py` for offline checks. English OCR runs locally via PyMuPDF for images and textless PDF pages with embedded images. Install English Tesseract data (on macOS, `brew install tesseract`) or point `TESSDATA_PREFIX` at the directory containing `eng.traineddata`. Compose includes this data and sets `DOC_INTEL_REPORT_SUBDIR=true` to keep the inbox read-only. Files are limited to 25 MiB, PDFs to 100 pages and individual image files to 20 megapixels. Legacy .doc, embedded Word images and image regions on pages with text are unsupported.

For an optional end-to-end check with a real Claude API key, run `uv run pytest -m live tests/test_rakesh_live.py -s`. This spends API tokens. The test uses a temporary inbox containing a synthetic PDF contract, a DOCX invoice and a text incident. It checks classification, 47 minutes of downtime, a provisional GBP 480 credit, and email masking. The harness checks its USD 0.25 budget (or a lower configured limit) after each model response, so the last response can exceed the limit.

The four known handlers validate processed fields with Pydantic in `schemas.py`. Missing required fields return a correction request. Unknown documents remain unstructured. The NimbusHost calculator uses 10% below 99.9% and 25% below 99.5%, excluding support and taxes. Treat credits as provisional when supporting documents are missing.

The shared PII vault masks detected values in model context, local records and reports. It can miss names and other identifiers in free text. LangSmith tracing can receive original documents and token mappings. Keep tracing off for sensitive data and use synthetic files for tests.

## Not built yet

- Runs block: the request waits until the workflow finishes.
- Still to come: a run timeout, retrying the model call, async runs (start now, fetch the result later), and calling one workflow from another (`workflow.as_tool()`).
- Only `default` declares `input_schema`/`output_schema` so far.
- Nothing fills `ZimState`'s extra fields yet (tool results are only in `messages`). The Kibana APM paths are unverified against ZIM's Kibana version until a key exists.
- Nothing fills `RAK_doc_intel_state`'s `errors` yet.
