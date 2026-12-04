# Packly backend

FastAPI modular monolith for Packly. Setup overview and limitations: the root
[`README.md`](../README.md). Status and verification evidence:
[`PROGRESS.md`](../PROGRESS.md). **Not production-ready.**

All commands below run from this directory (`packly/`) and are written for
Windows PowerShell.

## Layout

```
src/packly/
  main.py                 create_app(): middleware, exception handlers, routers, lifespan
  core/                   shared infrastructure (see below)
  modules/
    identity/             users, organizations, memberships, sessions, email OTP sign-in
    catalog/              factories and capabilities (staff-only administration)
migrations/               Alembic environment (env.py) and revisions (versions/)
scripts/
  migrate_test_db.py      Alembic for the validated TEST database only
  verify-image.ps1        checks for the production image (PowerShell)
tests/                    pytest suite; tests/__init__.py holds the test-safety guard
Dockerfile, .dockerignore production image
docker-compose.yml        local development and disposable test services
alembic.ini, pyproject.toml, uv.lock
```

Each module follows the same layers: `models.py` (SQLAlchemy), `schemas.py`
(Pydantic), `repository.py` (queries), `service.py` (business rules),
`router.py` (HTTP), `deps.py` (FastAPI dependencies).

## Modules

### identity

- **Models:** `users` (email, name, optional phone, `email_verified_at`), `organizations` (type `buyer`,
  `factory` or `staff`; `verified` flag), `memberships` (role `owner`,
  `member` or `viewer`; one per user and organization), `sessions` (hashed
  refresh tokens with expiry and revocation).
- **Email identity** (`utils/email.py`): email is the sign-in identifier,
  ASCII only, stored trimmed and lower-cased; a unique index on
  `lower(email)` rejects case-insensitive duplicates. Phone is optional contact information (still
  unique when set; `utils/phone.py` normalizes it).
- **Email OTP** (`utils/otp.py`): 6-digit codes from `secrets`, stored in
  Redis only as an HMAC (keyed with `OTP_SECRET_KEY`) for `OTP_TTL` seconds.
  A code works once. Each code allows `MAX_ATTEMPTS` wrong guesses; after
  that the code is deleted (even the right code is refused). Nothing else is
  locked, so an attacker's guesses never block the address owner. A new code
  replaces the previous one and starts a new attempt budget. Sending is
  limited per address: one code every 60 s, 5 per hour, 10 per 24 hours
  (fixed windows from the first request; `429` with `Retry-After`). Checks
  and counters run as atomic Redis Lua scripts, so concurrent requests cannot
  exceed any limit. Redis keys use an HMAC of the address, never the address.
- **Delivery** (`email_sender.py`): `EMAIL_PROVIDER=console` logs the code
  (development and test only); `resend` makes one HTTPS request to the Resend
  API (5 s total timeout, no retry). A code is stored only after the provider
  accepted it, so a failure leaves any previous code valid; the failure
  returns `503 email_unavailable`, releases the 60 s cooldown and still
  counts towards the hourly/daily limits. If Redis is unavailable, the
  endpoints return `503 otp_unavailable`. Errors and logs never contain the
  API key, the code or the provider's response body.
- **Sign-in flow:** `request` always answers 202 with the same message,
  whether or not an account exists. `verify` with a correct code signs an
  existing user in; for an unknown address it returns `404
  registration_required` without using the code, which `register` then
  consumes. Accounts whose email was never verified get `403
  email_not_verified`; there is no re-verification flow.
- **Tokens:** HS256 JWT access tokens; refresh tokens are random, stored only
  as hashes in `sessions`, and rotated on every refresh. Reusing a consumed
  refresh token revokes all of that user's sessions. Refreshing a session of
  an account with an unverified email revokes that session (`401`).
- **Organizations and memberships:** creation, verification and member
  management exist in `IdentityService` but have **no HTTP endpoints** yet.

### catalog

Factories and their capabilities (product type, materials, printing, and an
`embedding` vector column that nothing populates yet). Every endpoint
requires platform staff: a membership (any role) in an organization of type
`staff`, checked against the database on each request; other authenticated
users get `403`. Nothing in the repository creates a staff organization or
membership: no HTTP endpoint, script, seed or migration does, and the
organization and member functions of `IdentityService` are not exposed over
HTTP. Create endpoints require an
`Idempotency-Key` header; list endpoints use cursor pagination
(`after`, `limit` 1 to 100).

## HTTP endpoints

