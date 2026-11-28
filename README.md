# Incident-Trawlers

_FACM11 Perceptron Penguins, project 1._

A FastAPI + LangGraph agent harness: one shared Claude agent loop that runs many workflows, each triggered over HTTP. See [architecture.md](architecture.md) for how it fits together, or the [interactive diagram on GitDiagram](https://gitdiagram.com/jakezimconnections/incident-trawlers).

## Quick start

Full setup (1Password, keys, LangSmith, troubleshooting): [setUpInstruction.md](setUpInstruction.md).

**Settings come from 1Password, never a `.env` file.** `./run.sh` loads the fields of your 1Password item into the process at launch, so no key is ever written into the project. Use your own item with `OP_VAULT=<vault> OP_ITEM=<item> ./run.sh`.

```bash
brew install uv 1password-cli jq                 # once
uv sync
./run.sh                                         # http://localhost:8000/docs
```

```bash
curl localhost:8000/api/v1/workflows
curl -X POST localhost:8000/api/v1/workflows/default/runs -H 'Content-Type: application/json' -d '{}'
```

Postman collection: `postman/Incident-Trawlers.postman_collection.json`.

## Run with Docker

Docker Desktop open, from this folder:

```bash
./run.sh docker               # builds the image and starts the API on http://localhost:8000/docs (settings from 1Password)
curl localhost:8000/health    # {"status":"ok"}
```

| Do | Command |
|---|---|
| Stop | `Ctrl+C`, or `docker compose down` |
| Rebuild after code changes | `./run.sh docker` |

The API has no login, so it only listens on `127.0.0.1` (this machine). Don't change that.

## Tests

```bash
./test.sh                     # tool unit tests: offline fakes, fake personal data from 1Password
```

## Traces

Each run's trace is written to `tracelogs/<workflow>/` (gitignored). For LangSmith too, add `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` to your 1Password item; each workflow gets its own project.
