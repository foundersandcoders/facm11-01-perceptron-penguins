# Architecture

> **A FastAPI server around one shared agent loop that runs many workflows.** A workflow is just config: which state, which tools, which prompt.

Folder layout follows [fastapi-langgraph-agent-production-ready-template](https://github.com/wassim249/fastapi-langgraph-agent-production-ready-template), without auth, database, memory or metrics.

## To run the app

```shell
uv run uvicorn app.main:app --reload
```

-- reload -> for hot reloading

## Layout

```
Incident-Trawlers/
  pyproject.toml · .python-version · .env.example   # uv project, Python version, settings template
  Dockerfile · docker-compose.yml · .dockerignore   # one `api` service, ./tracelogs mounted
  postman/                  # shareable request collection for every route
  app/
    main.py                 # FastAPI app: mounts /api/v1 + GET /health, sets up logging
    api/v1/
      api.py                #   joins the routers below
      workflows.py          #   GET  /api/v1/workflows
      runs.py               #   POST /api/v1/workflows/{name}/runs
    core/
      config.py             #   Settings from .env
      logging.py            #   terminal logger ("trawlers")
      monitoring.py         #   LangSmith on/off + one project per workflow
      langgraph/            #   the engine, shared by every workflow
        graph.py            #     build_agent(state_schema, tools)
        workflow.py         #     Workflow dataclass + run(): system_prompt, opt-in PII tokenising
        tools/              #     one @tool per file
    schemas/
      run.py                #   API types: RunRequest, RunResult (+ RunError, Usage), WorkflowInfo
      graph.py              #   state: AgentState (base), ZimState, RAK_doc_intel_state
      default.py            #   the default workflow's typed input and output
    services/
      llm.py                #   make_model(tools), with prompt caching
      pii_vault.py          #   PiiVault: personal values <-> tokens for one run
      pricing.py            #   $ per million tokens per model, for usage.cost_usd and budgets
      trace_logger.py       #   TraceLogger + log()
    workflows/              #   one config file per workflow + WORKFLOWS registry
      rakesh_doc_intel/     #     a package: workflow.py + its own tools/, sealed off from other workflows
  tests/                    # harness tests; conftest.py keeps them off real services and keys
  tracelogs/                # gitignored, one Markdown file per run
  tests/                    # harness tests with a fake Claude (uv run pytest)
  sample_project/           # test target + original reference agents
  doc_intel_inbox/          # drop docs here for rakesh_doc_intel (contents gitignored)
```

## How a request flows

```
POST /api/v1/workflows/{name}/runs  {"prompt": "...", "input": {...}}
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
- `recursion_limit` (default 20) caps node visits. `max_cost_usd` and `timeout_seconds` cap cost and time; see "Cost controls" below.
- `system_prompt` (optional) goes in front as a system message on every run, so a custom prompt keeps the workflow's standing rules.
- `GET /api/v1/workflows` lists the same `WORKFLOWS` registry.

## Why it's split like this

| Folder            | Why                                                             |
| ----------------- | --------------------------------------------------------------- |
| `api/`            | **Routes only.** Check the request, hand off                    |
| `schemas/`        | **Types in one place:** API bodies and graph state              |
| `core/langgraph/` | **Write the loop once.** Keep it to what every workflow shares  |
| `services/`       | **Shared helpers** the engine calls (model, tracing)            |
| `workflows/`      | **New workflow = new config file**, instantly on the API        |
| `tools/`          | **Pick-and-mix.** Claude only sees the tools its workflow chose |

## RunResult, typed input and output

**Every run returns a `RunResult`, succeeded or failed, so callers (Postman, evals, other workflows later) handle every workflow the same way.**

| Field | What it is |
| --- | --- |
| `status` | `succeeded` or `failed`: did the run finish. **Not the verdict**: "no bug found" is a success, and the verdict goes in `output` |
| `output` | The workflow's `output_schema` as JSON; `None` if it has none or the run failed |
| `answer` | Claude's last text, for humans. Kept on failure, so a cut-off run still shows what it found |
| `error` | `{kind, message}` when failed. `model`: Claude API failed. `limit`: recursion limit, `max_tokens`, cost budget or time limit. `output`: result didn't fit `output_schema`. `internal`: harness bug |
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

## Cost controls

**Every run reports what it cost (`usage.cost_usd`); a budget and a time limit are opt-in.**

```python
WORKFLOW = Workflow(..., max_cost_usd=0.10, timeout_seconds=120)   # or MAX_COST_USD / RUN_TIMEOUT_SECONDS in .env for every run
```

- **Cost** = tokens × the model's price in `app/services/pricing.py` (cache reads and writes priced separately). A model missing from that table has `cost_usd: null`, and a budget on it fails the run before Claude is called (`internal`), because it couldn't be checked.
- **Budget:** checked after every graph step, so a run can go over by one step: one Claude call, or two when `respond` retries. Over it → `status: failed`, `error.kind: limit`, the answer so far kept.
- **Time limit:** the whole run, tools included. Over it → `error.kind: limit`. A timeout raised by a tool or the API isn't this limit. It stops the run, not a tool call already running: a `run_shell` command finishes in the background, up to its own 30 s cap.
- **Prompt caching** (`PROMPT_CACHING`, on by default): each call in the loop caches its prompt, so the next call reads the repeated part at ~5% of the input price (the first write costs 1.25×). On `default` (3 Claude calls) it cut a run from $0.0204 to $0.0182; longer runs save more.

## State

- A node returns only the fields it changes.
- **No reducer → overwritten** (e.g. `cognito_user`). **Reducer → merged** (`messages` via `add_messages`, `kibana_logs` via `operator.add`).
- `ToolNode` only updates `messages`. To fill other fields, add a node after `run_tools`.

## Trace logs and `log()`

**Every run writes `tracelogs/<workflow>/workflow<YYYY-MM-DD_HH-MM-SS>.md`**, one step at a time, so a crashed run still leaves its trace. The path comes back as `trace_file` in the RunResult, failed runs included.

- File: header (model, start time), prompt, `## Step N` per node (Claude's text, tool calls, tool results, tokens), then `## Result` (status, duration, steps, tokens and cost).
- Terminal: a one-line summary per step. `LOG_LEVEL` sets how much.

```python
from app.services.trace_logger import log
log("Found 3 matching users")                  # debug | info | warning | error
```

- Prints `HH:MM:SS LEVEL [workflow] message` to the terminal.
- During a run, also adds it to that run's trace. A `ContextVar` (`current_trace`) keeps concurrent runs in their own files.

## LangSmith (monitoring)

**Set `LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` in `.env` and every run also goes to LangSmith** (EU: `eu.api.smith.langchain.com`). Off by default; the local trace files work either way.

- **One project per workflow:** `<LANGSMITH_PROJECT>-<workflow>`, e.g. `incident-trawlers-default`. Each gets its own run list and Monitor charts (latency, tokens, errors).
- Each run is named after its workflow, tagged with it, and carries `model` + `trace_file` as metadata. The LangGraph steps sit under it as `<workflow> graph`.
- **LangSmith agrees with `RunResult`.** LangSmith only marks a run red when Python raises, so `Workflow.run()` marks it itself: a run that failed on `output` or `limit` gets an error, and every run gets a tag: `succeeded`, or `failed` plus `failed:<kind>` (`failed:output`, `failed:limit`, `failed:model`, `failed:internal`). Filter on the tag to list one kind of failure. Its outputs are `answer` and the typed `output`.
- **Same run id everywhere:** `Workflow.run()` makes it, and it shows in the trace file header, the terminal and `RunResult.run_id` / `RunResult.langsmith_run_id`.
- `app/core/monitoring.py` copies the settings into `os.environ` at startup (the SDK only reads env vars); `Workflow.run()` wraps the stream in one `@traceable` run inside `tracing_context(project_name=...)`. Tests turn tracing off in `tests/conftest.py`.

## PII tokenising (opt-in)

**`Workflow(tokenise_pii=True)` keeps personal values away from Claude, the trace file, the terminal and the API answer.** Off by default; `app/services/pii_vault.py`.

- Each run gets a `PiiVault` (a `ContextVar`, like `current_trace`), dropped when the run ends.
- The prompt is tokenised before Claude sees it. `build_agent` wraps every tool: tokens in Claude's arguments become real values for the tool, and the tool's result is tokenised on the way back. New tools need no code.
- Found by email/phone regex and the `PII_FIELDS` JSON keys (`email`, `given_name`, `address`, ...; a plain `name` only next to a person key). Free-text names aren't caught, so tools should still minimise their output.
- Tokens look like `<EMAIL_1@example.com>`, `<NAME_1>`, `<PHONE_1>`; the same value always gets the same token in one run.
- The LangSmith parent run is the one place with real values: the real prompt and answer plus the token map, and a `<tool> (real values)` step per call.

## Adding things

| To add     | Do this                                                                          |
| ---------- | -------------------------------------------------------------------------------- |
| A tool     | `app/core/langgraph/tools/<name>.py` with `@tool`, export from its `__init__.py` |
| A state    | Class extending `AgentState` in `app/schemas/graph.py`                           |
| A workflow | `app/workflows/<name>.py` with `WORKFLOW = Workflow(...)`, add to `WORKFLOWS`    |
| Typed I/O  | Pydantic `input_schema`/`output_schema` in `app/schemas/<name>.py`, set on the `Workflow` |
| A route    | Router in `app/api/v1/<name>.py`, include it in `app/api/v1/api.py`              |
| A setting  | Field on `Settings` in `app/core/config.py` + line in `.env.example`             |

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
- Still to come: a run timeout, retrying the model call, async runs (start now, fetch the result later), and calling one workflow from another (`workflow.as_tool()`).
- Only `default` declares `input_schema`/`output_schema` so far.
- `zim_incident` has only `read_file` and `run_shell`, and nothing fills `ZimState`'s extra fields yet.
- `rakesh_doc_intel` can't read binary files (PDF, images) yet; they're recorded as `failed`. Nothing fills `RAK_doc_intel_state`'s `errors` yet.
