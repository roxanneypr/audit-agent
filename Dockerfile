# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies first for better layer caching
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY README.md ./
COPY src ./src
COPY knowledge_base ./knowledge_base
COPY scripts ./scripts
RUN uv sync --frozen --no-dev

RUN useradd --create-home app && chown -R app /app
USER app

# Build the vector index at image build time. Runs as `app` so the downloaded local
# embedding model lands in that user's cache and is reused at runtime.
RUN python scripts/ingest_kb.py

EXPOSE 8000
CMD ["uvicorn", "audit_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
