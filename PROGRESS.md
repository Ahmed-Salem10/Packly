# Packly — Progress

Status: **pre-production. Not production-ready.** Phase 1 (Email OTP via
Resend) is complete: merged into `main` through PR #3 (merge commit
`458669b`) and verified on GitHub Actions; it is not verified against the
real Resend service. Phase 0B is complete; neither phase makes Packly
production-ready (see Known limitations).

## Completed

| Phase | What | Commit |
|---|---|---|
| 0A | Test database and Redis isolated behind a mandatory safety guard (`tests/__init__.py`, `tests/_safety.py`); disposable `postgres-test` / `redis-test` services; CI uses dedicated test services | `4679024` |
| 0B | Production foundation (0B.0 to 0B.6, below); verified locally and on GitHub Actions (run `47428348411`) | `b436073` |
| 1 | Email OTP authentication (below); merged through PR #3; verified locally and on GitHub Actions (runs `47439490504` and `47439808027`) | `90a057c` (merge `458669b`) |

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
  `chore/test-db-isolation`, PR #2 into `main`, not merged at the time of this
  run; PR #2 was later merged into `main` as merge commit `261bdd7`).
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
- Phase 1: email is the primary identity, phone an optional contact field;
  the phone OTP endpoints are removed. JWT, refresh rotation, sessions, RBAC
  and organization isolation are preserved. See "Phase 1" below.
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

- Email OTP delivery has not been exercised against real Resend (see Phase 1).
- Accepted risk: anyone can exhaust an address's sign-in code quota and
  block that person's sign-in for up to 24 hours (see Phase 1, Remaining
  issues).
- Accounts with an unverified email (all created before Phase 1, all test
  accounts) can never sign in or refresh a session; there is no
  re-verification flow (see Phase 1).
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

## Phase 1 — Email authentication (complete)