| Method and path | Purpose | Rate limit |
|---|---|---|
| `POST /v1/auth/email/otp/request` | Send a sign-in code to an email address (always 202) | 3/minute |
| `POST /v1/auth/email/otp/verify` | Sign in with email and code, optional `organization_id`, get tokens | 5/minute |
| `POST /v1/auth/register` | Register with email, code, name and optional phone; get tokens | 5/minute |
| `POST /v1/auth/refresh` | Rotate the refresh token, get new tokens | 20/minute |
| `POST /v1/auth/logout` | Revoke a refresh token | 20/minute |
| `GET /v1/me` | Current user | |
| `POST /v1/admin/factories` | Create a factory (staff, `Idempotency-Key`) | |
| `GET /v1/admin/factories` | List factories (staff, cursor pagination) | |
| `GET /v1/admin/factories/{factory_id}` | Factory with capabilities (staff) | |
| `PATCH /v1/admin/factories/{factory_id}` | Update a factory (staff) | |
| `POST /v1/admin/factories/{factory_id}/capabilities` | Add a capability (staff, `Idempotency-Key`) | |
| `PATCH /v1/admin/capabilities/{capability_id}` | Update a capability (staff) | |
| `GET /healthz` | Liveness | |
| `GET /readyz` | Readiness | |

Interactive API docs are served by FastAPI at `/docs`.

## Core infrastructure (`src/packly/core/`)

| Module | Responsibility |
|---|---|
| `config.py` | Settings (pydantic-settings), validated at import |
| `db.py` | Async SQLAlchemy engine and session dependency (`get_db`) |
| `redis.py` | Async Redis client |
| `ratelimit.py` | slowapi limiter on Redis (1 s connect and socket timeouts; synchronous) |
| `security.py` | JWT creation and decoding, refresh-token generation and hashing |
| `errors.py` | Application errors and JSON exception handlers |
| `middleware.py` | Request ID (`X-Request-ID`, generated if absent or invalid) and access logging |
| `logging.py` | structlog JSON logging |
| `idempotency.py` | `Idempotency-Key` handling, stored in the `idempotency_keys` table |
| `pagination.py` | Cursor pagination (`Page`, `after`, `limit`) |
| `models.py` | Declarative base, UUIDv7 primary keys, timestamps, constraint naming |
| `health.py` | `/healthz` and `/readyz` |
| `lifecycle.py` | Application lifespan |

## Configuration

Settings come from the process environment, then from `.env` in the working
directory (the environment wins). `.env.example` lists the values to set.

| Variable | Required | Notes |
|---|---|---|
| `APP_ENV` | yes | `development`, `test` or `production`. `IS_PRODUCTION` is rejected |
| `DATABASE_URL` | yes | `postgresql+asyncpg://...` |
| `REDIS_URL` | yes | `redis://` or `rediss://` |
| `JWT_SECRET_KEY` | yes | In production: at least 32 characters, not a placeholder |
| `OTP_SECRET_KEY` | yes | Same rules; must differ from `JWT_SECRET_KEY` in production |
| `FORWARDED_ALLOW_IPS` | production | Proxy IPs or CIDR ranges; `*`, `0.0.0.0/0`, `::/0` rejected. Also read by uvicorn |
| `ACCESS_TOKEN_EXPIRE_SECONDS` | no | Default 900 |
| `REFRESH_TOKEN_EXPIRE_DAYS` | no | Default 30 |
| `OTP_TTL` | no | Seconds, default 300 |
| `MAX_ATTEMPTS` | no | Wrong guesses allowed per code before it is deleted, default 5 |
| `EMAIL_PROVIDER` | production | `console` (default; development and test) or `resend` (required in production) |
| `RESEND_API_KEY` | with `resend` | Resend API key; never logged |
| `EMAIL_FROM` | with `resend` | Sender, e.g. `Packly <no-reply@your-verified-domain>`; the domain must be verified in Resend |
| `JWT_ALGORITHM` | no | Only `HS256` is accepted |
| `LLM_KEY` | no | Accepted, unused |

Used outside the settings:

- `POSTGRES_PASSWORD`: read by `docker-compose.yml` for the development
  PostgreSQL and the backend container's `DATABASE_URL`. Required (non-empty)
  and URL-safe; every Compose command fails without it, including
  `--profile test`. PostgreSQL applies it only when the `pgdata` volume is
  first initialized: with an existing volume it must remain the password that
  volume was created with.
- `TEST_DATABASE_URL`, `TEST_REDIS_URL`: test targets, read by the test guard
  (environment or `.env.test`; see `.env.test.example`). Tests never fall back
  to `DATABASE_URL` / `REDIS_URL`.
