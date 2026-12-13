# Architecture

> **A FastAPI server around one shared agent loop that runs many workflows.** A workflow is just config: which state, which tools, which prompt.

Folder layout follows [fastapi-langgraph-agent-production-ready-template](https://github.com/wassim249/fastapi-langgraph-agent-production-ready-template), without auth, database, memory or metrics.

## To run the app

```shell
./run.sh                # settings from 1Password, then uvicorn --reload; docs at localhost:8000/docs
./run.sh docker         # same API in a container, traces in ./tracelogs
```

Run from the repo root: imports are absolute, and the `default` and `rakesh_doc_intel` prompts use paths relative to it.

## Layout

```
Incident-Trawlers/
  pyproject.toml · uv.lock · .python-version   # uv project, Python version
  run.sh                    # loads every setting from 1Password (op run) and starts the API / Docker / any command
  Dockerfile · docker-compose.yml · .dockerignore   # one `api` service; ./tracelogs mounted, ./doc_intel_inbox mounted read-only
  README.md · CLAUDE.md · architecture.md · setUpInstruction.md   # overview, agent rules, this file, setup guide
  postman/                  # shareable request collection for every route
  test.sh · tests/zim/unit/     # ./test.sh: unit tests, one folder per tool (offline, fake Stripe/boto3/Kibana/Mixpanel clients; one file per operation; fake PII from 1Password item Incident-Trawlers-TestData)
  integration_test.sh · tests/zim/integration/  # ./integration_test.sh: one real-service issue test per tool + 7 cross-tool prod scenarios (read-only); report in tests/output/ (gitignored)
  app/
    main.py                 # FastAPI app: mounts /api/v1 + GET /health, sets up logging + LangSmith
    api/v1/
      api.py                #   joins the routers below
      workflows.py          #   GET  /api/v1/workflows
      runs.py               #   POST /api/v1/workflows/{name}/runs
      zim_incident.py       #   POST /api/v1/workflows/zim_incident/find-user (direct Cognito lookup, no Claude)
      tino_logs.py          #   /api/v1/tino: GET ui (the log investigator page), GET config (upload limit), GET/POST logs (list, upload), POST learn-format, POST investigate (report + checks + evidence)
    core/
      config.py             #   Settings from env vars (set by run.sh from 1Password)
      logging.py            #   terminal logger ("trawlers")
      monitoring.py         #   LangSmith on/off + one project per workflow
      langgraph/            #   the engine, shared by every workflow
        graph.py            #     build_agent(state_schema, tools, model_name, tokenise) + _tokenising tool wrapper + should_continue
        workflow.py         #     Workflow dataclass + run(): system_prompt, opt-in PII tokenising
        tools/              #     one @tool per file: read_file, write_file, run_shell (TOOLS = these three), cognito_lookup_user, cognito_user_counts, stripe_lookup_customer, stripe_sales_summary, stripe_active_subscriptions; analyze_log, search_log, search_knowledge (tino_log_investigator); read_log_sample, propose_log_format (tino_log_format)
          apm_tool/         #       Kibana APM tools: apm_service_health, apm_errors, apm_error_detail, apm_endpoints (client: services/kibana_apm.py)
          db_tool/          #       db_query (any SQL on the local prod-testing copy, read-only role, always rolled back; services/zim_db.py), db_schema_lookup (catalogue: services/zim_db_semantic.py)
          mixpanel_tool/    #       Mixpanel tools: mixpanel_failures_overview, mixpanel_events, mixpanel_event_counts, mixpanel_user_activity (client: services/mixpanel.py); mixpanel_event_lookup, mixpanel_metric (catalogue: services/mixpanel_semantic.py), mixpanel_top_inviters, mixpanel_query (any read report)
    schemas/
      run.py                #   API types: RunRequest, RunResponse, WorkflowInfo
      zim_incident.py       #   API types: FindUserRequest, FindUserResponse
      tino_logs.py          #   API types for /tino: TinoConfig, LogInfo, UploadLogRequest, LogFileRequest, InvestigateResponse, LearnFormatResponse
      graph.py              #   state: AgentState (base), ZimState, RAK_doc_intel_state (+ DocumentRecord, DocStatus), TinoLogState
    services/
      llm.py                #   make_model(tools)
      trace_logger.py       #   TraceLogger + log() (writes tokens only)
      pii_vault.py          #   PiiVault: per-run PII tokens; Claude and logs see tokens, LangSmith and (reveal_pii_in_answer) the API answer see real values
      periods.py            #   any period in words ("Q1 2026", "last_month", "2026-01-01..2026-03-31") -> first and last day
      kibana_apm.py         #   read-only Kibana internal APM client for the apm_* tools: GET allow-list, prod only, masking, links
      mixpanel.py           #   read-only Mixpanel Query API client for the mixpanel_* tools: path allow-list, prod filter, safe properties, budget, links
      confidence.py         #   Confidence: a 0-1 score + reasons the zim_insights tools log (never shown in answers)
      local_config.py       #   data/zim-config.json (local only): ZIM schema rules and app names kept out of the public repo
      zim_db.py             #   local prod-testing Postgres: loopback only, read-only role, always rolled back, blocked secret columns (schema rules from data/zim-config.json, local only), every identifier tokenised (needs a PII vault), user_apps session tables
      zim_db_semantic.py    #   embeddings search over data/zim-db-semantic.json (table meanings + verified metric SQL); no DB calls
      log_analysis.py       #   log parsing, stats (evidence ids E1.., S1..) and search for tino_log_investigator (plain Python, no LLM; LOG_DIR only; streams every file)
      log_formats.py        #   log formats as data (regex + strptime format): built-in hadoop + learned ones in log_formats/; verify_format decides, not Claude
      report_checks.py      #   checks a tino_log_investigator report against its run's tool results (sections, real ids, no invented numbers)
      knowledge.py          #   keyword retrieval over knowledge/*.md for search_knowledge
      mixpanel_semantic.py  #   embeddings search (all-MiniLM-L6-v2) over data/mixpanel-semantic.json for mixpanel_event_lookup; no Mixpanel calls
    static/                 #   tino_logs.html: the log investigator page (prototype; plain HTML + JS, no build, every log-derived text escaped)
    workflows/              #   default.py, zim_incident.py, zim_insights.py, tino_log_investigator.py, tino_log_format.py + WORKFLOWS registry in __init__.py
      rakesh_doc_intel/     #     a package: workflow.py + its own tools/, sealed off from other workflows
  tests/                    # conftest.py keeps every test off real services and keys; zim/ = ZIM unit + integration tests
  tracelogs/                # gitignored, tracelogs/<workflow>/workflow<datetime>.md, one per run
  sample_project/           # test target + original reference agents
  doc_intel_inbox/          # drop docs here for rakesh_doc_intel (contents gitignored, .gitkeep tracked)
  scripts/                  # refresh_local_db.sh <dump>: reload the local DB copy + build_user_apps.py (Cognito/Stripe -> data/zim-db-*.csv user->app maps)
  data/                     # local-only data (contents gitignored, .gitkeep tracked): mixpanel-semantic.json, zim-db-semantic.json (DB catalogue), zim-db-user-apps.csv, zim-db-stripe-customers.csv
  logs/                     # log files for tino_log_investigator (contents gitignored, .gitkeep tracked)
  log_formats/              # formats learned by tino_log_format, one JSON file each (created on first save; review them like code)
  evals/                    # runner.py (local table or a LangSmith experiment) + one folder per workflow: cases.json, run_eval.py
    tino_log_investigator/  #   6 synthetic Hadoop logs with a known cause (make_logs.py writes them; 4 dev, 2 held out)
    tino_log_format/        #   5 LogHub samples (3 to learn, 2 with no log level that must escalate) + 2 synthetic logs whose unusual levels start after line 100,000 (make_logs.py)
  knowledge/                # Markdown background notes (YARN, HDFS) for search_knowledge
```

## How a request flows

```
POST /api/v1/workflows/{name}/runs  {"prompt": "..."}   (prompt optional: {} uses the workflow's default)
  │
  ▼
api/v1/runs.py ──WORKFLOWS[name] (404 if missing)──▶ workflows/<name>.py
                                                        │ await workflow.run(prompt)
                                                        ▼
                                    core/langgraph/workflow.py ──build_agent──▶ graph.py ──make_model──▶ services/llm.py ──▶ Claude
                                                        │
                                                        ▼
              START → call_model ──tool calls?──yes──▶ run_tools ─┐
                          ▲            │ no                       │
                          │            ▼                          │
                          │           END                         │
                          └───────────────────────────────────────┘
                                                        │ every step ──▶ trace_logger ──▶ tracelogs/ + terminal
                                                        ▼
       RunResponse {workflow, answer, message_count, trace_file, langsmith_run_id}
       (any error → 502 {error, trace_file, langsmith_run_id})
```

- `call_model` sends `state["messages"]` to Claude and appends the reply.
- `should_continue` goes to `run_tools` if the reply has tool calls, otherwise `END`.
- `run_tools` is LangGraph's `ToolNode`: runs the tools, appends the results.
- `recursion_limit` (setting, default 20; a workflow can override it) caps node visits.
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
| `rakesh_doc_intel` | `RAK_doc_intel_state` | its own: `list_inbox`, `read_document`, `record_document`, `write_digest` | Walks `doc_intel_inbox/`, triages and handles each file, writes a digest (see below) |

- `Workflow` fields: `name`, `state_schema`, `tools`, `prompt` (default user message), `initial_state`, `model_name` (None = `DEFAULT_MODEL`), `recursion_limit` (None = `RECURSION_LIMIT`), `system_prompt` (None = none).
- **`system_prompt` is sent as a system message on every run, even when the request sends its own `prompt`** (which replaces only the default user message). It's written to the trace file under `## System prompt`. `zim_incident` uses it for its triage guide: a method (identity → Stripe → APM → Mixpanel → UTC timeline → classify; absence isn't proof), playbooks per flow (login, cancel/still charged A–E, payment, eSIM/usage, promo/referral, outage) written as evidence signatures in our tools, and a short answer format (Summary, Facts with links, Next steps, Couldn't check). Every user from `cognito_lookup_user` / `find-user` carries `links.cognito_console`, a link to their page in the AWS console.
- `rakesh_doc_intel`: a `DocumentRecord` holds one file's `path`, `extension`, `size_bytes`, `status`, `content_type`, `summary`, `suggested_workflow`, `error`. `status` goes `classified → processed` (or `failed`); see "rakesh_doc_intel: a workflow with its own tools" below.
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

**No settings live in the project.** The repo is shared with course teammates, so `run.sh` reads the fields of a 1Password item (default `Employee/Incident-Trawlers`; field label = env var name) and starts the command under `op run`. Values exist only in that process's environment, and `op run` masks them in output. Teammates who read the code or the repo find only names. `OP_VAULT`/`OP_ITEM` point at another item, e.g. one with test-mode keys. Docker gets the values through `environment:` pass-through names.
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

## State

- A node returns only the fields it changes.
- **No reducer → overwritten** (e.g. `cognito_user`, `inbox_path`). **Reducer → merged** (`messages` via `add_messages`, `kibana_logs`/`errors` via `operator.add`, `documents` via `operator.or_`: one file's record replaces only its own key).
- Extra fields need starting values in the workflow's `initial_state` (also shown in the trace header).
- `ToolNode` only updates `messages`. To fill other fields, add a node after `run_tools`.

## Trace logs and `log()`

**Every run writes `tracelogs/<workflow>/workflow<YYYY-MM-DD_HH-MM-SS>.md`**, one step at a time, so a crashed run still leaves its trace. Two runs in the same second get `_2`, `_3`. The path comes back as `trace_file` (also in the 502 error body).

- File: header (start time, model, initial state, LangSmith project + run id when on), system prompt (if any), prompt, `## Step N: <node>` per node (Claude's text, tool calls, tool results, tokens, any non-`messages` state updates), then `## Result` (answer, status, duration, steps, tokens; error on failure).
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
- `trace_logger` tokenises everything it writes (file, `log()`, errors). `RunResponse.answer` holds tokens.
- The graph runs inside a parent `@traceable` run named `<workflow>` with id `langsmith_run_id`: input = real prompt, output = real answer + token map.

## LangSmith (monitoring)

**Set `LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` in the 1Password item and every run also goes to LangSmith** (`LANGSMITH_ENDPOINT`, default EU: `eu.api.smith.langchain.com`). Off by default; the local trace files work either way.

- **One project per workflow:** `<LANGSMITH_PROJECT>-<workflow>`, e.g. `incident-trawlers-default`. Each gets its own run list and Monitor charts (latency, tokens, errors).
- Each run is named after its workflow, tagged with it, and carries `workflow`, `model` + `trace_file` as metadata.
- **Same run id everywhere:** `Workflow.run()` makes one every run. With LangSmith on it shows in the trace file header, the terminal and `RunResponse.langsmith_run_id` (also in the 502 body); with it off those are left out / `None`.
- `app/core/monitoring.py` copies the settings into `os.environ` at startup (the SDK only reads env vars); `Workflow.run()` wraps the stream in `tracing_context(project_name=...)`.

## Log investigator: code measures, Claude explains

`tino_log_investigator` (port of `tzuvela/llm-support-engineering`) keeps the numbers out of the LLM's hands:

- `analyze_log` / `search_log` are plain Python (`services/log_analysis.py`): counts, top WARN/ERROR/FATAL messages and raw lines, each with its line number. Claude cites these instead of inventing them.
- `search_knowledge` returns background notes from `knowledge/`. The prompt says they are context, not evidence about this incident.
- Both log tools only open files inside `LOG_DIR`, so a prompt can't make them read anything else.
- **Evidence ids:** `analyze_log` labels each top message `E1`, `E2`… and each top source `S1`, `S2`…; the prompt asks Claude to cite them.
- **Report checks** (`services/report_checks.py`): all five sections present, every cited id came from a tool, and every number ≥ 10 in the answer appears in a tool result. They run in the eval, not in the loop yet: a `verify` node after `call_model` would need a change to the shared graph (a team decision).

## Log formats: Claude proposes, Python verifies

`tino_log_format` teaches the log tools a new format without running anything Claude writes. A format is data: a regex with named groups (`timestamp`, `level`, `message`; optional `source`, `context`), a `strptime` timestamp format, and optionally `levels`, the log's own level names mapped to the standard ones (`{"FAILURE": "ERROR", "FINE": "DEBUG"}`).

1. `read_log_sample` shows Claude the first lines (`mode="start"`) and a sample of the whole file (`mode="varied"`: one example of every value in each column with few values, fewest-valued columns and rarest values first), because unusual levels and errors often first appear thousands of lines in.
2. `propose_log_format` checks the proposal against **every line of the file** in plain Python (`verify_format`): it must compile, have the right groups, match ≥ 90% of lines, every level must be a real level (aliases like `notice`, `warning`, Android's `D`/`E`, or the format's own mapping), timestamps must parse and mostly go forward. On top of that:
   - **No dropped errors:** a line that didn't match but starts with a valid timestamp is a record, not a stack trace line; if any such line reads like an error (ERROR, FATAL, SEVERE, FAIL…), the format is refused with its line number. A pattern like `(?P<level>INFO|WARN)` would otherwise pass on 91% of Zookeeper's lines and silently skip its ERROR lines (the first is at line 506).
   - **Mappings are checked:** they map only to TRACE…FATAL, never re-map a known level, never put an error-sounding name below WARN, name only levels the file uses, and the level column must contain at least one standard level, so a mapping can't turn a process name or a flag into a level (OpenSSH, HPC still escalate).
   - The report gives each raw level's count and first line, so a level first seen at line 100,050 is named with its line.
3. Rejected: Claude gets the problems and examples of lines that didn't match. The tool counts earlier attempts from the run's state (`InjectedState`) and refuses after 3, so Python, not the prompt, decides when to stop.
4. Passed: saved to `LOG_FORMATS_DIR/<name>.json`. `analyze_log` then picks the format matching most of a file's first 50 lines (at least half); with none, it says to run `tino_log_format`.

## Log investigator page (prototype)

`GET /api/v1/tino/ui` serves `app/static/tino_logs.html`: pick or upload a log, learn its format if it's unknown, investigate it, and see the report next to what `report_checks` found and the evidence table. Its routes are in their own router (`app/api/v1/tino_logs.py`), like `zim_incident`'s find-user, so the shared run response is unchanged.

- **Uploads** arrive as JSON text (the page reads the file in the browser, so no multipart dependency) and `save_log` writes them only directly into `LOG_DIR`: safe names only, no archives (`.tar`/`.gz`/`.zip` are named as such: extract the log first), a few stray NUL bytes removed (a write cut off by a crash; more than 1% is refused as binary), at most `MAX_UPLOAD_MB` (default 50; the page reads it from `GET /tino/config`), never overwriting.
- **Big logs stream:** every read goes line by line (`iter_lines`), so memory doesn't grow with file size. `build_evidence` is one pass that keeps counters and the first line of each WARN/ERROR/FATAL message, detection reads only the first lines, `verify_format` takes any iterable, and `search_log` keeps only the first matches it returns plus a count. On a 50 MB Hadoop log: evidence about 2 s and 5 MB peak (was 246 MB), listing 0.04 s, search 0.1 s. `/investigate` shows the run's own `analyze_log` result instead of parsing the file again (it parses only if Claude never called it). Memory grows with the number of distinct WARN/ERROR/FATAL messages, so a log where every error line is unique is the costly case.
- **Line endings:** uploads are written byte for byte (`newline=""`; Windows' default turned `\r\n` into `\r\r\n`), and every read splits on `\n` only, so line numbers match an editor's.
- **Encoding:** the page decodes by byte-order mark, so a UTF-16 log (Notepad's "Unicode") uploads as text; everything else is read as UTF-8.
- **Rendering:** reports quote log lines, which anyone could have written, so the page escapes everything before a small Markdown pass, and tables use `textContent`. No external scripts.
- **Runs block** (about 20-30 s); the page shows a timer. Like the rest of the API there is no login: localhost only.

## Evals

`uv run --no-group semantic python -m evals.<workflow>.run_eval [--split dev|holdout|all] [--repetitions N] [--langsmith]`. Each case runs the real workflow (traces as usual) and is scored by plain-Python evaluators with the LangSmith signature `(outputs, reference_outputs)`, so the same functions score the local table and a LangSmith experiment (`--langsmith` creates the dataset on first use).

| Eval | Cases | Evaluators |
| ---- | ----- | ---------- |
| `tino_log_investigator` | 6 synthetic logs (`cluster_NN.log`, names hide the cause): RM unreachable, disk full, JVM pause, healthy; held out: NameNode safe mode, expired Kerberos ticket | `correct_cause` (an expected keyword under Possible root causes; "No incident found" for the healthy log), `report_checks` |
| `tino_log_format` | Zookeeper (first ERROR at line 506), HDFS, Apache (learn); OpenSSH, HPC (no level: must escalate); synthetic `late_errors.log` (ERROR, CRITICAL only after line 100,000) and `custom_levels.log` (CONFIG, FINE, and a late FAILURE that needs a mapping) | `correct_outcome`, `parses_file` (re-verifies the saved format independently), `finds_every_level` (late levels counted, mappings sensible) |

The held-out cases were written before either workflow was run on them; change the workflow against `dev` only, then check `holdout` once.

## Adding things

| To add     | Do this                                                                                                    |
| ---------- | ---------------------------------------------------------------------------------------------------------- |
| A tool     | `app/core/langgraph/tools/<name>.py` with `@tool`, export from its `__init__.py`; add to `TOOLS` only if `default` should get it |
| A state    | Class extending `AgentState` in `app/schemas/graph.py`; give extra fields starting values in the workflow's `initial_state` |
| A workflow | `app/workflows/<name>.py` with `WORKFLOW = Workflow(...)`, add to `WORKFLOWS`                              |
| A route    | Router in `app/api/v1/<name>.py`, include it in `app/api/v1/api.py`; update the Postman collection         |
| A setting  | Field on `Settings` in `app/core/config.py` + field on the 1Password item; note it in `setUpInstruction.md` |

## rakesh_doc_intel: a workflow with its own tools

Each teammate owns a workflow and shares only the harness. `rakesh_doc_intel` is a package (`app/workflows/rakesh_doc_intel/`), not a single file, so its tools live with it instead of in the shared `tools/`. No other workflow can see them, and they can't see anything outside `doc_intel_inbox/` (`inbox.py` checks every path).

| Tool              | Does                                                                                           |
| ----------------- | ---------------------------------------------------------------------------------------------- |
| `list_inbox`      | Lists every file in the inbox, skipping dotfiles and `_digest.md`                              |
| `read_document`   | Reads one text file; binary files return `Error:`                                              |
| `record_document` | Returns `Command(update=...)` to save a `DocumentRecord` into `documents` (the reducer merges) |
| `write_digest`    | Writes `doc_intel_inbox/_digest.md`, the only file the workflow writes                         |

One run: **triage** (read, pick a handler, status `classified`) → **handle** (the handler's fields go into `extracted`, status `processed`) → **intel** (link documents across the inbox) → **digest**. The handlers (`incident`, `invoice`, `log`, `contract`, `unknown`) are listed in `HANDLERS` in `workflow.py`; add a handler there and to `DocHandler` in `app/schemas/graph.py`.

## Not built yet

- Runs block: the request waits until the workflow finishes.
- Nothing fills `ZimState`'s extra fields yet (tool results are only in `messages`). The Kibana APM paths are unverified against ZIM's Kibana version until a key exists.
- `rakesh_doc_intel` can't read binary files (PDF, images) yet; they're recorded as `failed`. Nothing fills `RAK_doc_intel_state`'s `errors` yet.
- `tino_log_investigator` reads Hadoop-style lines and any format `tino_log_format` has learned (only formats with a log level), its report checks run in the eval rather than in the loop, its answer is Markdown rather than validated JSON, nothing fills `TinoLogState`'s `findings` yet, and `search_knowledge` matches words rather than meaning (no embeddings).
