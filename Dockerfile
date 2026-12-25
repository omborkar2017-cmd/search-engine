# ============================================================
# PRIMARY SETUP: Slim API-only image (Python 3.13 + uv)
# ============================================================
FROM python:3.13-slim AS api

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

# Install uv from the official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 1. Create appuser and /app first (empty folder — instant)
RUN useradd --create-home appuser && mkdir -p /app && chown appuser:appuser /app
WORKDIR /app
USER appuser

# 2. Copy dependency manifests owned by appuser, then install directly as appuser
COPY --chown=appuser:appuser pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 3. Copy application source owned by appuser
COPY --chown=appuser:appuser src/ ./src/

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "api.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]


# ============================================================
# OPTIONAL REFERENCE: Multi-target setup (API + Playwright Crawler)
# To use: uncomment below and switch CMD/targets in docker-compose.yml
# ============================================================
# FROM python:3.13-slim AS base
# ENV PYTHONDONTWRITEBYTECODE=1 \
#     PYTHONUNBUFFERED=1 \
#     UV_LINK_MODE=copy
# COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
# WORKDIR /app
# COPY pyproject.toml uv.lock ./
# RUN uv sync --frozen --no-dev --no-install-project
# COPY src/ ./src/
#
# FROM base AS api
# RUN useradd --create-home appuser && chown -R appuser:appuser /app
# USER appuser
# EXPOSE 8000
# CMD ["uv", "run", "--no-sync", "uvicorn", "api.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
#
# FROM base AS crawler
# # Install Playwright's Chromium binary + OS libraries (~1 GB+)
# RUN uv run --no-sync playwright install --with-deps chromium
# RUN useradd --create-home appuser && chown -R appuser:appuser /app
# USER appuser
# # Override command when running a crawl job, e.g.:
# # docker compose --profile crawler run --rm crawler uv run --no-sync python scripts/run_crawl.py
# CMD ["uv", "run", "--no-sync", "python", "scripts/run_crawl.py"]