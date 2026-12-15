# Image for the API: Python 3.13 + uv, deps installed in their own layer so code changes rebuild fast.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /uvx /bin/

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Dependencies first (cached until pyproject.toml / uv.lock change). Dev group kept: workflows run pytest. No semantic group:
# torch is ~1 GB and data/mixpanel-semantic.json is local-only, so mixpanel_event_lookup returns a clear error in Docker.
COPY pyproject.toml uv.lock* .python-version ./
RUN uv sync --no-install-project --no-group semantic

COPY app ./app
COPY sample_project ./sample_project

EXPOSE 8000
# 0.0.0.0 is inside the container only (needed for Docker's port mapping); docker-compose publishes it on 127.0.0.1.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
