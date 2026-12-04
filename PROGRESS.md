# Packly — Progress

Status: **pre-production. Not production-ready.** Production sign-in is blocked
until Phase 1 (Email OTP via Resend). Phase 0B is complete; completing it does
**not** make Packly production-ready (see Known limitations).

## Completed

| Phase | What | Commit |
|---|---|---|
| 0A | Test database and Redis isolated behind a mandatory safety guard (`tests/__init__.py`, `tests/_safety.py`); disposable `postgres-test` / `redis-test` services; CI uses dedicated test services | `4679024` |
| 0B | Production foundation (0B.0 to 0B.6, below); verified locally and on GitHub Actions (run `47428348411`) | `b436073` |

## Phase 0B — Production foundation (complete)

| Step | Scope | Status |
|---|---|---|
| 0B.0 | Phase 0A cleanup, review, commit | done (`4679024`) |
| 0B.1 | Dependency hygiene; `APP_ENV`; configuration validation; production OTP 503 | complete (`b436073`); verified locally and in CI |
| 0B.2 | Lifespan, liveness (`/healthz`), readiness (`/readyz`); review hardening (limiter timeouts, readiness cache, dotenv legacy check) | complete (`b436073`); verified locally and in CI |
| 0B.3 | Production Dockerfile, `.dockerignore`, `scripts/verify-image.ps1` | complete (`b436073`): all gates verified locally; the image is not built in CI |
| 0B.4 | Dev Compose corrections (`docker-compose.yml`) | complete (`b436073`): runtime-validated locally; migrations not yet run in the container |
| 0B.5 | CI hardening, migration checks | complete (`b436073`): verified locally (full suite, drift check) and on GitHub Actions (run `47428348411`) |
| 0B.6 | README, final verification | complete (`b436073`): documentation verified locally; CI verification recorded below |

## Phase 0B.3 verification (2026-12-04, local Docker Desktop)

Image `packly:0b3-local`, ID
`sha256:aca7f54e7dd4438caad9ef5c636ae3e9d5e4a1a4f6f6c827ac54dfb60c1a6e03`
(about 75 MB). Base `python:3.13.18-slim-trixie` and `uv:0.13.6`, both pinned
by digest.

| Gate | Result | Evidence |
|---|---|---|
| A. Build | PASS | `docker build -t packly:0b3-local packly`; `uv sync --locked --no-dev` |
| B. Image contents | PASS | `/app` = `.venv`, `alembic.ini`, `migrations`; no `.env`, tests, source tree, uv, pip or dev tools; layer scan found no secrets |
| C. Runtime security | PASS | `--read-only --cap-drop ALL --security-opt no-new-privileges`, bridge network, no mounts; PID 1 UID/GID 10001, no capabilities, `NoNewPrivs=1`; nothing writable |
| D. Health and configuration | PASS | `/healthz` 200; `/readyz` 503 with no details; HEALTHCHECK healthy; 6 invalid production configurations exit 1 without leaking values |
| E. Migrations, offline | PASS | `alembic --help`; `alembic upgrade head --sql` with `--network none`: 8 `CREATE TABLE`, no database contacted |
| F. Shutdown, request in flight | PASS | SIGTERM at 0.52 s while `/readyz` was in flight; the request completed normally (503) at 2.01 s; container exit 0 at 2.76 s; no request cancelled |
| G. Regression | PASS | full suite **358 passed** against the dedicated test services; ruff, `ruff format --check`, mypy (34 files) and `git diff --check` clean |

Commands:

- Image checks (B-F), 44 checks:
  `powershell -ExecutionPolicy Bypass -File packly\scripts\verify-image.ps1 -Image packly:0b3-local`
  uses throwaway secrets and an unreachable dependency address; it never reads
  `.env` and never contacts a real database or Redis.
