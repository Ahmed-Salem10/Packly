# Packly

Packly is a B2B packaging platform in development. Its domain connects buyer
organizations with packaging factories: users belong to organizations
(`buyer`, `factory` or platform `staff`), and platform staff maintain a
catalog of factories and their production capabilities (product types,
materials, printing).

**Status: pre-production. Not production-ready, nothing deployed.** Phases 1
(email OTP), 2 (accounts, organizations, members, invitations, staff,
hardening), 3 (platform runtime: jobs, email, notifications, files) and 4
(factory self-service: profile, capabilities, gallery, controlled vocabulary,
malware-scanned uploads and the verification workflow) are merged into
`main` (Phase 3 through PR #15, merge commit `d49637a`; Phase 4 through PR
#16, merge commit `67f2278`). Phase 5 (RFQs, quotations, award and orders)
is merged through PR #18 (merge commit `99224c0`), Phase 6A (deterministic
factory suggestions) through PR #20, and the self-hosted production files
(`deploy/selfhosted/`) through PR #34. Release stays blocked on the
conditions P1–P8 of `docs/phase-4/phase-4-threat-model.md`, which include
the Step 4.B scanner benchmark (not run: it needs a staging host). Progress
and decisions are tracked in [`PROGRESS.md`](PROGRESS.md).

## Repository layout

```
.github/workflows/         CI (lint, types, migrations, tests, browsers, image scan), dependency audit
packly/                    Backend service (Python package, migrations, tests, Docker)
frontend/                  React application, its browser tests and the web image (Caddy)
deploy/                    Production Compose files, Caddy, ClamAV, self-hosted datastores and host jobs
security/                  Reviewed vulnerability exceptions and image findings
docs/                      Designs, decisions and operations runbooks
PROGRESS.md                Phase status, verification evidence, decisions, limitations
```

Backend details: [`packly/README.md`](packly/README.md). Frontend:
[`frontend/README.md`](frontend/README.md).

## Architecture

A **modular monolith**: one FastAPI application, one PostgreSQL database, one
Redis. Code is split into feature modules with their own models, schemas,
repositories, services and routers, on top of shared core infrastructure:

- `packly.modules.identity`: email OTP sign-in, registration, JWT access
  tokens, rotating refresh tokens (sessions), organizations and memberships.
- `packly.modules.catalog`: staff-only administration of factories and their
  capabilities.
- `packly.core`: configuration, database and Redis clients, rate limiting,
  security helpers, errors, request IDs and logging, idempotency, pagination,
  application lifespan, and the `/healthz` and `/readyz` endpoints.

## Technology stack