- `WEB_CONCURRENCY`: uvicorn worker count in the image (default 1).

Invalid configuration stops the process at startup with a message that names
the problem, never the value.

## Database and Redis

- **Development:** `docker compose up -d` starts `postgres`
  (`pgvector/pgvector:pg16`, `127.0.0.1:5433`, volume `pgdata`) and `redis`
  (`redis:7-alpine`, `127.0.0.1:6379`, volume `redisdata`), both with health
  checks. `docker compose --profile app up -d --build` adds `backend`, which
  waits for both to be healthy and reaches them by service name: Compose
  overrides `APP_ENV` (`development`), `DATABASE_URL` and `REDIS_URL` from
  `.env` for that container. On the host, the shell environment and `.env`
  apply as described under Configuration (`APP_ENV` must be set in one of
  them).
- **Tests:** `docker compose --profile test up -d postgres-test redis-test`
  starts `postgres-test` (`127.0.0.1:5434`, database `packly_test`) and
  `redis-test` (`127.0.0.1:6380`), on their own network, with tmpfs storage
  and no volumes.
- The first migration enables the `vector` and `pgcrypto` extensions.

## Application lifespan

Settings are validated when the modules that build the engine, the Redis
client and the limiter are imported, before the lifespan runs. Lifespan
startup opens no connection. On shutdown it closes Redis and disposes of the
database pool; each close is logged, and a failing close does not stop the
others. The rate limiter's Redis connections are not closed explicitly.

## Liveness and readiness

- `GET /healthz`: `200 {"status":"ok"}` while the process serves requests.
  It never touches PostgreSQL or Redis. The Docker `HEALTHCHECK` uses it.
- `GET /readyz`: runs `SELECT 1` on PostgreSQL and `PING` on Redis,
  concurrently, 2 s timeout each. `200` when both pass, otherwise `503`;
  the body says `ok` or `unavailable` per dependency, never why. The result is
  cached for 1 s, with at most one check in flight.

Both responses carry `Cache-Control: no-store`.

## Migrations

Migrations are never run at application startup.

| Target | Command |
|---|---|
| Development database | `uv run alembic upgrade head` (uses `DATABASE_URL`; check it first, see below) |
| Development, in the container | `docker compose --profile app run --rm backend alembic upgrade head` |
| Local test database | `uv run python scripts/migrate_test_db.py upgrade head` |
| CI | `migrate_test_db.py` `upgrade head`, `downgrade base`, `upgrade head`, `check` |

**Host-side `alembic` has no target guard.** It migrates whatever
`DATABASE_URL` resolves to: the process environment first, `.env` only if the
variable is not set there. A test or production URL set in the process
environment would be migrated as-is. Before running it, check whether it is
set, without printing the value:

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

The container command always targets the development `postgres` service,
because Compose builds the backend's `DATABASE_URL` from the service name.

`scripts/migrate_test_db.py` runs the test-safety guard, confirms the
settings resolve to the validated test targets, then runs Alembic in the same
process; `migrations/env.py` stops before creating an engine if the URL
differs. It accepts only `upgrade head`, `upgrade head --sql` (offline SQL,
no connection), `downgrade base`, `check` and `current`. `downgrade base`
drops every table: only for the disposable CI database.

## Development and testing commands

```powershell
uv sync                                      # install dependencies from uv.lock
uv run uvicorn packly.main:app --reload      # run the API on the host

uv run python scripts/migrate_test_db.py upgrade head   # migrate the test database
uv run pytest                                            # full suite (test services required)

uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
uv run mypy src/packly/ tests/
```

The suite and the migration wrapper need the test services, `.env.test` (or
the `TEST_*` variables), and `JWT_SECRET_KEY` and `OTP_SECRET_KEY` from the
shell environment or `.env`: they load the application settings, and
`.env.test.example` holds only the test URLs. The guard checks `APP_ENV` in
the process environment only (unset or `test`), then sets `APP_ENV=test`,
`DATABASE_URL` and `REDIS_URL` for the test process; `APP_ENV=development` in
`.env` does not block it. Without valid test targets, the guard stops pytest
before any test runs.

## Production image

`Dockerfile` builds a non-root (UID 10001) image that runs uvicorn on port
8000 with `--lifespan on`, contains only the installed package, `alembic.ini`
and `migrations/`, and takes all configuration from environment variables.
`scripts/verify-image.ps1` checks a built image (contents, hardening, health,
configuration errors, offline migrations, graceful shutdown) without real
services. No deployment uses the image yet.
