# Production image for the Packly API.
#
# Build context: this directory (packly/). .dockerignore is an allowlist, so
# .env files, tests, the local virtualenv and caches never enter the context.
#
# Base images are pinned by tag AND multi-platform index digest, verified from
# the registries on 2026-12-04. Update the tag and the digest together.
#
# Runtime configuration is supplied only as environment variables at run time
# (APP_ENV, DATABASE_URL, REDIS_URL, JWT_SECRET_KEY, OTP_SECRET_KEY,
# FORWARDED_ALLOW_IPS, STORAGE_ROOT, optionally WEB_CONCURRENCY). Nothing
# secret is baked in.
#
# The same image runs the job worker: `python -m packly.worker` (see
# docs/operations/worker.md). Its health check targets port 9101.
#
# Migrations are never run at startup. Run them as an explicit one-off command
# with this image, e.g.:  docker run --rm <env> <image> alembic upgrade head

# ───────────────────────── Builder ─────────────────────────
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 /uv /bin/uv

# Use the image's Python (never download one), precompile bytecode, and copy
# files out of the cache mount instead of hard-linking them.
ENV UV_PYTHON_DOWNLOADS=0 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# 1) Dependencies only (cached layer). --locked fails if uv.lock is stale;
#    --no-dev keeps test and lint tools out of the environment.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project --no-editable

# 2) The project itself, installed non-editable into the environment, so the
#    runtime stage needs only /app/.venv and not this source tree.
COPY pyproject.toml uv.lock README.md .python-version ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# ───────────────────────── Runtime ─────────────────────────
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS runtime

# Unprivileged system account: fixed numeric IDs, no home, no login shell.
# The base image's system pip is not needed at run time (the app runs from
# /app/.venv), so the package installer is removed from the final image.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin app \
    && python -m pip uninstall --yes --no-input pip     && install -d -o 10001 -g 10001 -m 0700 /data/files

ENV PATH="/app/.venv/bin:${PATH}" \
    STORAGE_ROOT=/data/files \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# /data/files is the mount point of the private file-storage volume
# (STORAGE_ROOT). It is owned by the app user so a new named volume mounted
# there inherits that owner; with the read-only root filesystem it is
# writable only when a volume is mounted.
#
# Root-owned and not writable by the app user. No uv, no source tree, no
# tests, no dev dependencies, no .env files.
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations

USER 10001:10001

EXPOSE 8000

# Liveness only (/healthz never touches PostgreSQL or Redis). Readiness
# (/readyz) is for routing traffic, not for restarting the container.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]

# Exec form: uvicorn is PID 1 and receives SIGTERM directly.
# * No --forwarded-allow-ips: uvicorn reads FORWARDED_ALLOW_IPS from the
#   process environment, the same variable the settings validate.
# * No --workers: uvicorn uses WEB_CONCURRENCY, or 1 when unset.
# * --timeout-graceful-shutdown bounds only the wait for in-flight requests
#   after SIGTERM; the lifespan shutdown (closing Redis and the database pool)
#   runs after it and is not bounded by it.
CMD ["uvicorn", "packly.main:app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--lifespan", "on", \
     "--proxy-headers", \
     "--no-server-header", \
     "--no-access-log", \
     "--timeout-graceful-shutdown", "5"]
