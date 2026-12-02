# CLAUDE.md

FastAPI + LangGraph + Claude agent harness: one shared agent loop runs many **workflows**, each picking its own state schema, tools and prompt, triggered over HTTP. Layout follows the fastapi-langgraph-agent-production-ready-template minus its extras (auth, DB, memory, metrics).

**Read `architecture.md` before structural changes, and update it when they happen.**

**`setUpInstruction.md` is the setup guide (install, `.env`, LangSmith, run, troubleshooting). Update it whenever you add a tool, service, API key, setting or command someone needs to set up.**

This folder is a git submodule of `ML-Apprenticship` (`.git` → `../.git/modules/Incident-Trawlers`).

## Commands

uv is the package manager. Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. Run everything from the repo root (imports are absolute: `from app.core.langgraph import Workflow`).

```bash
uv sync
uv run uvicorn app.main:app --reload             # :8000, docs at /docs
curl -X POST localhost:8000/api/v1/workflows/default/runs -H 'Content-Type: application/json' -d '{"input": {"project_dir": "sample_project"}}'
uv run pytest                                    # harness tests, offline: fake Claude, no keys, no network (tests/)
uv run pytest -m live                            # live check against the real API (needs the key; ~2 cents)
cd sample_project && uv run pytest               # test target for the default workflow
docker compose up --build                        # same API in a container, traces in ./tracelogs
```

**`sample_project/calculator.divide` is deliberately broken** (`return a + b`) so the default workflow has something to find. Don't fix it unless asked. Leave `sample_project/agent.py`, `LCAgent.py` and `LGAgent.py` (the original reference agents) as they are.

## Rules

- **New or changed route → update `postman/Incident-Trawlers.postman_collection.json`** so the team's collection stays complete.
- **Routes hold no agent logic.** `app/api/` validates, looks up `WORKFLOWS[name]` and returns `app/schemas/run.py` types.
- **Graph wiring lives only in `app/core/langgraph/`.** `build_agent` creates the model inside the function, so each workflow's Claude only sees its own tools. Don't add a module-level model.
- **Keep `app/core/` thin:** add to it only once two workflows need something.
- **Workflows are config.** `app/workflows/<name>.py` defines `WORKFLOW = Workflow(...)` and must be added to `WORKFLOWS` in `app/workflows/__init__.py`.
- **Every run returns a `RunResult`** (`app/schemas/run.py`; fields and HTTP codes in `architecture.md` § RunResult). Routes call `Workflow.execute()` and report every failure through `RunResult.error`.
- **Cost:** `usage.cost_usd` prices tokens with `app/services/pricing.py`. A new model needs a row there, or it has no cost and can't take a budget. `max_cost_usd` / `timeout_seconds` are opt-in per workflow.
- **Typed input/output is opt-in:** Pydantic `input_schema`/`output_schema` in `app/schemas/<workflow>.py`; `app/workflows/default.py` is the reference. `status` says whether the run finished; the verdict (bug found, user locked out) belongs in `output`.
- **Give every output field a source:** a value some tool result shows, or `None`. Claude fills a required field with a guess (`default` once reported line 8 for a bug on line 11).
- **Harness changes need a test in `tests/`** using the fake Claude in `tests/conftest.py`. Only `tests/test_live.py` (marked `live`, opt-in) calls the real API.
- **State schemas extend `AgentState`** (`app/schemas/graph.py`); extra fields need starting values in `initial_state`. `ToolNode` only writes `messages`, so other fields need a node of their own.
- **Tools:** one `@tool` per file in `app/core/langgraph/tools/`. Catch exceptions and return `"Error: ..."`, never raise.
- **Settings:** `app/core/config.settings`, never `os.environ`. New setting → field on `Settings` + line in `.env.example`.
- **PII tokenising is opt-in:** `Workflow(tokenise_pii=True)` (`app/services/pii_vault.py`). `build_agent` then wraps every tool, so a new tool needs no code: Claude gets tokens (`<EMAIL_1@domain>`, `<NAME_1>`, `<PHONE_1>`, `<ADDRESS_1>`, `<BIRTHDATE_1>`), the tool gets real values, and the trace file, terminal and API answer only hold tokens. Real values go only to the LangSmith parent run. Detection is email/phone regex + the `PII_FIELDS` JSON keys, so a name in free text isn't caught: it's a second layer, and tools still minimise their own output. A tool returning a new kind of personal field → add its key to `PII_FIELDS`.
- **A workflow that gets prod-data tools gets no file or shell tools** (`read_file`, `write_file`, `run_shell`): it reads attacker-influenced text, so a prompt injection must have nothing to call.
- **The API has no login:** Docker publishes it on `127.0.0.1` only.
- **Tests never reach real services or keys.** `tests/conftest.py` blanks every key, turns LangSmith off and blocks the network for every test. A workflow's tests block their own clients in `tests/<workflow>/conftest.py` with `tests.guard.blocked`. Only tests marked `live` or `integration` (opt-in) skip the guard.
- **Logging:** use `log(message, level)` from `app/services/trace_logger.py`, never `print`. It goes to the terminal and the current run's trace file.
- `Workflow.execute()` wraps `run()`, which returns `(state, trace)` and writes every step to `tracelogs/<workflow>/workflow<datetime>.md`.
- **LangSmith:** set up only in `app/core/monitoring.py` (the one allowed `os.environ` write) and `Workflow.run()`. Each workflow traces to its own project, `<LANGSMITH_PROJECT>-<workflow>`. Off unless `LANGSMITH_TRACING=true`, and always off in tests. A LangSmith run's status and `failed:<kind>` tag match its `RunResult`.

## Conventions

- Every file starts with a one-line `#` comment saying what it is and why it's set up that way.
- Comments use a single `#`.
