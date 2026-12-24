# Incident-Trawlers

_FACM11 Perceptron Penguins, project 1._

A FastAPI + LangGraph agent harness: one shared Claude agent loop that runs many workflows, each triggered over HTTP. See [architecture.md](architecture.md) for how it fits together, or the [interactive diagram on GitDiagram](https://gitdiagram.com/jakezimconnections/incident-trawlers).

## Quick start

Full setup (keys, LangSmith, ZIM services, troubleshooting): [setUpInstruction.md](setUpInstruction.md).

```bash
brew install uv                                  # once
uv sync
cp .env.example .env                             # then set ANTHROPIC_API_KEY (.env is gitignored)
uv run uvicorn app.main:app --reload             # http://localhost:8000/docs
```

**Optional: 1Password instead of `.env`.** Keep the settings as fields on a 1Password item and start with `./run.sh`, which loads them into the process at launch, so no key sits on disk. See [setUpInstruction.md](setUpInstruction.md) §2.

```bash
curl localhost:8000/api/v1/workflows
curl -X POST localhost:8000/api/v1/workflows/default/runs -H 'Content-Type: application/json' -d '{}'
```

Every run returns the same `RunResult`: `status` (`succeeded`/`failed`), a typed `output` when the workflow declares one, Claude's `answer`, an `error` and `usage`. See [architecture.md](architecture.md#runresult-typed-input-and-output).

Postman collection: `postman/Incident-Trawlers.postman_collection.json`.

## Run with Docker

Docker Desktop open, from this folder:

```bash
docker compose up --build     # builds the image and starts the API on http://localhost:8000/docs (settings from .env)
curl localhost:8000/health    # {"status":"ok"}
```

| Do | Command |
|---|---|
| Stop | `Ctrl+C`, or `docker compose down` |
| Rebuild after code changes | `docker compose up --build` (or `./run.sh docker` with 1Password) |

The API has no login, so it only listens on `127.0.0.1` (this machine). Don't change that.

## Tests

```bash
uv run pytest                 # every offline test: fake Claude and fake services, made-up personal data, no keys
./test.sh                     # the same, with your own TEST_PII_* test data from 1Password (optional)
```

Run `uv run pytest tests/evals -q --eval-report` for [workflow evaluations](tests/evals/README.md)
with a scripted model, synthetic tools for business data and a disposable document inbox.

## Traces

Each run's trace is written to `tracelogs/<workflow>/` (gitignored). For LangSmith too, set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` (or your 1Password item); each workflow gets its own project.