Branch `feat/phase-1-email-otp`, created from `main` at `261bdd7` (the merge
commit of PR #2, which merged Phase 0B). Its single commit `90a057c` was
merged into `main` through PR #3 as merge commit
`458669b1751a01cc5cac19b0dceb100ac06d0674` (2026-12-04 22:37 UTC).

| Step | Scope | Status |
|---|---|---|
| 1.0 | Branch from verified `main` | done |
| 1.1 | Identity model and migration `5f1c2a9e7d40` | implemented; verified on the test DB |
| 1.2 | Email provider (console, Resend via httpx) and settings | implemented; Resend tested with a mocked transport only |
| 1.3 | Email OTP endpoints, registration, sign-in | implemented; tested locally |
| 1.4 | Tests and regression checks | 487 passed locally |
| 1.5 | Documentation | this section, READMEs, `.env.example` |
| 1.6 | Review (2026-12-05) and fix pass | review findings H1, M1 to M6, L1 to L8 fixed; approved |
| 1.7 | Merge and GitHub Actions verification | merged through PR #3 (`458669b`); CI runs `47439490504` and `47439808027` succeeded |

### Sign-in security model

- 6-digit codes from `secrets`, stored in Redis only as an HMAC
  (`OTP_SECRET_KEY`), for `OTP_TTL` (300 s). A code works once.
- Each code allows `MAX_ATTEMPTS` (5) wrong guesses, then it is deleted; the
  right code is refused afterwards. There is **no address lock**: an
  attacker's guesses never block the owner, who requests a new code. A new
  code replaces the previous one and starts a new budget.
- Sending is limited per address: one code every 60 s, 5 per hour, 10 per 24
  hours (fixed windows from the first request), on keys derived from an HMAC
  of the address. Responses do not depend on whether an account exists.
  Together these bound guessing at 50 guesses per address per day.
- Budget checks, guess counting and send quotas each run as one Redis Lua
  script, so concurrent requests cannot exceed them (review finding H1).
- A code is stored only after the provider accepted it; a delivery failure
  returns `503 email_unavailable`, keeps any previous code valid, releases
  the cooldown and still counts towards the quotas. Redis unavailable:
  `503 otp_unavailable`, nothing sent.
- Per-IP rate limits are unchanged (request 3/min, verify and register
  5/min).

### Unverified accounts (decision, 2026-12-05)

- Packly has no real legacy users: every account created before Phase 1 was
  a development test account.
- Accounts whose `email_verified_at` is empty can never sign in (`403
  email_not_verified`, enforced in `IdentityService.login` for every caller)
  and cannot refresh a session (the session is revoked, `401`). Fail-closed,
  with no exception for test accounts.
- There is no re-verification flow, and none is planned. Only
  `/v1/auth/register`, which consumes a code sent to the address, marks an
  email verified. Changing a user's email clears the verification.

### Schema change (`5f1c2a9e7d40`)

- `users.phone` becomes nullable (still unique); `users.email_verified_at`
  (timestamptz, nullable) is added; unique index `ix_users_lower_email` on
  `lower(email)`. New addresses must be ASCII, so Python's and PostgreSQL's
  `lower()` agree.
- Upgrade refuses, before any change, if a stored email has leading or
  trailing whitespace or if two users share an email case-insensitively
  (counts only, never an address). Existing users are never marked
  verified. No user is deleted, merged or modified; IDs and memberships are
  untouched; no phone number is invented.
- Downgrade refuses, before any change, if any user has no phone or any user
  has a verified email (dropping `email_verified_at` would leave them unable
  to sign in after a later upgrade). In practice, downgrade is possible only
  before the first registration.
- These checks are skipped in offline (`--sql`) mode, where there is no data
  to inspect.

### Verification (2026-12-05, local, after the fix pass)

- Ruff, format and mypy (CI commands, `src/` and `tests/`, 56 files) clean;
  Ruff check and format clean on the new migration.
- Test DB only (`packly_test`, via `scripts/migrate_test_db.py`): `upgrade
  head`, `downgrade base`, `upgrade head`, `check` (no new upgrade
  operations), `current` = `5f1c2a9e7d40 (head)`. The development and
  production databases were not touched.
- Full suite: **487 passed**. DB-free selection with `-W error`: 288 passed.
  The OTP, router and migration test files passed three further consecutive
  runs (72 each). Afterwards the test Redis held no `otp*` keys and the test
  `users` and `sessions` tables were empty.
- H1 regression test: under injected per-command latency, the previous
  implementation accepted the right code after 30 concurrent wrong guesses;
  the new one refuses it.
- Covered by tests: identical responses for known and unknown addresses
  (success, limits, provider failure); expiry; single use, including
  concurrent use; attempt budget, including concurrent guesses; the right
  code refused after 5 wrong guesses; a new code invalidates the old one and
  resets the budget; an attacker's guesses never block the owner; cooldown,
  5/hour and 10/day under concurrent requests; provider non-2xx, network
  failure and total timeout; Redis unavailable on request, verify and
  register, and a store failure after delivery; no code, API key or address
  in logs (with the real Resend client on a mock transport); ASCII-only
  addresses; case-insensitive lookup and duplicates; concurrent registration;
  unverified accounts refused at sign-in and at refresh; email change clears
  verification; organization selection and 403 for a foreign organization;
  refresh rotation and reuse detection; tests forced onto the console
  provider; the migration's own `upgrade()`/`downgrade()` refusing blocking
  data with the schema and rows left unchanged (rolled back).

### GitHub Actions verification (2026-12-04)

- PR run `47439490504` (event `pull_request`, commit `90a057c`, attempt 1):
  conclusion **success**.
  https://github.com/Ahmed-Salem10/Packly/actions/runs/47439490504
- Post-merge run `47439808027` (event `push` to `main`, merge commit
  `458669b`, attempt 1): conclusion **success**.
  https://github.com/Ahmed-Salem10/Packly/actions/runs/47439808027
- In both runs the job "Code Quality & Tests" succeeded with every step
  successful: install dependencies, Ruff lint, Ruff format, Mypy, migration
  `upgrade head`, `downgrade base`, `upgrade head`, `check` (drift), and
  pytest. Both runs have 0 check-run annotations.
- Evidence: run, job and step conclusions from the GitHub API. The job logs
  were not read (downloading them requires an authenticated account), so the
  CI test count was not observed; the suite has no skip or xfail markers and
  CI runs `pytest -q` without filters, so a successful pytest step means every
  collected test passed (487 locally at `90a057c`).
- GitHub Actions does not use Resend: CI runs with the console email provider
  and fake senders, so it does not verify real delivery.

### Needs real Resend credentials (not verified)

- Delivery through the real Resend API.
- Sender-domain verification (SPF/DKIM) for the `EMAIL_FROM` domain.
- Resend's actual error responses and latency.
- Behaviour of the 5 s total timeout against the real service.

### Remaining issues

- **Accepted risk (decision 2026-12-05): sign-in code quota exhaustion.**
  The per-address limits (1 code per 60 s, 5 per hour, 10 per 24 hours) apply
  to everyone who requests a code for that address. Anyone can therefore use
  up the quota for someone else's address and block that person's sign-in
  until the window ends: up to 1 hour for the hourly limit, up to 24 hours
  for the daily one. Failed deliveries also count towards the quota, and the
  windows are fixed (from the first request), not sliding. The limits stay
  unchanged for Phase 1; no CAPTCHA or per-IP quota is added.
- Access tokens are stateless: one already issued to an account that becomes
  unverified stays valid until it expires (at most 15 minutes); only refresh
  is blocked.
- Concurrent sign-in through the HTTP layer is not tested (the test database
  session cannot be shared by concurrent requests); the guarantees are
  tested at the Redis level.

### Open decisions

- Removing the phone OTP endpoints is a breaking API change for any client.
- The sender address and domain to verify in Resend.

## Phase 2 — Organizations, members and frontend foundation (in progress)

Authoritative documents: `docs/phase-2/phase-2-plan.md` (approved plan and
supersessions) and `docs/phase-2/step-2.1-auth-csrf-design.md` (Revision 4,
decisions D1–D27 approved 2026-12-05). Not production-ready; **Phase 2 is
not complete** until Steps 2.6, 2.7 and 2.8 are merged and verified.

Delivery on GitHub (status as of 2026-12-06):

| Steps | PR | Head verified by CI | Merge commit |
|---|---|---|---|
| 2.0–2.4 | #5 | `952c756`, run `47578464799` (success) | `c171bcc` (post-merge `main` run `47580243278`, success) |
| BT10 hotfix | #6 | `2bd116f` | `498907d` (post-merge `main` run `47668932493`, success) |
| 2.5 | #7 | `d5534ea`, run `47699200808` (backend, frontend, browser: success; first run `47695374212` failed, see Step 2.5) | `4f45f9f` |
| 2.6 | — | in progress on `feat/phase-2.6-invitations` (below) | — |
| 2.7, 2.8 | — | not started | — |

Statements below written before these merges ("not committed", "not run on
GitHub Actions") describe the state at the time; this table supersedes them.

### Step 2.1 — Authentication core, sessions and CSRF (2026-12-05)

**Scope.** Sessions plus a refresh-token chain; per-request `sid` check;
refresh cookie `__Host-packly_rt`; `AuthCsrfMiddleware`; rotation with
idempotent 30 s recovery (successor sealed with HKDF-SHA256 + AES-256-GCM,
`cryptography` 51.0.1); refresh limits 10/min per token hash and 120/min per
IP (one atomic Lua script); logout (used token too), logout everywhere,
`IdentityService.change_email` revoking all sessions; `/me` from the
database; `StaffAccess` and `OrgAccess`; org/role claims, `require_role` and
OTP `organization_id` removed; 503/500 error classification; OpenAPI snapshot
with drift test; session cleanup command.

**Files.**
- Added: `src/packly/core/{recovery_crypto,csrf,auth_ratelimit,db_errors}.py`,
  `src/packly/modules/identity/{sessions,cookies}.py`,
  `migrations/versions/7a3e9c1b5d20_sessions_and_refresh_tokens.py`,
  `scripts/cleanup_sessions.py`, `openapi.json`, tests
  `tests/identity/{auth_helpers,test_sessions,test_sessions_concurrency,test_recovery_crypto,test_access_layers,test_auth_faults,test_auth_logging}.py`,
  `tests/{test_csrf,test_auth_ratelimit,test_openapi,test_sessions_migration}.py`.
- Modified: `core/config.py`, `core/security.py`, `main.py`,
  `identity/{models,repository,service,router,schemas,deps}.py`,
  `catalog/{deps,router}.py`, `pyproject.toml`, `uv.lock`, `.env.example`,
  `README.md`, tests (`__init__`, `conftest`, `test_config`, identity tests,
  characterization tests and register).
- Deleted: `tests/identity/test_auth.py` (every case re-expressed; register).

**Migration `7a3e9c1b5d20`** (on `5f1c2a9e7d40`): upgrade revokes all
existing sessions (`migration`), reshapes `sessions`, creates
`refresh_tokens` (partial unique index: one unused token per session; unique
`parent_id`; recovery CHECKs). Downgrade deletes all session data (D12).
Test database: `upgrade head`, `downgrade base`, `upgrade head`, `check` all
succeeded ("No new upgrade operations detected"); rolled-back
upgrade/downgrade tests pass. The development database was **not** migrated.

**Tests run (local, test database and test Redis only).**
- `ruff check src tests`: pass. `ruff format --check`: 76 files formatted.
  `mypy src/packly tests`: no issues (75 files).
- `pytest -q`: **876 passed** (full suite, 91.9 s). One earlier full run
  had a single failure in the unchanged
  `test_otp.py::test_right_code_after_max_concurrent_wrong_guesses_is_rejected`;
  it did not recur in 3 isolated runs, 2 identity-plus-rate-limit runs and
  the next full run. Recorded as an intermittent test, not investigated
  further.
- Coverage of design tests: T1–T32 implemented except as noted below.

**Known limitations / not done in 2.1.**
- Browser tests BT0–BT12 (cross-tab, Origin behaviour per engine) belong to
  Step 2.2; cross-tab safety is not claimed until they pass.
- The concurrency tests show interleavings with gated commits; they do not
  prove absence of every race.
- Under more than the Redis client's connection-pool size of simultaneous
  refreshes, the limiter fails with 503 (cookie kept), not 429.
- Cleanup command exists but is not scheduled (needs hosting).
- An earlier interrupted run of the real-commit tests left 5 test users in the
  **test** database; they were identified by their test-only marker and
  deleted (no other data touched).
- Developers must add `AUTH_ALLOWED_ORIGINS` and `AUTH_COOKIE_SECURE` to their
  own `.env` (template lines in `.env.example`); the app refuses to start
  without them outside `APP_ENV=test`. The running development container is
  on an older image and is unaffected until rebuilt.

**Acceptance:** met for the backend criteria of Step 2.1 (all listed gates
pass); the browser criteria are Step 2.2's.

### Step 2.2 — Frontend foundation and browser tests (2026-12-05)

**Scope.** `frontend/` (React 19, TypeScript strict, Vite 8, Tailwind 4,
Radix with RTL direction, React Router 8, TanStack Query 5, react-hook-form +
zod 4, openapi-typescript types with a drift check). Arabic RTL, self-hosted
Cairo and IBM Plex Mono, authored SVG icons, visible focus rings, reduced
motion respected. Screens: sign-in (email → code), registration (same code;
name and optional Egyptian mobile), app shell (sidebar on the right, header,
user menu, mobile drawer), home (memberships from `/v1/me`, empty state),
not found, checking-session and service-unavailable screens, and the
session-expired sign-in dialog over the current page. Real API only; no mock
backend.

Session client (`src/auth/session.ts`) implements design section 8: access
token only in memory; refresh via the cookie with `mode: "cors"` and
`X-Packly-CSRF: 1`; single flight per tab; Web Lock `packly-auth-refresh`
with a 30 s wait timeout, otherwise the 8.4 fallback; one retry after 2 s for
a lost response only; 429/5xx never sign out; cross-tab signals `{type, at}`
over `BroadcastChannel`, else `storage` events. An explicit logout lands on
`/login`; a session that ended elsewhere opens the sign-in dialog and keeps
the page (if another account signs in there, the cache is cleared and the app
returns home).

Backend support (O8 and D27): `EMAIL_PROVIDER=outbox` writes each code to
`<EMAIL_OUTBOX_DIR>/<sha256(email)>.code`; settings accept it **only** with
`APP_ENV=test`, and `get_email_sender()` refuses it otherwise as well.
`packly/scripts/e2e_server.py` runs the test guard, then derives
`packly_e2e` (same test PostgreSQL server) and Redis db 14 (same test Redis)
and never prints settings; `prepare` creates the database if missing and
upgrades it, `reset` migrated it down and up (**replaced in Step 2.4**: a
downgrade is refused once data exists, so `prepare` now drops and recreates
exactly `packly_e2e` under guards; see Step 2.4), `serve` runs uvicorn with
the outbox sender, the secure cookie and the IP rate limiters switched off.

**Files.**
- Added: `frontend/**` (app, unit tests, `e2e/` specs and helpers,
  `prepare.mjs`, `attacker-server.mjs`, Playwright config, README,
  `package-lock.json`), `packly/scripts/e2e_server.py`.
- Modified: `packly/src/packly/core/config.py`,
  `packly/src/packly/modules/identity/email_sender.py`,
  `packly/tests/test_config.py`, `packly/tests/identity/test_email_sender.py`,
  `packly/README.md`, `.github/workflows/ci.yml` (jobs `frontend` and `e2e`).

**Environment.** Database `packly_e2e` created inside the existing test
PostgreSQL server (127.0.0.1:5434); Redis db 14 on the test Redis. No other
database or container created, changed or dropped. Playwright browsers
(Chromium, Firefox, WebKit) downloaded once. Self-signed certificate in
`frontend/e2e/.run/` (ignored).

**Tests run (local).**
- Frontend: `tsc -b` clean; `eslint --max-warnings=0` clean (app and e2e);
  `vitest`: **35 passed**; `vite build` succeeds; `api:check` matches
  `packly/openapi.json`.
- Backend focused: `tests/test_config.py` and
  `tests/identity/test_email_sender.py`: **241 passed**; ruff check and
  format, mypy clean on the changed files. (Full backend suite: at the Step
  2.3 checkpoint.)
- Browser tests, 18 per engine (BT0–BT12, with BT3 and BT4 in one test, plus
  6 app flows: redirect with `next`, registration with wrong code and phone
  validation, sign out and back in with Arabic digits and the Back button
  after logout, logout everywhere, expired-session dialog, mobile drawer;
  axe on login, code step, home and mobile drawer):
  - Chromium: 18/18 in one full run. BT0 and BT3/BT4 were changed afterwards
    (see below) and rerun: 2/2.
  - Firefox: 18/18 in one full run.
  - WebKit: 17/18 in one full run; BT3/BT4 passed after the change below
    (1/1).
  - After the deterministic-logout fix and the Back-button addition: both
    sign-out tests 6/6 and BT8, BT11 and the expired-session test 9/9 in all
    three engines.
  - Earlier failing runs, all fixed in the tests or the app, never by
    relaxing a check: tests not waiting for the backend's 60 s per-address
    code cooldown (the page correctly showed the Arabic 429 message); a
    role query blocked by the modal's `aria-hidden`; a logout redirect race
    (app fixed). One Firefox run had a single "connection refused" on
    navigation that did not recur in the next full Firefox run (not
    explained).

**Browser findings (recorded per engine).**
- **BT2 (Chromium):** a same-origin `fetch` in `"same-origin"` mode under
  `referrerPolicy: "no-referrer"` is sent with the **real** `Origin`, not
  `null` as the Fetch Standard reading in design 6.5 expected, so the guard
  accepts it (200). This is safe: the guard accepts only the exact allowed
  app origin, and the app always uses `"cors"` mode. BT2 now records the
  outcome per engine and asserts that the only outcomes are a refusal
  (`csrf_rejected`) or acceptance with the genuine origin.
- **WebKit on Windows (Playwright's port, not Safari):** its cookie store
  does not keep `SameSite`. The server sends `SameSite=strict` (BT0 now
  asserts the `Set-Cookie` attributes in every engine), but the stored cookie
  reports `None`, and in BT3 the cross-site form post **carried** the cookie.
  The guard still refused that request (`csrf_rejected`), the cookie did not
  rotate and the session was unchanged (asserted in every engine). Only the
  two SameSite-store assertions are skipped for WebKit on Windows, with an
  annotation; the CI e2e job (Linux WebKit) enforces them.
- Firefox and Chromium: all cookie and SameSite assertions enforced.

**Known limitations.**
- JavaScript bundle 587.6 kB (185.3 kB gzip): Vite warns above 500 kB. No
  route-level code splitting yet; revisit in Step 2.8.
- axe: the tests fail on serious and critical violations (WCAG 2.0/2.1 A and
  AA rules); moderate and minor findings are not asserted yet.
- The e2e backend runs with the IP rate limiters off (many sign-ins from
  127.0.0.1); the limits themselves are covered by pytest.
- The CI `e2e` job is written but has not run on GitHub yet.
- BT9 simulates a closed or reloaded tab by withholding the real server
  response from the browser (route interception) after the server rotated;
  BT12 aborts the response delivery the same way.
- Not done in 2.2 (plan): organization screens (2.4), members (2.5),
  invitations, account and staff screens (later steps); the code screen has
  no resend countdown (the 429 message gives the wait time).

**Acceptance:** met. Frontend CI checks pass locally, BT0–BT12 pass in
Chromium, Firefox and WebKit (with the Windows-WebKit exceptions above),
E9 and the sign-in and registration part of E1 pass against the real
backend, and axe reports no serious or critical violations.

### Step 2.3 — Migration, audit trail and limit infrastructure (2026-12-05)

**Scope.** Plan 3.1 migration `8c4f2d6e9a71` (on `7a3e9c1b5d20`):
organization names no longer unique (Q2); `address` optional (Q12); CHECK
on `organizations.type` and `memberships.role`; database default `false` for
`verified`; partial unique index allowing one `staff` organization; new
`organization_invitations` (constraints and indexes of plan 3.1; endpoints in
2.6); new append-only `audit_events` (no foreign keys; CHECKs on actor type,
actor consistency, action list and, per action, the exact metadata keys;
trigger rejecting UPDATE, DELETE and TRUNCATE). Refusals with counts only:
upgrade on unknown types/roles or more than one staff organization;
downgrade on organizations without address, duplicate names, or any
invitation or audit event. Audit writer `packly/core/audit.py` (`record()`
adds to the caller's transaction, never commits; identifier-only values, so
no email addresses). Per-user limits `packly/core/user_limits.py`: one Lua
script checks every window and only then counts, so concurrent requests
never exceed a limit and a refused attempt consumes nothing;
`ORGANIZATION_CREATE` = 5 per hour and 20 per day (O4), not tied to
`limiter.enabled`. Service: organization-name pre-check,
`OrganizationAlreadyExistsError` and `get_organization_by_name` removed.
Invitation limits: none needed by the schema (plan values apply in 2.6).

**Files.**
- Added: `migrations/versions/8c4f2d6e9a71_organizations_invitations_audit.py`,
  `src/packly/core/{audit,user_limits}.py`,
  `tests/{test_org_migration,test_audit,test_user_limits}.py`.
- Modified: `identity/{models,service,repository}.py`, `migrations/env.py`,
  characterization tests and register, `tests/identity/{test_service,test_repository}.py`.

**Tests run (local, test database and test Redis only).**
- Focused while building: migration tests 18 passed (after fixing
  doubled constraint names and the offline-mode check); audit and limit
  tests 49 passed; characterization + service + repository 135 passed.
- Acceptance: `ruff check` and `ruff format --check` clean (81 files);
  `mypy` no issues (80 files); test database `downgrade base`,
  `upgrade head`, `check` ("No new upgrade operations detected"); offline
  `upgrade head --sql` generates the new tables; **`pytest -q`: 954 passed**.
- `packly_e2e` is migrated to `8c4f2d6e9a71` by the e2e prepare step. The
  development database was **not** migrated.

**Known limitations.**
- The audit writer is in place, but no endpoint writes events yet
  (organizations in 2.4, members in 2.5).
- A refused or failed organization creation after the limit check still
  counts against the user's budget (documented trade-off; the check runs
  before the database work).
- Audit rows cannot be deleted, including by tests: any test that commits
  audit events for real must not run against a database that will later be
  downgraded. The suite's audit tests run inside the rolled-back transaction.
- The organization request schema still requires `address` (changed in 2.4,
  characterization test kept).

**Acceptance:** met (upgrade, downgrade and refusal tests; drift check clean;
audit trigger and fixed-metadata tests; limit tests including concurrency and
Redis cleanup).

### Step 2.4 — Organizations: backend and screens (2026-12-05/06; merged in PR #5, `c171bcc`)

**Scope implemented.**
- Backend (`identity/organizations_router.py`, service, repository,
  schemas): `POST /v1/organizations` (buyer or factory; name required,
  address optional; the caller becomes owner; audited
  `organization.created`), `GET /v1/organizations` (the caller's
  organizations with role, cursor pagination), `GET /v1/organizations/{id}`
  (members only; organization, role, member count), `PATCH
  /v1/organizations/{id}` (owners only; name and/or address, `address: null`
  clears it; audited with field names only; a no-op update writes nothing).
  Non-members, unknown ids and staff on tenant routes all get the same 404
  (Q3, Q6); member and viewer get 403 on PATCH (Q5). Limits: per-IP 10/minute
  (slowapi) and per-user 5/hour + 20/day (Step 2.3 limiter; 429 with
  `Retry-After`); limit store down → 503 and nothing created. `openapi.json`,
  route inventory and characterization tests updated in the same diff.
  The address column is nullable since the Step 2.3 migration `8c4f2d6e9a71`
  (checked in the real `packly_test` and `packly_e2e` columns); Step 2.4 has
  no migration of its own.
- Frontend: `/` redirects to the last-opened organization (if still a
  member), else the first, else `/welcome`; welcome screen, create form,
  organization home, settings (owners edit, others read-only), organization
  switcher in the header and the mobile drawer, Arabic 429 message.
  `HomePage.tsx` removed (replaced by `HomeRedirect` and `WelcomePage`).
- E2E database lifecycle (Option A, approved 2026-12-05; details below):
  `prepare` drops and recreates exactly `packly_e2e` under guards, so every
  browser run starts from an empty database at head.

**Final verification (local only; nothing is pushed, so none of this has run
on GitHub Actions).** Every command exited 0.
- Backend, from `packly/`:
  - `uv run pytest -q -p no:cacheprovider`: **1032 passed, 2 deselected**
    (the two `e2e_db` tests; `packly_e2e` oid unchanged by the run).
  - `PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_e2e_lifecycle.py`:
    **26 passed** (recreated `packly_e2e`; `packly_test` unchanged).
  - `uv run ruff check src/ tests/` clean; `uv run ruff format --check src/
    tests/` 84 files formatted; `uv run mypy src/packly/ tests/` no issues in
    83 files (CI's scope). `scripts/e2e_server.py`, outside that scope: ruff,
    format and mypy clean.
  - Migrations (TEST database only, `scripts/migrate_test_db.py`): single
    head `8c4f2d6e9a71`; `current` at head; `check` "No new upgrade
    operations detected"; offline `upgrade head --sql` generates the full
    chain (11 tables) without a connection.
  - Coverage in that suite: `test_organizations.py` (CRUD; permission matrix
    for owner, member, viewer, outsider, staff and anonymous; foreign and
    unknown ids answer the same; forged JWT owner claim ignored; role change
    applies to the next request; audit rows with field names only; 422s;
    per-user 429; 503 with the limit store down; per-IP limit; list isolation
    and pagination), `test_audit.py` (append-only trigger, metadata rules),
    `test_user_limits.py`, `test_org_migration.py` (real `upgrade()` and
    `downgrade()` in a rolled-back transaction, including the refusal to
    downgrade over data), characterization and route inventory,
    `test_openapi.py` (committed `openapi.json` equals the live app),
    `test_e2e_lifecycle.py`.
  - Added during verification: `test_per_ip_limit_runs_before_any_work_on_create`.
    Before it, the 10/minute per-IP limit on organization creation had no
    test (the test client disables the IP limiter). It asserts the limit is
    registered at 10/minute on the shared limiter, and that a refusal is 429
    before any work, creates nothing and spends none of the per-user budget.
- Frontend, from `frontend/`: `npm test` (vitest) **51 passed** in 3 files;
  `npm run typecheck`, `npm run lint` (`--max-warnings=0`, also covers
  `e2e/prepare.mjs`), `npm run build` and `npm run api:check` ("API types
  match packly/openapi.json") all pass.
- Browsers, final run (2026-12-06), one project at a time, `workers: 1`,
  `retries: 0`, each after `node e2e/prepare.mjs` recreated `packly_e2e`
  (exit 0 each time): Chromium **23/23** (5.4 min), Firefox **23/23**
  (6.8 min), WebKit **23/23** (8.1 min); 69/69, no crash. Logs in the
  ignored `frontend/e2e/.run/lifecycle-acceptance/`. The later change that
  deselects the `e2e_db` pytest tests does not touch browser setup, so the
  browsers were not rerun.
  - Organization scenarios (`e2e/organizations.spec.ts`), passing in all
    three: registration → welcome → create → organization home (E1), owner
    edits the profile (including clearing the address), switching
    organizations without a new code (E2, address and menu update), sixth
    creation in an hour refused with the Arabic message, non-member opening
    another organization's URL sees not-found and no data. axe (serious and
    critical, WCAG 2.0/2.1 A and AA) on welcome, create form with errors,
    organization home, settings, switcher, mobile drawer and the limit
    message.

**History: failures found during verification and how they were resolved.**
- First full three-browser run (`npm run e2e`, 2026-12-05, 69 tests, 12.4
  min): 42 passed, 7 failed, 20 did not run. Evidence in the ignored
  `frontend/e2e/.run/archive-full24/` (logs, traces, error context).
  - Chromium and Firefox, `app-flows.spec.ts` "sign out, then sign in
    again" and "sign out of every device": expected `/login`, got
    `/login?next=%2Fwelcome`. Cause: the Step 2.2 assertions predate
    `/welcome`. `Protected.tsx` drops `next` only for `/` or after this tab's
    own logout (an in-memory flag). Back after logout loads the earlier
    `/welcome` document afresh, and the other browser in the second test did
    not sign out itself, so keeping `next=/welcome` is the designed
    behaviour (return to where you were; `next` passes `safeNext`). Both
    assertions now pin the exact URL `/login?next=%2Fwelcome`; the no-data
    checks are unchanged.
  - WebKit: the browser worker exited three times with code 3221225794
    (0xC0000142, Windows "DLL initialization failed") at the start of a
    test, so 3 failed and the 20 after them did not run. A process start
    failure in the Windows environment, not a test result. Not reproduced in
    three later WebKit runs (alone, and in two sequential runs). Root cause
    not determined: it happened only after Chromium and Firefox had run in
    the same Playwright process (consistent with Windows desktop-heap or
    handle exhaustion, unconfirmed).
- Lifecycle tests, first draft: the append-only check ran DELETE on an empty
  table, where row triggers do not fire; it now inserts a row inside a
  transaction and rolls back. The guard-refusal test expected the guard's
  message, but the launcher deliberately prints only the exception class
  (D27); the test now asserts that exact line.

**E2E database lifecycle (Option A, approved 2026-12-05).**
- Why: Step 2.1 design §14.7 reset `packly_e2e` by migrating it down and up.
  That stopped working once data existed (the Phase 1 migration and the
  append-only audit trail refuse to downgrade over data); an interim version
  only created the database if missing and let test data accumulate. Option
  A replaces both. Recorded as a supersession row in
  `docs/phase-2/phase-2-plan.md`; the Step 2.1 design document is unchanged.
- How (`packly/scripts/e2e_server.py prepare`, called by
  `frontend/e2e/prepare.mjs`), each guard failing closed with exit status 3:
  1. the test guard validates the TEST targets (`APP_ENV`, local host,
     explicit port, name ending in `_test`, not the development server);
  2. the target is derived from the validated test URL by changing only the
     name, and must be exactly `packly_e2e` (constant; no input, no pattern,
     never the test database);
  3. DROP and CREATE run over an AUTOCOMMIT connection to the validated
     `*_test` database (the maintenance connection), never to the target;
     that database is only connected to;
  4. if `pg_stat_activity` shows any other session on `packly_e2e`, it
     refuses and changes nothing. No session is terminated, `WITH (FORCE)` is
     never used, and if a session connects between the check and the DROP,
     PostgreSQL's own refusal (SQLSTATE 55006) is reported the same way;
  5. `DROP DATABASE IF EXISTS "packly_e2e"`, `CREATE DATABASE "packly_e2e"`,
     Alembic `upgrade head` with the expected-URL check of
     `migrations/env.py`. Only `host:port/db` is printed.
  `prepare.mjs` exits with the launcher's status (no Node stack trace), so
  `npm run e2e` stops before Playwright starts.
- Redis db 14 is **not** cleared and `prepare` issues no Redis command: it
  holds only expiring keys (all with a TTL of at most 24 h: OTP send counters
  keyed by per-email hashes, organization-creation budgets keyed by user
  id). Every run uses fresh addresses and, after the recreate, fresh user
  ids, so old keys cannot affect a run. The test Redis reports no FLUSHDB or
  FLUSHALL ever issued.
- Tests (`packly/tests/test_e2e_lifecycle.py`, 26):
  - 24 run in every `pytest`: target derivation (exactly `packly_e2e`, never
    the test database; refuses sources that are not `*_test`); the recreate
    refuses 11 other names (including `packly_test`, the guard's own
    database, patterns, case and whitespace variants) and 3 bad maintenance
    connections before any engine is created (engine trap); the real command
    refuses 5 unsafe guard configurations before any I/O (fabricated
    targets), printing only the exception class.
  - 2 are marked `e2e_db` because they drop and recreate `packly_e2e`: a
    connected session makes both the function and the real command refuse
    (same oid, holder's session survives); two consecutive real preparations
    each give an empty database at head (every public table counted), the
    second with a new oid after a user, organization, membership, session and
    audit event were written; the audit UPDATE, DELETE and TRUNCATE refusals
    exist in the new database; `packly_test` keeps the same oid, revision and
    row counts.
  - Ordinary runs cannot destroy `packly_e2e`: `tests/conftest.py` deselects
    `e2e_db` tests (deselected, not skipped) unless
    `PACKLY_RUN_E2E_DB_TESTS=1` is set, and the destructive helper itself
    fails the test without that variable, even under `--noconftest`
    (checked: 2 failed with the opt-in message, oid unchanged). CI runs them
    in their own step after the main suite
    (`.github/workflows/ci.yml`, step 12), on its disposable service
    database. With the opt-in set while an e2e backend is connected, the
    refusal test fails on purpose.
- Real verification through `node e2e/prepare.mjs` (2026-12-06):
  1. `packly_test` fingerprint taken (oid 16384, head `8c4f2d6e9a71`, all
     10 tables 0 rows).
  2. Preparation #1: exit 0, `packly_e2e` oid 27404 → 27979, head, every
     table 0 rows.
  3. Data through the real API (`organizations.spec.ts`, Chromium, 5/5): 6
     users, 10 organizations, 10 memberships, 6 sessions, 21 refresh tokens,
     11 audit events.
  4. With a `psql` session connected to `packly_e2e`: `prepare.mjs` refused
     ("2 other session(s) connected to packly_e2e; refusing"), status 3; oid
     and all rows unchanged; the other session was not terminated.
  5. Preparation #2: exit 0, oid 27979 → 28554, head, every table 0 rows;
     triggers `audit_events_no_update_delete` and `audit_events_no_truncate`
     present.
  6. `packly_test` fingerprint identical to step 1 (and again after the
     final opt-in lifecycle run).

**Migration checks not performed.** The destructive round trip
(`downgrade base`, `upgrade head`) empties the test database and was not
run, by instruction. It does not apply to Step 2.4, which has no migration;
it was run locally for `8c4f2d6e9a71` in Step 2.3. CI runs it on its
disposable service database; it has not run on GitHub for any Phase 2
commit.

**Files.**
- Added: `packly/src/packly/modules/identity/organizations_router.py`,
  `packly/tests/test_organizations.py`, `packly/tests/test_e2e_lifecycle.py`,
  `frontend/e2e/organizations.spec.ts`,
  `frontend/src/features/organizations/{labels,queries}.ts`,
  `frontend/src/pages/organizations/*` (welcome, create, home redirect, org
  layout, home, settings, unit tests).
- Modified: backend `main.py`, `core/user_limits.py`,
  `identity/{repository,schemas,service}.py`, `openapi.json`,
  `scripts/e2e_server.py`, `tests/conftest.py`, characterization tests and
  README, `tests/identity/test_service.py`, `tests/test_user_limits.py`;
  frontend `api/{http.ts,schema.d.ts}`, `app/{AppShell.tsx,nav.ts,router.tsx}`,
  `components/{icons,ui}.tsx`, `lib/messages.ts`, `test/setup.ts`,
  `e2e/{app-flows.spec.ts,helpers.ts,prepare.mjs}`; `.github/workflows/ci.yml`
  (one step); `README.md`, `frontend/README.md`, `packly/README.md`,
  `PROGRESS.md`, `docs/phase-2/phase-2-plan.md` (one supersession row only).
- Deleted: `frontend/src/pages/HomePage.tsx`.

**Known limitations.**
- ~~Nothing from Phase 2 has run on GitHub Actions, including the new CI
  step.~~ Superseded: PR #5 run `47578464799` (success).
- WebKit DLL-initialization crash on Windows: not reproduced, cause unknown;
  a long combined three-browser run on this machine may hit it again.
- Windows WebKit still skips the two SameSite-store assertions (Step 2.2
  exception, annotated); Linux WebKit in CI would enforce them but has not
  run.
- JavaScript bundle 606.61 kB (189.32 kB gzip; 587.6 kB at Step 2.2), above
  Vite's 500 kB warning; no route-level code splitting (Step 2.8).
- axe asserts serious and critical violations only.
- The e2e backend runs with the IP limiters off; the per-IP limit is
  covered by pytest only, and that test replaces slowapi's storage check
  (as the auth tests do) rather than hitting Redis.
- A refused or failed creation after the per-user check still counts
  against the budget (Step 2.3 trade-off).
- The `e2e_db` lifecycle tests need the explicit opt-in locally; an ordinary
  `pytest` run does not exercise the real drop and recreate.
- `ruff check .` on the whole `packly/` folder (outside CI's scope) reports
  18 findings and 4 unformatted files in `migrations/env.py` and two applied
  migrations; these predate Phase 2 and were not touched (applied migrations
  are never edited).
- Staff get 404 on the tenant organization routes (permission matrix, Q6);
  no staff read access to organizations exists in Step 2.4.

**Acceptance:** met locally for backend, frontend, all three browsers and the
approved e2e database lifecycle. Open: no GitHub Actions run; the
destructive migration round trip not run (not applicable to this step); the
earlier WebKit crash unexplained.

### Hotfix — refresh race BT10 (`refresh_superseded`, 2026-12-06)

**Problem.** BT10 (WebKit, no Web Locks) failed intermittently: a refresh
carrying `T0` reached the server after other tabs had rotated `T0 → T1 → T2`.
`T1` was already used, so the server treated `T0` as confirmed reuse and
revoked a legitimate session (log: `auth.refresh_reuse`,
`reuse_successor_used`). Network delivery and cross-tab storage visibility
cannot be bounded on the client, so the fix is on the server (approved
Approach B4, decision D28; Step 2.1 design Revision 5, section 7.5).

**Change.**
- Backend: a used token whose successor is also used is answered **409
  `refresh_superseded`** while `now < T.used_at + window` (the configured
  recovery window, 5–30 s, default 30 s). Nothing is issued, no row is
  written (the transaction is rolled back), the session is not revoked, no
  `Set-Cookie` is sent, `Cache-Control: no-store`; event
  `auth.refresh_superseded` without identifiers. After the window: confirmed
  reuse and revocation, as before. Unknown token, ended/revoked/expired
  session, unverified email, tampered recovery data, missing successor and an
  unused successor whose window has closed keep their existing outcomes.
- Frontend: 409 `refresh_superseded` is retried at most twice (250 ms apart)
  inside the same coordination; each retry is a new request with the
  browser's current cookie; exhaustion is `transient`, never a sign-out.
- No migration. OpenAPI and generated types updated.

**Accepted trade-off.** If an attacker holding a copy of a token rotates the
chain at least twice before the victim's next refresh, reuse detection is
delayed by at most the configured window (30 s by default) in that
consumed-successor case. A 409 also tells the holder of an old token that the
session was refreshed within the window. This is not absolute replay
prevention. Delays longer than the window still end the session (fail
closed); the out-of-order replay case of design 8.4 is unchanged.

**Verification (local, Windows; hotfix worktree based on `c171bcc`).**
- Backend: 1051 passed, 2 deselected; e2e lifecycle (CI step 12) 24 passed;
  ruff, format, mypy clean; migration upgrade/downgrade/upgrade round trip
  and `alembic check` ("No new upgrade operations detected").
- New/changed backend tests: `tests/identity/test_refresh_superseded.py`
  (15), three interleavings in `test_sessions_concurrency.py`, one rate-limit
  test; two existing tests updated to the new rule (the reuse assertion moved
  past the window, not removed). Against the old implementation 13 of the
  new behaviour tests fail; the invariant guards pass on both.
- Frontend: 60 unit tests (9 new; 6 fail against the old `session.ts`),
  typecheck, lint, build, `api:check`.
- Browser: new BT10b fails in all three engines against the old code and
  passes with the fix; BT10 + BT10b in WebKit with `--repeat-each=20`: 40
  passed; full suite 72 passed (Chromium, Firefox, WebKit; 21.2 min).

**Delivery.** Commit `2bd116f`, merged through PR #6 (merge commit
`498907d`, 2026-12-06). GitHub Actions passed on the PR (run
`47665016084`) and on `main` after the merge (run `47668932493`): backend
1051 passed, e2e lifecycle 26 passed, frontend 60 passed, browsers 72
passed in each run.

### Step 2.5 — Member management (2026-12-06; merged in PR #7, `4f45f9f`)

Design: `docs/phase-2/design/phase-2.5-member-management.md`, Revision 4,
U1–U12 and the deliberate deadlock-classification test approved 2026-12-06.
Branch `feat/phase-2.5-member-management`, started at `c171bcc`; on
2026-12-06 fast-forwarded to `main` at `498907d` (which contains the BT10
hotfix above) with the Phase 2.5 changes kept uncommitted on top. No
migration.

**Scope implemented (increments 2.5.1–2.5.8).**
- Backend (`identity/members_router.py`, service, repository, schemas,
  `core/ratelimit.py`):
  - `GET /v1/organizations/{id}/members`: any member; `user {id, name,
    email}`, `role`, `joined_at`, never the phone; cursor pagination, oldest
    membership first, limit 1–100 (default 50).
  - `PATCH …/members/{user_id}`: owners; same role is a 200 no-op without an
    event (U5); demoting the last owner is 409 `last_owner`.
  - `DELETE …/members/{user_id}`: owners remove anyone; any member removes
    themself (leave); the last owner cannot leave (409 `last_owner`, U10);
    204.
  - `POST …/ownership-transfers`: owners; `{target_user_id, previous_owner:
    keep_owner|member|viewer}`; the 8.4 table (co-owner + `keep_owner` → 409
    `already_owner`; co-owner + `member`/`viewer` → the caller steps down;
    self → 409 `self_transfer`); 200 with both members (U4).
  - Non-members, unknown organizations and the staff organization: 404
    `not_found`; role too low: 403 `forbidden`; unknown target: 404
    `member_not_found`. Staff member management is Step 2.7, through the
    same paths and `StaffAccess` (U8; plan supersession row added).
  - Every mutation is one transaction: organization `FOR UPDATE` first,
    then the caller and the target re-read as columns under the lock; Core
    writes with `RETURNING`; one audit event per change (`membership.
    role_changed`, `membership.removed`, `membership.left`,
    `ownership.transferred`; target = the user, U11).
  - Per-IP flood limit 30/minute shared by the three mutations, as the first
    route dependency (U7): 429 `rate_limited` with `Retry-After` in the
    standard error body; limit store down → 503.
- Test-only seeding (U1): `scripts/e2e_server.py seed-membership`, refusing
  anything but `packly_e2e` at head, a buyer/factory organization with an
  owner, and a verified user who is not yet a member.
- Frontend: `/o/:orgId/members` (nav item "الأعضاء"): table from `md` up,
  cards below; owner row menu (change role / change my role, transfer to,
  remove); leave for everyone; transfer dialog (caller excluded, co-owners
  included, nothing preselected, both choices required, only "أبقى مالكاً"
  disabled for a co-owner, with the hint and exact summaries);
  `ConfirmDialog` (no dismissal while pending, focus on cancel for
  destructive actions, focus returned, errors as alerts); loading, empty,
  error-with-retry states; Arabic messages for the four new codes; cache
  invalidation per design 12.4. Leaving refetches `/v1/me` before going to
  `/`, so `/` cannot send the user back into the organization they left
  (a bug found by the browser test, fixed with a unit regression test).
- CI: step 12 also runs `tests/test_e2e_seed.py`; new step 13 runs the
  member concurrency suite on `packly_e2e`.

**C5a finding (mutation check, design 15.4).** The throwaway mutation
replaced the service's actor re-check under the lock with "the actor is an
owner" (stale authorization). Under it, C1, C2, C5a and C7 fail; C5a is the
decisive one: sole owner A sends two stepping-down transfers (to C and D);
the second one, after A became a member, still succeeds: outcome (200, 200)
with owners {C, D}. In the unmodified service the second request re-reads A
under the lock, finds a member, and gets 403 (C5a passes). So the bypass
exists only with the mutation; it is exactly what the re-check prevents. The
design predicted "zero owners in C1/C2"; that was wrong (the last-owner
count still keeps one owner, so they fail with 409 instead of 403);
corrected in the design. Before this step, the C5a sequence (an owner who
stepped down after the route check approved the request) was covered only
by the opt-in concurrency suite. Six deterministic regression tests in the
default suite now cover it: `tests/identity/test_members_service.py::
test_a_former_owner_cannot_act_on_a_stale_owner_role[transfer|change_role|
remove]` and `tests/test_members.py::test_owner_who_stepped_down_after_the_
route_check_is_refused[…]` (the latter commits the step-down after
`OrgAccess` approved and before the service's lock). All six pass on the
unmodified code and fail under the mutation (6 failed, 112 deselected).
With the mutation, the whole default suite has 21 failures (15 of them
existing tests).

**Final verification (local only; nothing pushed for this step, so none of
it has run on GitHub Actions).**
- Backend, from `packly/`:
  - `uv run pytest -q -p no:cacheprovider`: **1197 passed, 18 deselected**.
  - `PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_e2e_lifecycle.py
    tests/test_e2e_seed.py` (CI step 12): **44 passed**.
  - `PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q
    tests/test_members_concurrency.py` (CI step 13): **12 passed**; with the
    mutation: **4 failed (C1, C2, C5a, C7), 8 passed**.
  - Ruff, `ruff format --check` (90 files) and mypy (89 files) clean;
    `scripts/e2e_server.py` ruff and format clean; `scripts/
    migrate_test_db.py check`: "No new upgrade operations detected";
    `current`: `8c4f2d6e9a71 (head)`.
- Frontend: `npm test` **92 passed** (5 files); typecheck, lint, build and
  `api:check` ("API types match packly/openapi.json") passed. Bundle
  624.64 kB (193.76 kB gzip).
- Browser (`npm run e2e`, all specs, three projects, 25.5 min): **92
  passed, 1 failed**. Chromium 31/31, Firefox 31/31, WebKit 30/31; the 8
  new member tests (E4–E7, step down, leave, stale page, mobile 390×844)
  passed in all three. The failure is **BT10 in WebKit** (Step 2.1, no Web
  Locks, five tabs reloading at once): one tab ended on sign-in after the
  backend logged `auth.refresh_reuse` (`reuse_successor_used`) and revoked
  the session. Re-run alone 5 times in WebKit: 1 failed, 4 passed, same
  log pattern. The session code (frontend `src/auth`, backend sessions and
  auth router) is unchanged against `HEAD`; BT10 passed in WebKit in every
  earlier recorded run. A pre-existing intermittent race in the Step 2.1
  fallback, outside Step 2.5's scope; not fixed in Step 2.5. It was fixed
  separately by the BT10 hotfix above (PR #6, D28), now part of this
  branch's base; the results above predate that integration.

**Verification after integrating `main` (2026-12-06, local, tree = `498907d`
plus the Phase 2.5 changes; final gate).** The branch was fast-forwarded to
`498907d`; the only overlapping files (`PROGRESS.md`, `packly/openapi.json`,
`frontend/src/api/schema.d.ts`) were merged three-way, keeping both sides.
- Backend: `pytest` **1216 passed, 18 deselected** (1197 + the hotfix's 19);
  CI step 12 **44 passed**; CI step 13 **12 passed**; ruff and `ruff format
  --check` (91 files), mypy (90 files), `scripts/e2e_server.py` lint and
  format clean; `migrate_test_db.py check`: "No new upgrade operations
  detected", `current` `8c4f2d6e9a71 (head)`; OpenAPI drift test passed.
- Frontend: **101 passed** (92 + the hotfix's 9); typecheck, lint, build and
  `api:check` passed. Bundle 625.06 kB (193.84 kB gzip).
- Browser, one project at a time on the same unchanged tree: Chromium
  **32/32** (7.0 min), Firefox **32/32** (10.8 min), WebKit **32/32**
  (11.1 min), including BT10 and BT10b: **96 passed, 0 failed**. A first
  combined three-project run was stopped by the host for low memory (worker
  crashes `0xC0000142`, 67 tests never ran); it is not counted.

**PR #7 CI, first run (run `47695374212`, head `4bc4af8`).** Backend and
frontend jobs passed; the browser job failed 95/96: WebKit, "leave: a seeded
member leaves…", axe `color-contrast` on the leave dialog check. The axe
result in the CI trace named the page's danger button **in its hover state**
(the pointer stayed on it after the click): text `#dc2626` on
`#fef2f2` = 4.41:1, below 4.5:1. A real defect, not flakiness, with a second
case of the same kind found by review: the "remove" menu item when
keyboard-highlighted, `#dc2626` on `#f1f3f9` = 4.35:1. Fix: both states use
`on-error-container` text (`#991b1b`, 7.6:1 and 7.49:1). New unit test
`frontend/src/test/contrast.test.ts` checks state colour pairs against the
tokens in `styles.css` (Vitest now loads only that CSS file, as text).
Verification: frontend **114 passed**, typecheck, lint, build; WebKit
`members.spec.ts` **8/8**; a throwaway WebKit probe that hovers the button and
runs axe failed without the fix (`color-contrast`) and passed with it, then
was deleted. Local WebKit had passed this test 10/10 before the fix (the
hover state depends on where the pointer rests).

**Known limitations.**
- WebKit BT10 intermittent failure (above): addressed by the BT10 hotfix
  (PR #6, now in this branch's base); a refresh delayed beyond the recovery
  window can still end the session (design 7.5).
- Per-IP flood limit: depends on proxy trust (`FORWARDED_ALLOW_IPS`) and is
  shared by every user behind one NAT address; no per-user limit (open
  operational risk R8, by decision). It is off in the browser-test backend
  and covered by pytest (P14 uses the real Redis).
- The flood-limit check is a synchronous Redis call inside the request,
  like slowapi's own decorator (design 13.4).
- Removed members keep their sessions; their next request to the
  organization gets 404 (design).
- The transfer dialog lists only loaded members ("عرض المزيد" in the dialog
  loads more); the sole-owner hint needs every page loaded, otherwise the
  server's 409 message appears.
- Staff organization members cannot be managed until Step 2.7 (404).
- Bundle above Vite's 500 kB warning (no code splitting yet, Step 2.8).
- ~~No GitHub Actions run for any of this, including the new CI step 13.~~
  Superseded: PR #7 run `47699200808` passed every job on `d5534ea`,
  including CI step 13.

### Step 2.6 — Invitations (2026-12-06; merged in PR #8, `ff3c5bd`)

Design: `docs/phase-2/design/phase-2.6-invitations.md` (decisions I1–I8,
derived from the approved plan under the 2026-12-06 Track A authorization).
Branch from `main` at `4f45f9f` (verified: `origin/main` = merge of PR #7,
second parent `d5534ea`).

**Schema verification (no migration).** Checked against a database migrated
to head `8c4f2d6e9a71`, not assumed: every CHECK, FK and index the design
relies on exists (listed in design section 2), including the unique partial
index for one pending invitation per `(organization_id, email)`, and the
audit DB CHECKs already allow the four `invitation.*` actions with
`{invitation_id, role}`. Alembic head unchanged.

**Scope implemented.**
- Backend: `identity/invitation_service.py`, `identity/invitations_router.py`,
  repository and schemas additions, `invitations_flood_limit` (per IP,
  30/minute) and `INVITATION_CREATE` (30/hour per organization). Routes:
  owner `POST`/`GET /v1/organizations/{org_id}/invitations`,
  `DELETE …/{invitation_id}`; invitee `GET /v1/me/invitations`,
  `POST /v1/me/invitations/{invitation_id}/accept|decline`. Every mutation
  locks the organization row first; at most 100 live pending invitations per
  organization; an expired pending row is marked `expired` when re-invited.
- Frontend: owner page `/o/:orgId/invitations` (owners only in the
  navigation), "my invitations" page `/invitations`, a compact list on the
  welcome screen, and a header link whose accessible name carries the count
  ("دعواتي (n)").
- CI: new step 14, `tests/test_invitations_concurrency.py` on `packly_e2e`.
- Direct add removed: `IdentityService.add_member` and `MemberAdd` (no HTTP
  route used them) are deleted, so joining requires accepting an invitation.
  The two Step 2.0 characterization tests for them are inverted in this diff
  and four unit tests are replaced by invitation equivalents (register:
  `packly/tests/characterization/README.md`, "Done in Step 2.6");
  `MembershipAlreadyExistsError`, used only there, is removed.

**Verification (local, Windows, 2026-12-06).**
- Backend: Ruff, format, Mypy clean; full suite **1284 passed** after the
  direct-add removal (earlier **1272 passed** before the
  OpenAPI regeneration (the one failure was the expected schema drift, fixed
  by regenerating `openapi.json`), then `tests/test_invitations.py` **45**,
  `tests/identity/test_invitations_service.py` **11** (lock order: the
  organization row is the first `FOR UPDATE` of all four mutations; states
  match the CHECKs; accept rolled back on audit failure).
- Concurrency (`e2e_db`): **4 passed** (double accept → one membership and one
  event; accept vs cancel → one winner; duplicate creation → one pending row;
  the 100-cap holds), each after proving both requests wait on the
  organization lock.
- Frontend: types match OpenAPI; typecheck, lint, build; unit **131 passed**
  (17 new).
- Browser (targeted, `e2e/invitations.spec.ts`, 2 tests): Chromium **2/2**,
  WebKit **2/2**; Firefox **6/6** (`--repeat-each=3`) after the change below.
- **Firefox page crash, found and worked around.** The first CI run on the
  PR (run 47704749342, head `89d1304`) failed only Firefox E3 with "Page crashed",
  the same symptom as locally (where Firefox's log also showed
  `GraphicsCriticalError: RenderCompositorSWGL failed mapping default
  framebuffer`; the CI log was not checked for it), so it was not a
  local-only problem. Bisecting the page in Firefox: the crash needed an
  element with `aria-labelledby` (the pending-invitations region) together
  with a later interaction (focusing the email field, then an axe scan; or
  accepting an invitation, which changed the "my invitations" region).
  Removing `aria-labelledby`, or replacing it with `aria-label`, stopped it
  in every run; a `div` with `aria-labelledby` still crashed. Both regions
  now use `aria-label` with the same text, so they keep their accessible
  names. The underlying cause (Firefox, Playwright's Firefox build, or axe)
  was not determined; this is a workaround, not a diagnosed browser defect.
  Unit tests now check that all three regions (owner's pending list, the
  invitee's list, the welcome screen's compact list) are regions named with
  their visible heading text. Before the change, E3 failed 6 of 6 local
  Firefox runs; after it, 3 of 3 (plus 3 of 3 of the second test).

**Known limitations.**
- No invitation email (plan 1.5): the invitee must sign in with the invited
  address to see it (an invitation email is an open question for the
  Phase 3 design review, not decided).
- Expired invitations stay `pending` in the table until re-invited (they are
  shown as expired and never accepted); no cleanup job (Phase 3).
- ~~Staff organization: invitation routes answer 404 until Step 2.7 (U8).~~
  Superseded: Step 2.7 opens them to staff owners.

### Step 2.7 — Platform staff (2026-12-07; merged in PR #9, `15a1651`)

**Status: implemented and verified locally; not yet merged.** The PR is
opened only after Step 2.6 (PR #8) merges and this branch is rebased onto
the resulting `main`. Design: `docs/phase-2/design/phase-2.7-staff.md`
(decisions S1–S8, taken under the Track A authorization).

**What it adds.**
- `/v1/admin` (staff only; every response `no-store`):
  - `GET /organizations` (tenant directory, filters, keyset paging; not audited);
  - `GET /organizations/{id}` and `…/members` (each read writes one audit
    event, committed before any data is returned; none on 404);
  - `PUT /organizations/{id}/verification` (staff member and above; one
    event per change, none for the same value; 30/minute per address);
  - `GET /audit-events?organization_id` (keyset paging; `request_id` not exposed).
- Staff grading: staff viewers read the catalog, staff members and owners
  write it (the staff-write characterization is inverted).
- The staff team uses the ordinary member and invitation routes on the
  staff organization (U8); non-staff get 404 there; `PATCH` on the staff
  organization stays 404. `/v1/me.staff` gains `organization_id`.
- `python -m packly.cli.bootstrap_staff --email …`: creates the staff
  organization and its first owner once, audited as a system event; refuses
  unknown/unverified users and a second run. Recovery when no staff owner
  can sign in: `docs/operations/staff-recovery.md` (manual, audited SQL;
  validated on a migrated test database in a rolled-back transaction).
- Frontend: "فريق Packly" navigation section, `/admin/organizations`,
  `/admin/organizations/:id` (verification button for staff member and up);
  staff pages show the not-found page to non-staff (the API decides).
- Test-only `e2e_server.py seed-staff` for E8 (same guards as `seed-membership`).

**Verification (local, Windows; base `89d1304`).**
- Backend: ruff and format (`src/ tests/ scripts/`), mypy clean; full suite
  **1357 passed** (25 `e2e_db` deselected); migrations upgrade → downgrade
  base → upgrade, `alembic check` clean (no new migration); `packly_e2e`
  tests (lifecycle, seed incl. seed-staff, member and invitation
  concurrency) **63 passed**.
- New backend tests: `test_admin_organizations.py` (matrix for staff
  viewer/member/owner, tenant owner and anonymous on all five routes; 404
  for unknown and staff organizations with no event; unrecordable reads
  return nothing; verification events; audit paging), `test_staff_team.py`,
  `test_bootstrap_staff.py`.
- Frontend: OpenAPI types match; typecheck, lint, build; unit **137 passed**.
  Bundle 650.1 kB (200.8 kB gzip); code splitting is a Step 2.8 item.
- Browser (targeted, `e2e/staff.spec.ts`, E8): Chromium **1/1**, Firefox
  **1/1**, WebKit **1/1**. One earlier WebKit run hit the 90 s test timeout
  (three sign-ups); the test now has 150 s like the other multi-user flows,
  and the rerun took 42.6 s.

**Known limitations.**
- The audit trail page shows the latest events only (no filters beyond the
  organization).
- The directory shows member counts, not owners' contact details.

### Step 2.8 — Production hardening (2026-12-07; merged in PR #10, `fc19802`; not deployed)

Design: `docs/phase-2/design/phase-2.8-hardening.md` (Revision 4). Decisions,
review notes, risk table and H1–H10 coverage: `docs/phase-2/step-2.8-decisions.md`.
Operations: `docs/operations/production-datastores.md`. Audit:
`docs/security/dependency-audit.md`.

- **Datastores (H1, H2):** production verifies PostgreSQL and Redis TLS
  (chain and host name, TLS 1.2+, no plain-text fallback, no bypass) on all
  four connection paths: application engine, Alembic, Redis client, rate
  limiter. `DATABASE_SSL_ROOT_CERT` required and checked (absolute, regular
  file, not owned or writable by the app, directory not writable, PEM CA, no
  private key). `REDIS_URL` must be `rediss://` with a password and no query.
- **H3** docs off in production; **H4** actions SHA-pinned + Dependabot;
  **H5** `LLM_KEY` refused; **H7** OTP guard tests; **H8** dependency audit
  workflow (fails on High/Critical, unknown severity = High, infrastructure
  failures exit 2); **H9** image check and Docker TLS tests in CI.
- **H6:** script prepared for the owner (prints one word); result pending.
- **Part B:** staff-route refusal matrix over the inventory, repository
  tenant-scoping inventory, axe + 390 px checks added for register, not
  found, staff and my-invitations screens, route-level code splitting
  (entry 650.1 kB → 605.6 kB).

Local verification (Windows): backend suite green (see the PR for final
counts), Docker TLS integration 8 passed (real pg16 and redis 7), production
image tests 6 passed, `verify-image.ps1` 67/67, dependency gate 69 tests,
frontend unit 140 passed, targeted Chromium e2e 14 passed. POSIX-only
permission tests run in Linux CI. Final CI results: recorded in the PR.

Not production-ready: no hosting, backups, monitoring or secret rotation;
see the risk table.

## Phase 3 — Platform runtime (2026-12-07/08; merged through PR #15, merge commit `d49637a`; not deployed)

Design: `docs/phase-3/`. Every step has tests; the full gate is recorded
below.

| Step | What | Commit |
|---|---|---|
| 3.0 | Runtime foundations: structured logging with redaction, request ids, body size limit, database time limits | `10ec471` |
| 3.1 | PostgreSQL job queue: SKIP LOCKED claims, LISTEN/NOTIFY, leases, heartbeats, reaper, retries, dead jobs, operator CLI (audited) | `58f9f1c` |
| 3.2 | Scheduling (one claim per slot across workers) and retention purges | `025b3c8` |
| review | Adversarial review of 3.0–3.2, findings R1–R10 fixed (`docs/phase-3/review-3.0-3.2.md`) | `3069d05` |
| 3.3 | Metrics (bounded labels, no tenant data) and worker health on an internal listener | `c373a0a` |
| 3.4 | Email delivery: provider abstraction, idempotency keys, delivery records, Svix-signed webhook, suppressions | `225124d` |
| 3.5 | In-app notifications (read/unread, pagination, isolation) and email preferences | `fb6739d` |
| 3.6 | Async per-IP limiter for new routes, per-tenant quotas, provider circuit breaker; existing limits unchanged (`docs/phase-3/step-3.6-decisions.md`) | `d1d3d47` |
| 3.7 | Operation status and cancel API; per-organization running limits; `useOperation` / `OperationStatus` | `bb35d69` |
| files | Private tenant file storage: local-volume backend, content validation, authorized streaming downloads, quotas, lifecycle | `9bea68f` |
| 3.8 | Worker in Compose, shared file volume, worker runbook; the claim loop survives database errors; deferrals use no attempt | `a496888`, `53f53e3` |
| 3.9 | Final review fixes, notifications browser test | `26b12ce` |
| review | Production storage root must be absolute; escaped PDF names; file name in `X-File-Name` (not the URL); exact orphan keys; test-only outbox retry (Windows) | `cb5c7fa`, `d657f9b`, `9033a97` |
| gate | `t9` Docker test supplies `STORAGE_ROOT` like the image | final commit |

### Final gate (2026-12-08, local, Windows; real PostgreSQL and Redis test containers)

| Check | Result |
|---|---|
| ruff check / ruff format --check / mypy | exit 0 / 0 / 0 |
| Migrations: downgrade base, upgrade head (14 revisions), drift check | exit 0; "No new upgrade operations detected" |
| Backend `pytest` | exit 0: 1807 passed, 7 skipped, 39 deselected |
| Frontend typecheck / lint / vitest / build | exit 0 each; OpenAPI and generated types unchanged |
| Browsers (`npm run e2e`, Playwright exit 0) | 108 passed: Chromium 36, Firefox 36, WebKit 36 |
| Docker image build | exit 0 |
| Docker tests (`PACKLY_RUN_DOCKER_TESTS=1`, TLS integration and image) | exit 0: 14 passed |
| Container smoke (API + worker, documented hardening) | both healthy, `/readyz` 200, UID/GID 10001, read-only root, only `/data/files` writable, SIGTERM exit 0 |
| Dependency audit (CI commands, threshold gate) | exit 0: no High or Critical; 30 Moderate/Low in `filelock`, already reviewed, lockfiles unchanged from `main` |

Not run locally: `scripts/verify-image.ps1` (needs PowerShell 7; CI runs it).
An earlier Docker test run failed on `t9` (missing `STORAGE_ROOT`, fixed) and
then hung after its last test; the hang did not recur in a fresh run with
`faulthandler_timeout`, so its cause is unknown.

**Delivery semantics:** at least once. Exactly-once execution is not
claimed; handlers are written to be repeated safely.

**Not done / limits:** no file UI yet (API only); the PDF check reads names
(escaped or not) but not compressed object streams, so it is not a malware scanner; the existing slowapi limits keep their
synchronous Redis path (TD1, bounded by 1 s timeouts); nothing was deployed
and no real provider credentials were used.

## Phase 4 — Factory self-service (Steps 4.0–4.8 done, not merged, branch `feat/phase-4-factory-self-service`)

Base: `main` at `4569ae2` (Phase 3 merge `d49637a` plus the setup-uv bump,
PR #14). Design documents: `docs/phase-4/` (requirements, technical design,
threat model with T-1–T-17, implementation plan with steps 4.0–4.8 and the
4.B scanner benchmark). Product decisions PD-1–PD-25 were approved by the
owner on 2026-12-08 (implementation plan, section 9). Not merged, not
deployed; release is blocked until P1–P8 and the 4.B benchmark pass.
Review: PR #16.

| Step | What | Commit |
|---|---|---|
| 4.0 | Design documents and decision register; controlled vocabulary, legacy archive, staff vocabulary management | `1bab3bd`, `676ec7d` |
| 4.1 | Factory self-service profile; staff catalog security (audit, row locks, link checks, conflict of interest) | `c535f72`, `7286a07` |
| 4.2 | Coded capability columns and legacy mapping (M2); factory capabilities, overview, coded staff fields | `c8a3ae0`, `d32a74d` |
| 4.3 | clamd scanner client, fail-closed production config; upload purpose, scan pipeline, gallery (M3) | `b5abf3c`, `6fcbc16` |
| 4.4 | Verification requests, documents, grants and the grant invariant (M4); transitions T1–T11, locking, legacy switch for buyers only; real-concurrency tests | `4edef44`, `3b859a1`, `1736a79` |
| 4.5 | Notifications, decision email, metrics, reconciliation, runbook (`docs/operations/verification.md`) | `e8f0eaa` |
| 4.6 | Frontend foundations: files, factory, verification and vocabulary features; `react/no-danger` equivalent lint rule | `e940725` |
| ci | `verify-image.ps1` gives its valid production environment the Step 4.3 scanner settings | `c16a3dc` |
| 4.7 | Pages (requirements 12), browser tests J1–J6, isolation, axe, 360 px; `seed-unmapped` (test-only) | `4182f1e` |
| 4.8 | Final gate, adversarial review of T-1–T-17, documentation; browser test of staff-owner mapping with the test-only `seed-staff-owner`; `seed-unmapped` repeatable (unique factory phone); follow-up: guard tests for every seed command, mutation regression tests, staff-decision cache refresh | `018c2f3`, `a178c83` |
| fix | Firefox "Page crashed" in the axe scan of the factory home: the six dashboard sections are named with `aria-label` instead of `aria-labelledby`; unit test of their region names | `f2d73d6` |

**CI failure at Step 4.6 (`e940725`), diagnosed from the job logs:**
- *Production image and TLS integration:* the pytest part passed (14);
  `verify-image.ps1` failed because its "valid" production environment lacked
  `SCANNER_BACKEND`/`CLAMD_HOST`, which production requires since Step 4.3, so
  each container exited on configuration (offline Alembic, `/healthz`, then
  the container inspect). Fixed in `c16a3dc`; `verify-image.ps1` passed
  locally against a fresh image and the CI job passed after the push.
- *Browsers:* E8 and two organization tests created factory organizations
  and expected the legacy switch and the old menu labels, which are
  buyer-only since Phase 4. They now use a buyer.

**Bugs found by the Step 4.7 browser tests (fixed in `4182f1e`):** success
messages for submit, withdraw and staff decisions lived in the panel the action
replaced, so they never showed; the staff download was disabled whenever
`scanned` was false, which is always the case without a scanner (the server
decides: 409 `file_not_scanned` when a scanner is required); resubmission after
"changes requested" did not reuse the accepted documents (requirements 7, J4).

**Adversarial review (T-1–T-17 against the code and tests):** each row's
controls and tests were traced (`tests/phase4/`, `tests/test_e2e_seed.py`,
`frontend/e2e/factory.spec.ts`). No blocking finding. Notes:
- the threat model names `test_factory_isolation.py`,
  `test_verification_sequence.py` and `test_verification_display_state.py`;
  their cases live in `test_factory_profile.py`, `test_factory_capabilities.py`,
  `test_verification.py`, `test_verification_constraints.py` and
  `test_verification_concurrency.py` instead;
- T-9: no product quota by decision (PD-4, PD-23); verification writes use the
  existing per-user `require_quota`;
- staff mapping of an unmapped value: the API test
  `test_staff_mapping_resolves_legacy_values_and_clears_the_flag` checks the
  factory row, the mapping and the audit; the browser test maps a seeded value
  as a staff owner. That owner comes from a separate test-only command,
  `e2e_server.py seed-staff-owner` (packly_e2e only, a verified user who is
  not staff yet); `seed-staff` still never grants owner (Step 2.7 design, its
  refusal test unchanged);
- `seed-staff-owner` and `seed-unmapped` sit behind the same guards as the
  other seed commands: the test guard refuses before any I/O (a test now
  checks all four commands against each unsafe target), and the connection
  must be `packly_e2e` at the migration head. `seed-staff-owner` writes one
  staff membership and no audit event; the refusal cases (unknown, unverified,
  already staff, bad email) change nothing;
- mutations: submit, add documents, withdraw, document review and staff
  decisions each send one request (the button is disabled while pending;
  `verification-mutations.test.tsx` double-clicks submit, withdraw and
  approve). A staff decision now also refreshes the organization's staff page
  and the directory, which showed a stale `verified` until their next fetch;
- `ProtectedImage` object URLs are not revoked when the query cache is
  cleared at sign-out (at most the 20 gallery images of the session).

### Final gate (2026-12-08/09, local, Windows; real PostgreSQL, Redis and ClamAV test containers)

Environment as in CI: `APP_ENV=test`, `JWT_SECRET_KEY=ci-jwt-secret`,
`OTP_SECRET_KEY=ci-otp-secret`, `TEST_DATABASE_URL`/`TEST_REDIS_URL` on
`127.0.0.1` (ports 5434 and 6380), `PACKLY_RUN_E2E_DB_TESTS=1`. Backend
commands run in `packly/`, frontend in `frontend/`.

| Check | Command | Result |
|---|---|---|
| Lint / format / types | `uv run ruff check src/ tests/`, `uv run ruff format --check src/ tests/`, `uv run mypy src/packly/ tests/` | exit 0 / 0 / 0 (198 files formatted; mypy: 197 files, no issues) |
| Scripts (not in CI's lint scope) | `uv run ruff check scripts/`, `uv run ruff format --check scripts/`, `uv run mypy scripts/e2e_server.py` | ruff exit 0, format exit 0; mypy exit 1 with 3 errors, all present on `main` (the `sa.insert(Model.__table__)` arg-type of the Step 2.5–2.7 seeds, lines 313, 372, 386); the two Phase 4 inserts use the mapped class and add none |
| Migrations | `uv run python scripts/migrate_test_db.py upgrade head`, `downgrade base`, `upgrade head`, `check` | exit 0 each; check: "No new upgrade operations detected" |
| Offline SQL | `alembic upgrade head --sql` inside the production image (no network, `verify-image.ps1`) | exit 0, 29 `CREATE TABLE`, no secrets or traceback |
| Backend tests | `uv run pytest -q` | exit 0: 2155 passed, 7 skipped, 14 deselected (9 min 28 s) |
| packly_e2e suites | `uv run pytest -q tests/test_e2e_lifecycle.py tests/test_e2e_seed.py`; `tests/test_members_concurrency.py`; `tests/test_invitations_concurrency.py`; `tests/phase4/test_capability_concurrency.py`; `tests/phase4/test_verification_concurrency.py` | exit 0 each: 63 (after the Step 4.8 seed tests), 12, 4, 2, 5 passed |
| Frontend | `npm run api:check`, `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` | exit 0 each; generated types match `openapi.json`; vitest 218 passed (14 files, including the mutation regression tests) |
| Browser, targeted | `npx playwright test e2e/factory.spec.ts e2e/staff.spec.ts e2e/organizations.spec.ts --project=chromium` | exit 0: 11 passed — 5 factory tests (J1–J6, isolation, buyers and vocabulary, staff-owner mapping), E8 and the organization tests |
| Image verification | `scripts/verify-image.ps1 -Image <fresh build>` (Windows PowerShell 5.1) | `RESULT: PASS`, including both scanner refusals, offline SQL and `/healthz` |

- The 7 skips are the POSIX file-ownership tests of `tests/test_tls_config.py`
  (Windows cannot run them; CI on Linux does). The 14 deselected tests are
  the Docker image and TLS tests, which run in the CI image job. The Phase 4
  migration tests that skip on a database holding committed rows did not
  skip.
- The warnings are PyJWT's notice about the 13-byte CI test secret.
- The three-browser run (Chromium, Firefox, WebKit) is the CI browser job,
  not repeated locally. Earlier runs do not count: the one on `4182f1e` was
  cancelled when `018c2f3` superseded it, and the one on `a178c83` failed
  (below).

### Firefox crash fix and final CI (2026-12-11)

**CI on `a178c83`** (run `48176720934`): every job passed except the browser
job, where two Firefox tests failed with "Page crashed" during the axe scan
of the factory home: `e2e/organizations.spec.ts:85` (E2) and
`e2e/factory.spec.ts:80` (J1).

**Fix (`f2d73d6`, frontend only, two files):**
`frontend/src/pages/factory/FactoryDashboard.tsx` names its six dashboard
sections with `aria-label` (their visible heading text) instead of
`aria-labelledby`, so their region names are unchanged. The new unit test
`frontend/src/pages/factory/factoryDashboardRegions.test.tsx` checks each
section's name and that no `aria-labelledby` remains. Recorded in the commit
message: a controlled experiment crashed 8 of 8 runs with `aria-labelledby`
and 0 of 8 with `aria-label`, and local Firefox passed both specs 10 of 10
(`--repeat-each=5`). The underlying cause (Firefox, Playwright's Firefox
build or axe) is not determined; the same workaround was used for the
pending-invitations region (above).

**CI on `f2d73d6`** (2026-12-11, `pull_request` event; run `48692836421`, and
run `48692836363` for the dependency audit): all six checks succeeded —
Code Quality & Tests; Frontend (types, lint, unit tests, build); Scanner
(ClamAV); Production image and TLS integration; Browser tests BT0–BT12
(Chromium, Firefox, WebKit); Dependency audit (pip-audit, npm audit). The
browser job: 123 passed, 0 failed, 0 retried (Chromium 41, Firefox 41,
WebKit 41; 22.1 min). Firefox `factory.spec.ts:80` passed (19.3 s) and
`organizations.spec.ts:85` passed (3.7 s). One passing CI run is a single
sample, not proof that the crash cannot recur.

`f2d73d6` is the last code commit. The local final gate above ran before it;
that commit changed only the two frontend files, and CI ran the full gate on
it. A later commit that changes only this file starts a new CI run on the
new head; that run's results are then the ones of record, in PR #16.

**Merge and release:** no deployment workflow is present in the
repository's inspected GitHub Actions workflows (`ci.yml`,
`dependency-audit.yml`); external deployment automation has not been
verified. The merge is the owner's decision; no review is recorded on
PR #16. The release blockers below remain.

**Scanner benchmark (Step 4.B): NOT run.** It needs the target staging host,
which does not exist. Phase 4 is not production-ready.

**Release blockers (threat model P1–P8), all open except P4:** P1 hosting
and staging with TLS to PostgreSQL and Redis; P2 a backed-up `STORAGE_ROOT`
volume; P3 real Resend (domain, key, webhook) end to end; P4 met in CI
(`verify-image.ps1` with PowerShell 7); P5 the Phase 3 TD1 limiter decision
with staging data; P6 clamd deployed, the 4.B benchmark passed and the proxy
timeout above the scanner timeout; P7 alert rules wired to a monitoring
backend; P8 a backup-restore rehearsal of the Phase 4 migrations on staging.

