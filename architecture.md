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
        workflow.py         #     Workflow dataclass + run()
        tools/              #     one @tool per file (analyze_log, search_log, search_knowledge for logs)
    schemas/
      run.py                #   API types: RunRequest, RunResponse, WorkflowInfo
      graph.py              #   state: AgentState (base), ZimState, RAK_doc_intel_state, TinoLogState
    services/
      llm.py                #   make_model(tools)
      trace_logger.py       #   TraceLogger + log()
      log_analysis.py       #   log parsing, stats and search (plain Python, no LLM)
      knowledge.py          #   keyword retrieval over knowledge/*.md
    workflows/              #   one config file per workflow + WORKFLOWS registry
  tracelogs/                # gitignored, one Markdown file per run
  sample_project/           # test target + original reference agents
  doc_intel_inbox/          # drop docs here for rakesh_doc_intel (contents gitignored)
  logs/                     # log files for tino_log_investigator (contents gitignored)
  knowledge/                # Markdown background notes (YARN, HDFS) for search_knowledge
  tests/                    # pytest for the harness's own tools: uv run pytest tests
```

## How a request flows

```
POST /api/v1/workflows/{name}/runs  {"prompt": "..."}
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
                         RunResponse {workflow, answer, message_count, trace_file}
```

- `call_model` sends `state["messages"]` to Claude and appends the reply.
- `should_continue` goes to `run_tools` if the reply has tool calls, otherwise `END`.
- `run_tools` is LangGraph's `ToolNode`: runs the tools, appends the results.
- `recursion_limit` (default 20) caps node visits.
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

## State

- A node returns only the fields it changes.
- **No reducer → overwritten** (e.g. `cognito_user`). **Reducer → merged** (`messages` via `add_messages`, `kibana_logs` via `operator.add`).
- `ToolNode` only updates `messages`. To fill other fields, add a node after `run_tools`.

## Trace logs and `log()`

**Every run writes `tracelogs/<workflow>/workflow<YYYY-MM-DD_HH-MM-SS>.md`**, one step at a time, so a crashed run still leaves its trace. The path comes back as `trace_file` (also in the 502 error body).

- File: header (model, start time), prompt, `## Step N` per node (Claude's text, tool calls, tool results, tokens), then `## Result` (status, duration, steps, tokens).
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
- Each run is named after its workflow, tagged with it, and carries `model` + `trace_file` as metadata.
- **Same run id everywhere:** `Workflow.run()` makes it, and it shows in the trace file header, the terminal and `RunResponse.langsmith_run_id` (also in the 502 body).
- `app/core/monitoring.py` copies the settings into `os.environ` at startup (the SDK only reads env vars); `Workflow.run()` wraps the stream in `tracing_context(project_name=...)`.

## Log investigator: code measures, Claude explains

`tino_log_investigator` (port of `tzuvela/llm-support-engineering`) keeps the numbers out of the LLM's hands:

- `analyze_log` / `search_log` are plain Python (`services/log_analysis.py`): counts, top WARN/ERROR/FATAL messages and raw lines, each with its line number. Claude cites these instead of inventing them.
- `search_knowledge` returns background notes from `knowledge/`. The prompt says they are context, not evidence about this incident.
- Both log tools only open files inside `LOG_DIR`, so a prompt can't make them read anything else.

## Adding things

| To add     | Do this                                                                          |
| ---------- | -------------------------------------------------------------------------------- |
| A tool     | `app/core/langgraph/tools/<name>.py` with `@tool`, export from its `__init__.py` |
| A state    | Class extending `AgentState` in `app/schemas/graph.py`                           |
| A workflow | `app/workflows/<name>.py` with `WORKFLOW = Workflow(...)`, add to `WORKFLOWS`    |
| A route    | Router in `app/api/v1/<name>.py`, include it in `app/api/v1/api.py`              |
| A setting  | Field on `Settings` in `app/core/config.py` + line in `.env.example`             |

## Not built yet

- Runs block: the request waits until the workflow finishes.
- `zim_incident` has only `read_file` and `run_shell`, and nothing fills `ZimState`'s extra fields yet.
- `rakesh_doc_intel` only suggests a next workflow in its answer; nothing routes files to it yet, binary files (PDF, images) are classified by name only, and nothing fills `RAK_doc_intel_state`'s `documents`/`errors` yet.
- `tino_log_investigator` only parses Hadoop-style lines (`<date> <time> <LEVEL> [<context>] <source>: <message>`), its answer is Markdown rather than validated JSON, nothing fills `TinoLogState`'s `findings` yet, and `search_knowledge` matches words rather than meaning (no embeddings).
