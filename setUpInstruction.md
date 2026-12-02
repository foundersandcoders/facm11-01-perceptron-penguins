# Setup

Everything needed to get Incident-Trawlers running, from a fresh machine to a traced run. **Add a section here whenever a new tool, service or key is needed.**

## 1. Install

| Tool           | Why                                                  | Install                                            |
| -------------- | ---------------------------------------------------- | -------------------------------------------------- |
| uv             | Python package manager; installs Python 3.13 for you | `brew install uv`                                  |
| git            | Repo is a submodule of `ML-Apprenticship`            | `git submodule update --init` from the parent repo |
| Docker Desktop | Optional: run the API in a container                 | docker.com/products/docker-desktop                 |
| Postman        | Optional: shared request collection                  | postman.com/downloads                              |

```bash
uv sync                      # creates .venv and installs everything in pyproject.toml
```

## 2. Configure `.env`

```bash
cp .env.example .env
```

| Setting             | Required | Where to get it                           |
| ------------------- | -------- | ----------------------------------------- |
| `ANTHROPIC_API_KEY` | **Yes**  | console.anthropic.com → API Keys          |
| `DEFAULT_MODEL`     | No       | Default `claude-sonnet-5-5`               |
| `RECURSION_LIMIT`   | No       | Default `20` node visits per run          |
| `MAX_COST_USD`      | No       | Budget per run in $; unset = none (a workflow's `max_cost_usd` wins) |
| `RUN_TIMEOUT_SECONDS` | No     | Time limit per run; unset = none (a workflow's `timeout_seconds` wins) |
| `PROMPT_CACHING`    | No       | Default `true`: cheaper multi-step runs   |
| `TRACELOG_DIR`      | No       | Default `tracelogs`                       |
| `LOG_LEVEL`         | No       | `debug` \| `info` \| `warning` \| `error` |
| `LANGSMITH_*`       | No       | See step 3                                |

**Never commit `.env`.** It's gitignored; only `.env.example` is tracked.

## 3. LangSmith (optional: monitoring and debugging)

1. Sign in at https://eu.smith.langchain.com (**EU region**).
2. Settings → API Keys → create a key.
3. In `.env`:
   ```
   LANGSMITH_TRACING=true
   LANGSMITH_API_KEY=lsv2_...
   LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com
   LANGSMITH_PROJECT=incident-trawlers
   ```
4. Restart the server. The terminal says `LangSmith tracing on`.

- **Projects are created automatically**, one per workflow: `incident-trawlers-<workflow>`.
- Find a run by the `langsmith_run_id` in the API response or the trace file header.
- Failed runs show as errors and carry a `failed:<kind>` tag (e.g. `failed:output`); filter the run list by tag to see one kind.

## 4. Run

```bash
uv run uvicorn app.main:app --reload             # http://localhost:8000/docs
```

```bash
curl localhost:8000/health                                   # {"status":"ok"}
curl localhost:8000/api/v1/workflows                         # list workflows
curl -X POST localhost:8000/api/v1/workflows/default/runs \
  -H 'Content-Type: application/json' -d '{}'                # run with its default prompt
```

To survey documents: put files and folders in `doc_intel_inbox/`, then `POST /api/v1/workflows/rakesh_doc_intel/runs` with `{}`. Its contents are gitignored. The run records each document in its state (visible in the trace) and writes `doc_intel_inbox/_digest.md` with findings across documents. It takes a minute or two for a handful of files.

**Check:** a new file appears in `tracelogs/default/`, and (if on) a run in LangSmith project `incident-trawlers-default`.

### Or with Docker

```bash
docker compose up --build                        # same API on http://localhost:8000 (this machine only)
docker compose down
```

- Reads keys from `.env` (must exist, even if values are blank).
- Published on `127.0.0.1` only: the API has no login, so other machines can't reach it.
- Traces are written to `./tracelogs` on your machine via a volume.
- **The agent's `run_shell` / `write_file` run inside the container**, so it can't touch your real files.
- Live code edits: uncomment the `./app` volume and `--reload` command in `docker-compose.yml`.

## 5. Postman

1. Postman → Import → `postman/Incident-Trawlers.postman_collection.json`.
2. Collection variables: `baseUrl` (default `http://localhost:8000`) and `workflow` (default `default`).
3. Run any request. Run requests save `lastTraceFile` and `lastLangsmithRunId` to the collection variables.
4. To read a run's answer formatted, open the response's **Visualize** tab (a collection script renders the Markdown; it loads `marked` from jsDelivr, so it needs internet).

**Share with the team:** commit the JSON file, or in Postman use Share → Via JSON link / a team workspace. Add a request here whenever a route is added.

## 6. Tests

```bash
uv run pytest                                    # harness tests: fake Claude, offline, no keys, no network
uv run pytest -m live                            # one real run of the default workflow (needs ANTHROPIC_API_KEY, ~2 cents)
cd sample_project && uv run pytest               # test target: fails on purpose, calculator.divide is broken
```

## Troubleshooting

| Symptom                            | Fix                                                              |
| ---------------------------------- | ---------------------------------------------------------------- |
| `env file .env not found` (Docker) | `cp .env.example .env`                                           |
| Postman: `ECONNREFUSED`            | Server not running, or `baseUrl` points at the wrong port        |
| `uv: command not found`            | `brew install uv`, then open a new terminal                      |
| `ModuleNotFoundError: app`         | Run from the repo root, not inside `app/`                        |
| `"status": "failed"`, `error.kind` `model`  | `ANTHROPIC_API_KEY` missing or wrong in `.env` (see `error.message`) |
| `"status": "failed"`, `error.kind` `limit`  | `error.message` says which: raise `RECURSION_LIMIT`, the workflow's `max_cost_usd` / `timeout_seconds` (or `MAX_COST_USD` / `RUN_TIMEOUT_SECONDS`), or tighten the prompt |
| `"status": "failed"`, `error.kind` `output` | Claude's answer didn't fit the workflow's `output_schema`; read the trace's `respond` step |
| 422 on a run                       | `input` doesn't match the workflow's `input_schema` (see `GET /api/v1/workflows`) |
| Nothing in LangSmith               | `LANGSMITH_TRACING=true`, key set, EU endpoint, server restarted |