- Full suite, from `packly/` with `APP_ENV`, `DATABASE_URL` and `REDIS_URL`
  unset: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`.
  The guard confirmed the targets `<local>:5434/packly_test` and
  `<local>:6380/0`. Development containers, volumes and network were unchanged.

Fix made during verification: the base image's system `pip` was removed from
the runtime stage. The app runs from `/app/.venv`, so pip is never needed at
run time; removing it means a process inside the container cannot install
packages with it. `ensurepip` and `venv` remain (standard library), so this is
hardening, not a guarantee that nothing can be installed.

## Phase 0B.4: development Compose (2026-12-04)

Changes, `packly/docker-compose.yml` only (test services untouched):

- `name: packly` pinned, matching the existing project labels, so
  `packly_pgdata` and `packly_default` stay attached.
- Development ports bound to `127.0.0.1`; numbers unchanged (5433, 6379, 8000),
  so `.env` URLs and the test guard are unaffected. They were on all interfaces.
- `backend` (profile `app`): `APP_ENV=development`, and `DATABASE_URL` /
  `REDIS_URL` pointing at the `postgres` / `redis` services (password
  interpolated from `POSTGRES_PASSWORD`). Before, it used `.env`'s
  `localhost` URLs, which inside a container point at the container itself.
  Runs with the 0B.3 hardening (`read_only`, `cap_drop: ALL`,
  `no-new-privileges`).
- Dev Redis data in the named volume `redisdata` (was an anonymous volume).
- Header comment with start, stop, migration and test-service commands.

Validation (in a scratch copy with a dummy `.env`; the real `.env` was not used):

- `docker compose [--profile app] [--profile test] config --quiet`: all four
  profile combinations valid. Resolved model: dev services on `packly_default`,
  test services on `packly_packly-test` with tmpfs only and no shared volume.
  Both dev services have health checks, and `backend` waits for them to be
  healthy.
- `docker compose --dry-run up -d --no-build --pull never` against the real
  project: would recreate `packly-postgres-1` (data kept in `packly_pgdata`)
  and `packly-redis-1` (new volume `packly_redisdata`). Test services: "Running",
  no change. Docker resources were identical before and after the dry runs.
- ruff, `ruff format --check`, mypy clean; DB-free tests 297 passed; the test
  guard still passes for `<local>:5434/packly_test` and `<local>:6380/0`, and
  still rejects a test URL on the dev server.

Pre-runtime review: `POSTGRES_PASSWORD` made required in both places it is
used. Checked in a scratch copy with dummy values: missing or empty password
fails all four profile combinations (exit 1). A generated password works, and
SQLAlchemy `make_url` parses the backend `DATABASE_URL` to host `postgres`,
port 5432, with user, password and database matching the `postgres` service.
A password that is not URL-safe still passes Compose but parses incorrectly
(documented). A malformed file fails (exit 1). Test services and the test
network are identical to HEAD.

Runtime validation (2026-12-04, approved): `docker compose --profile app up -d
--build` from `packly/`, exit 0.

- `packly-postgres-1` and `packly-redis-1` recreated; `packly-backend-1`
  created from the built image `packly-backend`. All three running and
  healthy, with 0 restarts.
- PostgreSQL reused the existing data in `packly_pgdata` ("Skipping
  initialization"; no initdb, no FATAL or authentication errors). Redis now
  uses `packly_redisdata`.
- From the host: `GET /healthz` returned 200 `{"status":"ok"}`. `GET /readyz`
  returned 200 `{"status":"ready","checks":{"database":"ok","redis":"ok"}}`
  twice, after the cache TTL expired. That is a real `SELECT 1` and Redis
  `PING` from the app through the service names, using the existing
  PostgreSQL password.
- Ports bound to `127.0.0.1` only (5433, 6379, 8000). A connection to a
  non-loopback host address (a virtual adapter, not the LAN address) was
  refused.
- Backend: UID/GID 10001, read-only root, `CapDrop=[ALL]`,
  `no-new-privileges:true`. Logs contain no connection strings, passwords or
  tracebacks.
- Test containers unchanged (same IDs and start times, healthy). The
  standalone `packly-postgres` was not touched (still stopped).

Not tested: `alembic upgrade head` (it changes the development schema and
needs separate approval), any API endpoint that uses the database beyond
readiness, and the dev data contents.

## Phase 0B.5: CI hardening and migration safety (2026-12-04)

Changes:

- `packly/scripts/migrate_test_db.py` (new): runs Alembic against the
  validated TEST database only. It accepts only `upgrade head`,
  `upgrade head --sql`, `downgrade base`, `check` and `current`; anything else
  exits 2.
  - It imports `tests`, so the existing guard runs; no guard rule is copied.
  - It then requires the settings to match the guard's database and Redis
    targets, with `APP_ENV=test`. Any failure exits 3 before Alembic loads.
  - Alembic runs in the same process, with the validated URL passed as an
    attribute. It prints only `host:port/db`.
  - It is not a production migration tool.
- `packly/migrations/env.py` (approved change to a protected file):
  - When the attribute is set and the selected URL differs, it stops before
    any engine is created, with a message containing no URL. Plain `alembic`
    usage is unchanged.
  - `%` in the URL is escaped for ConfigParser. Previously a `%`, common in
    URL-encoded passwords, raised an error that quoted the whole URL.
- `.github/workflows/ci.yml`:
  - Migrations go through the wrapper; the job sets no `DATABASE_URL`.
  - Adds the round trip `upgrade head`, `downgrade base`, `upgrade head`, on
    the disposable CI database only.
  - Ruff and format checks cover `src/` and `tests/`; mypy covers
    `src/packly/` and `tests/`.
  - uv pinned to 0.13.6; `timeout-minutes: 20`. Permissions and concurrency
    are unchanged.
- `packly/tests/test_errors.py`: `count_orgs` now raises if `get_db()` yields
  no session (mypy `return` error).
- `packly/tests/test_migration_safety.py` (new, 23 DB-free tests). Engine
  creation is trapped, and wrapper runs use fake URLs with `--sql` only:
  - a URL containing `%` is preserved offline and online, and reaches the
    engine unchanged;
  - a mismatched target stops before any engine (online and offline);
  - 10 unsupported invocations are rejected;
  - 6 unsafe targets are refused before Alembic;
  - a preset `DATABASE_URL` is replaced by the validated target;
  - no fake password or URL appears in any output.
  The 5 `env.py` tests fail against the original `env.py` (checked by
  temporarily restoring it).

Verification (DB-free only):

- `ruff check src tests scripts`, `ruff format --check src tests scripts`,
  `mypy src/packly tests scripts` (52 files; the CI command
  `mypy src/packly/ tests/` covers 51 files): all clean, with no mypy
  setting changed.
- pytest with fabricated `TEST_*` URLs: DB-free selection plus the new tests,
  **320 passed** (297 + 23), `-W error`. The whole suite now collects 381
  tests.
- With CI's own environment values, the wrapper's `upgrade head --sql`
  (offline) exits 0 on `<local>:5434/packly_test`, with no URL in the output.
- CI YAML parses. No step sets `DATABASE_URL`, and no step calls `alembic`
  directly.

Runtime verification against the local test services (2026-12-04, approved):

- The guard resolved the targets to `<local>:5434/packly_test` (database) and
  `<local>:6380/0` (Redis).
- `python scripts/migrate_test_db.py current`: `96b6ff534314 (head)`, the
  expected head.
- `python scripts/migrate_test_db.py check`: exit 0, "No new upgrade
  operations detected" (no drift). The head was unchanged afterwards.
- Full suite, `python -m pytest -q -p no:cacheprovider`: **381 passed**, with
  no failures or skips.
- `ruff check src/ tests/`, `ruff format --check src/ tests/` and
  `mypy src/packly/ tests/`: passed.
- No local `upgrade` or `downgrade` was run (only `current` and `check`).
  The development database and Redis were not accessed. Docker resources were
  identical before and after.
- Git HEAD remained `4679024`; nothing staged, committed or pushed.

Added afterwards (Phase 0B.6 approval): CI runs
`uv run python scripts/migrate_test_db.py check` after the round trip and
before pytest. Order: `upgrade head`, `downgrade base`, `upgrade head`,
`check`, pytest. All on the disposable CI database.

The wrapper's online `upgrade head`, `downgrade base`, `upgrade head` and
`check` against a real database were later verified on GitHub Actions (see
Phase 0B closure below); locally only `current` and `check` were run.

## Phase 0B.6: documentation (2026-12-04)

- `README.md` (new, repository root): what Packly is; architecture; stack;
  local setup from `.env.example`; development stack commands; test commands;
  migration workflow (development, tests, CI); CI; current limitations.
- `packly/README.md` (was empty): layout; modules and responsibilities; all
  HTTP endpoints with rate limits; core infrastructure; configuration
  variables; database and Redis; lifespan; liveness and readiness;
  migrations; commands; the production image.
- Written from the code: routes checked against the application's OpenAPI
  schema (14 paths), variables against `core/config.py`, Compose services,
  ports and volumes against `docker-compose.yml`, and commands against the
  scripts and tools.
- No production readiness, email OTP, deployment, backups, monitoring or
  provider integration is claimed: the READMEs state they do not exist.

Verification:

- `git diff --check` clean.
- Ruff, format and mypy (CI commands) clean.
- DB-free selection 320 passed (`-W error`); the full suite collects 381.
- CI YAML parses and the migration order was checked.
- The DB-backed suite was not rerun: there was no code change after the
  Stage 1 run.

## Phase 0B closure: GitHub Actions verification (2026-12-04)

- Commit verified: `b436073b56e743702e3f5aeb67c5fb1cef6fb5af` (branch
  `chore/test-db-isolation`, PR #2 into `main`, not merged).
- Run: `47428348411`, event `pull_request`, attempt 1, conclusion **success**:
  https://github.com/Ahmed-Salem10/Packly/actions/runs/47428348411
- Job "Code Quality & Tests": success. Every step succeeded, in this order:
  install dependencies (`uv sync --locked`), Ruff lint, Ruff format, Mypy,
  `migrate_test_db.py upgrade head`, `downgrade base`, `upgrade head`,
  `check` (drift), pytest.
- Evidence: per-step conclusions from the GitHub API, and 0 check-run
  annotations. The job logs were not read (downloading them requires an
  authenticated account), so the CI test count was not observed. The suite has
  no skip or xfail markers and CI runs `pytest -q` without filters, so a
  successful pytest step means every collected test passed (381 are collected
  locally at this commit).

Local verification (Phases 0B.1 to 0B.6, Docker Desktop and the local test
services) and GitHub Actions verification are separate: CI covered lint,
format, types, the migration round trip, the drift check and pytest; it did
not build the image, run `verify-image.ps1` or use the development Compose
stack.

## Not yet verified

- The CI job logs (see above); the CI pass is established from step results.
- Readiness and limiter behaviour against a real slow or failing Redis/Postgres
  under load (tested only with local fakes and a non-answering socket).
- The image has not been built in CI or scanned by a vulnerability scanner.
- The image has run against real PostgreSQL/Redis only in the local
  development stack (Phase 0B.4: `/readyz` 200), never behind a real reverse
  proxy.

## Decisions

- `APP_ENV` (`development` | `test` | `production`) is required; `IS_PRODUCTION`
  is rejected wherever it is set. Tests and CI always run with `APP_ENV=test`.
- Production requires `JWT_SECRET_KEY` and `OTP_SECRET_KEY` of at least 32
  characters, distinct, and not placeholders; values never appear in errors.
  These checks do not prove randomness: secrets must be generated with a CSPRNG.
- `JWT_ALGORITHM` is fixed to `HS256`.
- `FORWARDED_ALLOW_IPS` is required in production and accepts explicit IPs or
  CIDR ranges only (`*`, `0.0.0.0/0`, `::/0` rejected everywhere).
- In production both phone OTP endpoints return `503 otp_unavailable`.
  Phase 1: Email OTP via Resend, email as the primary identity, phone an
  optional contact field; JWT, refresh rotation, sessions, RBAC and
  organization isolation are preserved.
- `LLM_KEY` stays optional and is unused.
- No production Compose stack yet (hosting not decided). `docker-compose.yml`
  is for local development and disposable test services only.
- No automatic migrations at application startup. Migrations run as a one-off
  command with the image: `docker run --rm <env> <image> alembic upgrade head`.
- Container: uvicorn alone (no Gunicorn), one worker unless `WEB_CONCURRENCY`
  is set, `--timeout-graceful-shutdown 5`. The master plan's Gunicorn with
  Uvicorn workers is deferred to Phase 32.
- Docker HEALTHCHECK uses `/healthz` (liveness) only.
- Settings are validated when the modules that build the engine, the Redis
  client and the limiter are imported (`core/db.py`, `core/redis.py`,
  `core/ratelimit.py`), i.e. before the lifespan runs. Lifespan startup opens
  no PostgreSQL or Redis connection. `/readyz` checks dependency availability
  (both, concurrently, 2 s timeout each) and returns 503 with no internal
  details; `/healthz` never touches dependencies.
- `/readyz` result is cached for 1 s per event loop, with one in-flight check
  at a time (single flight); only the two booleans are cached.
- Rate-limiter Redis storage: 1 s connect and socket timeouts (via slowapi
  `storage_options`). Thresholds unchanged.

## Known limitations

- No production OTP delivery: production authentication is not possible yet.
- Validation errors echo submitted input back to the client
  (`core/errors.py`); to be addressed later.
- CI lint/format/mypy do not cover `scripts/` or `migrations/` (the
  wrapper is clean locally; `migrations/` has 17 lint and 3 format issues,
  left untouched).
- The rate limiter is synchronous: each check still runs on the event loop and
  can block it for up to ~1 s per Redis call when Redis is slow or unreachable
  (then the request fails). The limiter's Redis connections are not closed at
  shutdown (no documented close API); process exit releases them.
- Startup validates configuration at import time (`core/db.py`, `core/redis.py`,
  `core/ratelimit.py`), before the lifespan runs.
- In production, malformed JSON to the OTP endpoints returns 422, not 503
  (body parsing precedes dependencies); nothing is sent or stored.
- `FORWARDED_ALLOW_IPS` set only in `.env` is validated but not seen by
  uvicorn, which reads the process environment. The image never uses `.env`:
  configuration comes from container environment variables, which uvicorn
  sees. This still applies to running uvicorn locally with a `.env` file.
- Image: `--timeout-graceful-shutdown 5` bounds only the wait for in-flight
  requests. The lifespan shutdown that follows (closing Redis and the database
  pool) is not bounded by it; the orchestrator's stop timeout is the final bound.
- Image: the removed pip still occupies bytes in a lower base layer. It is
  unreachable at run time and only costs size.
- Image: `/dev/shm` stays writable. It is Docker's per-container memory mount,
  not part of the read-only root filesystem, and the app does not use it.
- Image: the port is fixed at 8000; `useradd` warns that UID 10001 is above the
  system UID range (harmless).
- Image: a fatal configuration error prints a Python traceback on stderr. It
  contains code frames and the fixed error message, never configuration values.
- Each HEALTHCHECK probe writes one request log line (every 30 s).
- Compose: `POSTGRES_PASSWORD` is required (`${POSTGRES_PASSWORD:?...}`): every
  Compose command fails if it is unset or empty, including `--profile test`.
  It must be URL-safe (it is interpolated into the backend's `DATABASE_URL`);
  Compose cannot check that. `POSTGRES_PASSWORD` only applies when the
  `pgdata` volume is first initialised: it must match the password the existing
  volume was created with.
- Compose: `docker compose --profile test up -d` without service names also
  starts (and, after this change, recreates) the development services. Use
  the documented `up -d postgres-test redis-test`.
- Compose: the standalone container `packly-postgres` (pg18, not managed by
  Compose) also publishes host port 5433; it conflicts with `postgres` if both
  run. Left untouched.
- Compose: the old anonymous Redis volume (`4849c4...`) stayed on disk after
  the recreation and is now unused (confirmed at runtime). Deleting it is your
  decision.
- Compose: images are pinned to a major version only (`pgvector:pg16`,
  `redis:7-alpine`), not by digest.
- Compose: dev Redis has no password (loopback-only port).

## Release-candidate review findings (LOW, deferred)

From the final read-only review of Phase 0B. None blocked the commit; line
numbers refer to `b436073`.

1. `packly/.gitignore:234`: `packly/design/` matches `packly/packly/design/`
   and has no effect (left uncommitted in the working tree, not part of
   `b436073`). Root `.gitignore` `/design/` is the rule that applies.
2. `packly/src/packly/core/config.py:17`: imports `python-dotenv`, which is
   not a declared dependency (installed through `pydantic-settings`).
3. `config.py:30-44, 134`: the production placeholder check can reject a
   properly generated secret (estimated about 0.1% per `token_urlsafe(48)`
   value, mostly `"ci-"`); regenerating fixes it.
4. `core/health.py:86-92`, `core/lifecycle.py:59`: an in-flight readiness
   check is not cancelled at shutdown; its result is discarded.
5. `packly/docker-compose.yml:6`: the header lists host-side
   `uv run alembic upgrade head` without the `DATABASE_URL` caution given in
   the READMEs.
6. No `.gitattributes`: line endings depend on each machine's
   `core.autocrlf`; commits are normalized to LF.
7. `migrations/`: 17 Ruff issues; CI does not lint `migrations/` or
   `scripts/` (also listed under Known limitations).
8. `README.md`: the CI description omits the `workflow_dispatch` trigger.
9. `README.md`: "before anything is imported" means before `packly` is
   imported.
10. `packly/README.md:23`: the guard logic is in `tests/_safety.py`;
    `tests/__init__.py` runs it.
11. `packly/README.md:91`: settings are validated on the first
    `get_settings()` call (which happens at import of `db`, `redis` and
    `ratelimit`), not by `config.py` at import.
12. `packly/README.md:246`: the image holds `/app/.venv` (package and runtime
    dependencies) on the base Python image, not "only the installed package".
13. `PROGRESS.md`: the 0B.1 and 0B.2 rows still said "in review". Resolved by
    this closure update.