| Area | Used |
|---|---|
| Language / packaging | Python 3.13, [uv](https://docs.astral.sh/uv/) (locked with `uv.lock`) |
| Web | FastAPI, uvicorn |
| Database | PostgreSQL 16 with the `pgvector` extension, SQLAlchemy 2 (async) with asyncpg, Alembic |
| Cache / state | Redis 7 (OTP codes and attempt counters, rate-limit counters) |
| Email | Resend HTTPS API via httpx (production); console logger in development and test |
| Auth | PyJWT (HS256 access tokens), hashed refresh tokens stored as sessions |
| Configuration | pydantic-settings |
| Rate limiting | slowapi (limits, Redis storage) |
| Logging | structlog (JSON) |
| Quality | Ruff, Mypy, pytest |
| Containers | Docker, Docker Compose (local development and test services only) |

## Local development

Prerequisites: Docker with Docker Compose, and uv. The commands are written
for **Windows PowerShell** and run from `packly/` (after `cd packly`).

### 1. Configure the environment

```powershell
cd packly
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # never overwrites an existing .env
```

If you already have a `.env`, keep it and add only the variables it is
missing. Fill in `.env` (it is gitignored; never commit it):

- `APP_ENV=development` (required; `IS_PRODUCTION` is no longer accepted).
  An `.env` created before this variable existed must have it added.
- `POSTGRES_PASSWORD`: a generated, URL-safe value. Every Compose command
  needs it, including `--profile test`, and fails without it. PostgreSQL uses
  it only when the `pgdata` volume is first initialized: with an existing
  volume it must remain the password that volume was created with.
- `DATABASE_URL`: `postgresql+asyncpg://app:<POSTGRES_PASSWORD>@localhost:5433/packly`
  with the same password (used when running on the host).
- `REDIS_URL=redis://localhost:6379/0`
- `JWT_SECRET_KEY` and `OTP_SECRET_KEY`: two different generated values, e.g.
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

Host and Compose read this file differently:

- **On the host** (`uv run uvicorn`, `uv run alembic`), settings come
  from the shell environment first, then from `.env`. A valid `APP_ENV` must
  be in one of them, and `DATABASE_URL` / `REDIS_URL` point at
  `localhost:5433` / `localhost:6379`.
- **The Compose `backend` container** loads `.env` but overrides `APP_ENV`
  (always `development`), `DATABASE_URL` (service `postgres`, password from
  `POSTGRES_PASSWORD`) and `REDIS_URL` (service `redis`).

### 2. Start and stop the development stack

```powershell
docker compose up -d                              # PostgreSQL (127.0.0.1:5433) and Redis (127.0.0.1:6379)
docker compose --profile app up -d --build        # also the API in a container (127.0.0.1:8000)
docker compose --profile app down                 # stop; data stays in the named volumes
```

`docker compose down -v` deletes the development data volumes: avoid it unless
that is intended. Development ports are bound to `127.0.0.1` only.

To run the API on the host instead of in a container (with PostgreSQL and
Redis already up, and port 8000 free):

```powershell
uv sync
uv run uvicorn packly.main:app --reload
```

Check it: `GET http://127.0.0.1:8000/healthz` (process alive) and
`GET http://127.0.0.1:8000/readyz` (PostgreSQL and Redis reachable).

### 3. Apply migrations (development database)

Migrations never run automatically at startup. Apply them explicitly:

```powershell
uv run alembic upgrade head                                          # from the host
docker compose --profile app run --rm backend alembic upgrade head   # or inside the backend container
```

**From the host, check the target first.** Alembic uses `DATABASE_URL` from
the process environment if it is set there, and only otherwise the value in
`.env`. No guard protects this command: a `DATABASE_URL` set in the process
environment (for example a test or production URL) is migrated as-is.
Before running it, check whether it is set, without printing the value:

```powershell
if (Test-Path Env:DATABASE_URL) { 'DATABASE_URL is set' } else { 'DATABASE_URL is not set' }
```

If it is set, confirm that it targets the intended development database. If it
does not, remove the override from the current PowerShell session:

```powershell
Remove-Item Env:DATABASE_URL
```

This affects the current session only and is not a guard. A `DATABASE_URL`
stored as a persistent user or system environment variable is set again in
every new session, so run the check in each session before migrating.

The container command always targets the development database: Compose builds
the backend's `DATABASE_URL` from the `postgres` service name.

### 4. Update an existing working copy

After pull requests are merged into `main` on GitHub (PowerShell, anywhere
inside the working copy):

```powershell
Set-Location (git rev-parse --show-toplevel)   # the repository root
git status --short                             # must print nothing: commit your work on a branch first
git fetch --prune origin
git switch main
git pull --ff-only origin main                 # stops instead of merging if main has local commits

cd packly
uv sync --locked                               # exactly uv.lock
docker compose up -d
uv run alembic upgrade head                    # check DATABASE_URL first, see step 3
cd ..\frontend
npm ci                                         # exactly package-lock.json
```

`.env` and `.env.test` are gitignored, so none of this touches them. Compare
them with `.env.example` and `.env.test.example` when a setting is reported
as missing. Start new work with `git switch -c <branch>` from `main`.

Shell scripts always have LF line endings (`.gitattributes`). A working copy
older than that file keeps the old endings until the scripts are written
again. Do this once, because Linux containers cannot run the old ones:

```powershell
git ls-files '*.sh' | ForEach-Object { Remove-Item $_ }   # run at the repository root
git checkout -- '*.sh'
```

### 5. Build and check a release

Everything a release needs is in the repository: pinned base images, `uv.lock`,
`package-lock.json`, and the Go module files for Caddy and restic. The CI job
"Release dry run" builds and scans all six images for every pull request. To
do the same locally, in Git Bash at the repository root, see
[`docs/operations/release-artifacts.md`](docs/operations/release-artifacts.md).
Deploying is described in
[`docs/operations/production-selfhosted.md`](docs/operations/production-selfhosted.md);
the static page for factories, before the application opens, in
[`docs/operations/landing-page.md`](docs/operations/landing-page.md).

## Tests

Tests run only against dedicated, disposable test services, never against
the development database. A mandatory safety guard (`tests/__init__.py`)
stops the run before anything is imported unless `TEST_DATABASE_URL` and
`TEST_REDIS_URL` are set, local, on an explicit port, a `*_test` database, and
on a different server from the development URLs. It checks `APP_ENV` in the
process environment only (it must be unset or `test` there), then sets
`APP_ENV=test`, `DATABASE_URL` and `REDIS_URL` for the test process.
`APP_ENV=development` in `.env` does not block it.

```powershell
if (-not (Test-Path .env.test)) { Copy-Item .env.test.example .env.test }   # throwaway test-only values; gitignored; never overwrites
docker compose --profile test up -d postgres-test redis-test # 127.0.0.1:5434 and 127.0.0.1:6380, no volumes
uv run python scripts/migrate_test_db.py upgrade head        # needed once per new test container
uv run pytest
```

Name the two services as shown: `--profile test up -d` without service names
also starts (or recreates) the development services. Like every Compose
command, it needs `POSTGRES_PASSWORD` in `.env`.

The suite and `scripts/migrate_test_db.py` also load the application
settings, so `JWT_SECRET_KEY` and `OTP_SECRET_KEY` must be available too, from
the shell environment or `packly/.env` (step 1). The guard sets `APP_ENV`,
`DATABASE_URL` and `REDIS_URL` for the test run itself.

The test services keep their data in memory (tmpfs), so a new container
starts empty and must be migrated before the suite runs; the suite checks
that the test database is at the Alembic head and stops otherwise.

Static checks (the same as CI):

```powershell
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
uv run mypy src/packly/ tests/
```

## Migrations

| Where | How |
|---|---|
| Development | `uv run alembic upgrade head` after checking `DATABASE_URL` (see above), or the container command |
| Tests (local) | `uv run python scripts/migrate_test_db.py upgrade head` |
| CI | `scripts/migrate_test_db.py`: `upgrade head`, `downgrade base`, `upgrade head`, then `check` (drift), all on the disposable CI database |
| Production | Not set up. The image supports a one-off `alembic upgrade head`; there is no deployment yet |

`scripts/migrate_test_db.py` is test-only: it runs the test-safety guard and
Alembic in one process, and `migrations/env.py` refuses any target other than
the validated test database. It accepts only `upgrade head`,
`upgrade head --sql`, `downgrade base`, `check` and `current`.

## CI

`.github/workflows/ci.yml` runs on pushes and pull requests to `main` and
`develop`: locked dependency install, Ruff, formatting, Mypy, the migration
sequence above, and the full test suite, against throwaway PostgreSQL and
Redis service containers. It has run successfully on GitHub Actions for
Phase 0B (runs `47428348411` and `47428916511`) and for Phase 1 (PR run
`47439490504` and post-merge `main` run `47439808027`).

Phase 2 Steps 2.0–2.5 have run on GitHub Actions, including the
`frontend` and three-browser jobs: PR #5 run `47578464799` and PR #7 run
`47699200808`, both successful before merging (see `PROGRESS.md`). Phase 2
was completed through PRs #8–#10.

The browser tests run as one job per browser (Chromium, Firefox, WebKit),
each with a 30-minute limit and its own report and failure traces (WebKit
against the production build, see
[`docs/operations/frontend-serving.md`](docs/operations/frontend-serving.md)); the
backend job runs every `e2e_db` concurrency module as its own step
(`packly/README.md`).

## Current limitations

- **Not production-ready.** Nothing is deployed and the external release
  blockers remain open; see `PROGRESS.md`.
- **Phase 4 release conditions P1–P8 are open** (`docs/phase-4/phase-4-threat-model.md`):
  no hosting or staging (P1), no backed-up file volume (P2), real Resend not
  exercised (P3), the Phase 3 TD1 limiter decision (P5), the clamd scanner
  not deployed and the Step 4.B benchmark **not run** (P6), no alerting backend
  (P7), no restore rehearsal (P8). P4 (`verify-image.ps1`) passes in CI with
  PowerShell 7.
- **Frontend bundle above Vite's 500 kB warning:** 587.6 kB (185.3 kB gzip)
  at Step 2.2, 606.6 kB (189.3 kB gzip) at Step 2.4, 625.1 kB (193.8 kB gzip)
  at Step 2.5 (with the BT10 hotfix), 637.5 kB (198.2 kB gzip) at Step 2.6.
  No route-level code
  splitting yet (planned for review in Step 2.8).

- **Email OTP is not verified against real Resend.** The Resend client is
  tested only with a mocked transport. Production needs `EMAIL_PROVIDER=resend`,
  a Resend API key and a sender on a domain verified in Resend; none of this
  has been exercised end to end.
- **Unverified accounts can never sign in.** Accounts whose email was never
  verified (`email_verified_at` empty, i.e. created before Phase 1) get `403
  email_not_verified` and cannot refresh a session. There is no
  re-verification flow: all such accounts were development test accounts.
- **Sign-in code quota can be exhausted by others.** Each address can
  receive 1 code per 60 s, 5 per hour and 10 per 24 hours, whoever requests
  them (failed deliveries count too). Anyone can use up an address's quota
  and block that person's sign-in until the window ends: up to 1 hour for
  the hourly limit, up to 24 hours for the daily one. Accepted for Phase 1
  (see `PROGRESS.md`, Phase 1, Remaining issues).
- Phone OTP endpoints were removed; phone is now an optional contact field.
- In `development` and `test`, OTP codes are written to the application log
  (`EMAIL_PROVIDER=console`) instead of being sent.
- Capabilities have an `embedding` (vector) column, but nothing populates or
  queries it yet. (`LLM_KEY` was removed in Phase 2.8 and is refused at
  startup: delete it from your `.env`.)
- No deployment, hosting, backups, monitoring or external provider
  integrations are configured.
- Validation errors echo submitted input back to the client.
- The rate limiter is synchronous and can block the event loop for up to
  about 1 s per Redis call when Redis is slow or unreachable.

See [`PROGRESS.md`](PROGRESS.md) for the full list and verification evidence.
