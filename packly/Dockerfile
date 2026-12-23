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

# ───────────────────────── Backup (Phase 7.1C-2) ─────────────────────────
# `docker build --target backup`: the backup, restore and verification CLIs
# (python -m packly.cli.backup | restore | verify_restore) with pg_dump,
# pg_restore and psql 16 and restic. These stages come BEFORE `runtime`, so
# a plain `docker build .` still produces the API image, unchanged.
#
# restic: v0.20.0 built from its verified module source (Phase 7.1D-1),
# like the official release (tags selfupdate,disable_grpc_modules, CGO off,
# -ldflags "-s -w") but with Go 1.27.5 and the fixed modules pinned in
# build/restic/go.mod and go.sum (golang.org/x/net, github.com/pkg/sftp).
# The official 0.20.0 binary was built with Go 1.27.4 and x/net 0.62.0
# (GO-2026-7051 and others). The source archive must match its pinned hash
# (checked here and against sum.golang.org); every dependency hash is pinned
# by go.sum. Return to the official binary once a release ships these fixes.
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS restic-build
ARG RESTIC_VERSION=0.20.0
ARG RESTIC_SOURCE_SUM=h1:/we4oKsRB6mK5+0dfyjTFEWIYBIXvV1bvuR4dVPXN5w=
ENV GOTOOLCHAIN=local \
    GOFLAGS=-mod=readonly \
    GOPROXY=https://proxy.golang.org \
    GOSUMDB=sum.golang.org \
    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH=amd64
COPY build/restic/go.mod build/restic/go.sum /overlay/
RUN go mod download -json "github.com/restic/restic@v${RESTIC_VERSION}" > /tmp/restic.json \
    && grep -q "\"Sum\": \"${RESTIC_SOURCE_SUM}\"" /tmp/restic.json \
    && cp -r "$(go env GOMODCACHE)/github.com/restic/restic@v${RESTIC_VERSION}" /src \
    && chmod -R u+w /src \
    && cp /overlay/go.mod /overlay/go.sum /src/ \
    && cd /src \
    && go mod download \
    && go mod verify \
    && go build -tags selfupdate,disable_grpc_modules -ldflags="-s -w" -o /restic ./cmd/restic \
    && /restic version | grep -q "^restic ${RESTIC_VERSION} compiled with go1.27.5 " \
    && go version -m /restic | grep -q 'golang.org/x/net[[:space:]]*v0.64.0'

# The PostgreSQL apt repository's signing key, accepted only with this exact
# fingerprint (the key published at https://www.postgresql.org/download/linux/debian/).
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS pgdg-key
ARG PGDG_KEY_FINGERPRINT=B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8
ADD https://www.postgresql.org/media/keys/ACCC4CF8.asc /tmp/pgdg.asc
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && gpg --batch --show-keys --with-colons /tmp/pgdg.asc \
       | awk -F: '$1 == "fpr" {print $10}' > /tmp/fingerprints \
    && grep -qx "$PGDG_KEY_FINGERPRINT" /tmp/fingerprints \
    && gpg --batch --dearmor --output /pgdg.gpg /tmp/pgdg.asc

FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS backup
# The client major version must equal the server's (PostgreSQL 16, FD-C1).
# PGDG keeps only the newest 16.x, so the major version is pinned here and
# the exact build is recorded by the image digest.
COPY --from=pgdg-key /pgdg.gpg /usr/share/keyrings/pgdg.gpg
RUN echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/* \
    && pg_dump --version | grep -q " 16\." \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin app \
    && python -m pip uninstall --yes --no-input pip
COPY --from=restic-build /restic /usr/local/bin/restic
# Tools the backup never runs, with High or Critical findings that Debian 13
# has no fix for (see `runtime` below). perl came with the /usr/bin client
# wrappers of postgresql-client-common; PATH uses the real programs.
# Of openssl only the program goes: its package owns /usr/lib/ssl, the links
# to the trusted certificates.
RUN dpkg --purge --force-depends --force-remove-essential --force-remove-protected \
       util-linux mount bsdutils login liblastlog2-2 libmount1 libsmartcols1 \
       libblkid1 libsqlite3-0 ncurses-bin postgresql-client-common \
       perl perl-modules-5.40 libperl5.40 \
    && dpkg --purge --force-depends --force-remove-essential --force-remove-protected perl-base \
    && rm /usr/bin/openssl \
    && for tool in perl mount nsenter infocmp openssl; do ! command -v "$tool" || exit 1; done \
    && /usr/lib/postgresql/16/bin/pg_dump --version \
    && /usr/lib/postgresql/16/bin/pg_restore --version \
    && /usr/lib/postgresql/16/bin/psql --version
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH="/usr/lib/postgresql/16/bin:/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
# Mount the file volume READ-ONLY at STORAGE_ROOT; the staging directory
# (--work-dir) is the only writable path. No secret is baked in: the database
# password and restic's credentials come from the environment at run time.
USER 10001:10001
ENTRYPOINT ["python", "-m"]
CMD ["packly.cli.backup", "--help"]

# ───────────────────────── Runtime ─────────────────────────
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS runtime

# Unprivileged system account: fixed numeric IDs, no home, no login shell.
# The base image's system pip is not needed at run time (the app runs from
# /app/.venv), so the package installer is removed from the final image.
# Debian security updates published after the pinned base digest (Phase
# 7.1D-1: the image scan found High findings already fixed in trixie, such
# as libc6, OpenSSL and passwd). The base stays digest-pinned; this layer
# only moves installed packages to their current trixie security versions.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin app \
    && python -m pip uninstall --yes --no-input pip \
    && install -d -o 10001 -g 10001 -m 0700 /data/files

# Base-system tools the API and the worker never run. They carry High or
# Critical findings that Debian 13 has no fixed version for, so `apt-get
# upgrade` cannot help (security/image-triage.toml). perl-base goes last:
# other packages' removal scripts use it. The image is final: nothing is
# installed after this step. A tool that comes back fails the build. Of
# openssl only the program goes: its package owns /usr/lib/ssl, the links to
# the trusted certificates.
RUN dpkg --purge --force-depends --force-remove-essential --force-remove-protected \
       util-linux mount bsdutils login liblastlog2-2 libmount1 libsmartcols1 \
       libblkid1 libsqlite3-0 ncurses-bin \
    && dpkg --purge --force-depends --force-remove-essential --force-remove-protected perl-base \
    && rm /usr/bin/openssl \
    && for tool in perl mount nsenter infocmp openssl; do ! command -v "$tool" || exit 1; done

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
