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
  `member` or `viewer`; one per user and organization), `sessions` (one
  sign-in in one browser; UUID4 id carried as `sid` in access tokens) and
  `refresh_tokens` (the session's token chain; only SHA-256 hashes).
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
- **Sessions and tokens (Phase 2 Step 2.1; design:
  `docs/phase-2/step-2.1-auth-csrf-design.md`):**
  - Access token: HS256 JWT, 15 minutes, held in memory by the client. Claims
    `iss`, `aud`, `sub`, `sid`, `type`, `iat`, `exp`, `jti`; no organization
    or role. Every request checks the live session and the verified user in
    the database (`authenticated_session`), so logout, revocation, email
    change and user deletion apply on the next request.
  - Refresh token: random 384-bit value, only in the HttpOnly cookie
    `__Host-packly_rt` (`Path=/; Secure; SameSite=Strict`, no Domain), never in
    a response body. Rotated on every refresh; sessions end 30 days after
    sign-in and after 7 days without a refresh.
  - Idempotent recovery: a retry with the previous token within 30 s
    (`SESSION_REFRESH_RECOVERY_SECONDS`, 5 to 30) returns the same successor
    instead of signing the user out. The successor is stored sealed with
    AES-256-GCM under a key derived (HKDF-SHA256) from the previous token and
    `JWT_SECRET_KEY`, never in plaintext. Trade-off: whoever holds the
    previous token during those 30 s can obtain the successor.
  - Reuse after the window (or a consumed successor, or any failed opening)
    revokes that one session only. Unverified owner at refresh: session
    revoked.
  - CSRF: `AuthCsrfMiddleware` refuses every non-GET/HEAD/OPTIONS request
    under `/v1/auth` unless it carries exactly one allowed `Origin` and
    `X-Packly-CSRF: 1` (403 `csrf_rejected`, before any body, database or
    Redis access). No CORS middleware: the browser app must be same-origin.
  - Authorization: `StaffAccess` (staff routes) and `OrgAccess` (routes with
    `{org_id}`; non-member 404, role too low 403) read memberships from the
    database. Email changes only through `IdentityService.change_email`,
    which revokes every session in the same transaction.
- **Organizations and memberships:** creation, verification and member
  management exist in `IdentityService` but have **no HTTP endpoints** yet.

### catalog

Factories and their capabilities (packaging and product type, materials,
printing, finishes, MOQ, lead time, sizes, and an `embedding` vector column
that nothing populates yet), the controlled vocabulary, the factory gallery
and factory verification (Phase 4). Factory organizations manage their own
profile, capabilities, gallery and verification requests under
`/v1/organizations/{org_id}/factory` (members write, viewers read, the owner
submits; outsiders get the same 404). The `/v1/admin/...` catalog,
vocabulary and verification routes require platform staff (a membership in
the `staff` organization, checked against the database on each request;
viewers read, members decide, owners override and manage the vocabulary).
Create endpoints require an `Idempotency-Key` header; list endpoints use
cursor pagination (`after`, `limit` 1 to 100). Phase 4 rules and runbooks:
`docs/phase-4/` and `docs/operations/{verification,file-scanning,file-storage}.md`.

## HTTP endpoints

| Method and path | Purpose | Rate limit |
|---|---|---|
| `POST /v1/auth/email/otp/request` | Send a sign-in code to an email address (always 202) | 3/minute |
| `POST /v1/auth/email/otp/verify` | Sign in with email and code; access token in the body, refresh cookie set | 5/minute |
| `POST /v1/auth/register` | Register with email, code, name and optional phone; as verify | 5/minute |
| `POST /v1/auth/refresh` | Cookie only, no body: rotate (or replay within 30 s); 401 clears the cookie, 429/503 keep it | 10/minute per token, 120/minute per IP |
| `POST /v1/auth/logout` | Revoke the cookie's session (even for a used token); always 204 and clears the cookie | 20/minute |
| `POST /v1/auth/logout-all` | Bearer: revoke every session of the user | 5/minute |
| `GET /v1/me` | User, organization memberships and staff role, read from the database | |
| `POST /v1/organizations` | Create a buyer or factory organization (name, type, optional address); the caller becomes owner; audited | 10/minute per IP; per user 5/hour and 20/day (429 with `Retry-After`) |
| `GET /v1/organizations` | The caller's organizations with their role (cursor pagination, oldest first) | |
| `GET /v1/organizations/{org_id}` | Organization, caller's role, member count (members only; others 404) | |
| `PATCH /v1/organizations/{org_id}` | Owners: name and/or address (`null` clears it); audited with field names only | |
| `GET /v1/organizations/{org_id}/members` | Members of the organization: `user {id, name, email}`, `role`, `joined_at` (any member; cursor pagination, oldest first, limit 1–100, default 50) | |
| `PATCH /v1/organizations/{org_id}/members/{user_id}` | Owners: change a role (`{"role": ...}`); same role is a 200 no-op; the last owner cannot be demoted (409 `last_owner`); audited | 30/minute per IP, shared by the three member mutations |
| `DELETE /v1/organizations/{org_id}/members/{user_id}` | Owners remove anyone; any member removes themself (leave); the last owner cannot leave (409 `last_owner`); 204; audited | shared 30/minute per IP |
| `POST /v1/organizations/{org_id}/ownership-transfers` | Owners: `{target_user_id, previous_owner: keep_owner\|member\|viewer}`; returns both members; 409 `self_transfer` / `already_owner`, 404 `member_not_found`; audited | shared 30/minute per IP |
| `POST /v1/admin/factories` | Create a factory (staff, `Idempotency-Key`) | |
| `GET /v1/admin/factories` | List factories (staff, cursor pagination) | |
| `GET /v1/admin/factories/{factory_id}` | Factory with capabilities (staff) | |
| `PATCH /v1/admin/factories/{factory_id}` | Update a factory (staff) | |
| `POST /v1/admin/factories/{factory_id}/capabilities` | Add a capability (staff, `Idempotency-Key`) | |
| `PATCH /v1/admin/capabilities/{capability_id}` | Update a capability (staff) | |
| `GET /healthz` | Liveness | |
| `GET /readyz` | Readiness | |

### API changes (Phase 4)

Policy PD-16 (technical design 10). `openapi.json` and the frontend types are
regenerated; no route was removed.

| Change | Breaking |
|---|---|
| New factory self-service routes: `GET`/`PUT /v1/organizations/{org_id}/factory`, `.../factory/overview`, `.../factory/capabilities` (`GET`, `POST`, `PATCH`, `DELETE`; every write carries the row `version`, 409 `version_mismatch` when stale), `.../factory/gallery` (`GET`, `PUT`) | no (additive) |
| New verification routes: `GET .../factory/verification`; `POST .../factory/verification/requests` (owner submits), `.../requests/{id}/documents`, `.../requests/{id}/withdraw`; locked identity fields while a request is open (409 `verification_field_locked`) | no (additive) |
| New staff routes: `/v1/admin/verification/...` (queue, request, request-scoped audited document download, document review, approve, request changes, reject, revoke, override) and `/v1/admin/vocabulary/...` (lists, create, update, unmapped legacy values and their mapping); `GET /v1/vocabulary` for everyone signed in | no (additive) |
| Staff catalog `governorate`, `product_type`, `materials` and `printing` are vocabulary codes (old text accepted on write and mapped, 422 when unmatched; responses carry the code and the Arabic label) | yes (values) |
| `PUT /v1/admin/organizations/{org_id}/verification` (the legacy switch) is `deprecated`: unchanged for buyers, 409 `verification_workflow_required` for factories | yes (factory orgs only) |
| File uploads take a `purpose` (`general`, `gallery`, `verification`); production scans every upload with clamd and refuses uploads while the scanner is unavailable (503) | behaviour change |

### API changes (Phase 5)

Same policy. Sources of truth: `docs/phase-5/` (decisions PD5-1–PD5-56,
API contracts E01–E48, data model M5.1–M5.5). Each step adds its rows.

| Change | Breaking | Step |
|---|---|---|
| New buyer RFQ routes under `/v1/organizations/{org_id}/rfqs` (E01–E11): list, create (`Idempotency-Key`), read, replace and delete a draft (row `version`), publish, extend the deadline, close early, cancel, duplicate (`Idempotency-Key`), attachment download. Publish, close and cancel are owner-only (403 `owner_required`); viewers read only; factories and non-members 404 | no (additive) | 5.1 |
| File uploads accept purpose `rfq`; a file attached to an RFQ cannot be deleted (409 `file_in_use`) | no (additive) | 5.1 |
| `GET /v1/vocabulary` items carry the value `id` (RFQ items reference values by id) | no (additive field) | 5.1 |
| Buyer: factory directory `GET /v1/organizations/{org_id}/factory-directory` (E12, members; verified and opted-in factories only, public fields only) and invitations under `/rfqs/{rfq_id}/invitations` (E13 list, E14 invite with `Idempotency-Key`, E15 revoke with a reason) | no (additive) | 5.2 |
| Factory: invitations and quotations under `/v1/organizations/{org_id}/rfq-invitations` (E16–E27): list, read (records `viewed_at`), accept, decline, buyer attachment download (audited), quotation read, draft save/discard, draft from current, submit (owner, `Idempotency-Key`), withdraw (owner), revision read. A revoked invitation is 404 to the factory | no (additive) | 5.2 |
| `PUT /v1/organizations/{org_id}/factory/rfq-listing` (E42, owner; verified factories only); the factory profile read gains `rfq_listing` | no (additive) | 5.2 |
| File uploads accept purpose `quotation`; a file attached to a quotation cannot be deleted (409 `file_in_use`) | no (additive) | 5.2 |
| Notifications carry `rfq_id`, `quotation_id`, `order_id` when they apply; email preferences gain the editable `sourcing` category (`PUT` accepts `invitations` or `sourcing`) | no (additive) | 5.2 |
| Buyer: quotations of an RFQ under `/rfqs/{rfq_id}` (E28 list, E29 read with labelled history, E30 revision, E32 attachment download, audited) and `GET /comparison` (E31): submitted quotations only, superseded and withdrawn revisions as history, drafts never | no (additive) | 5.3 |
| `POST /v1/organizations/{org_id}/rfqs/{rfq_id}/award` (E33, owner, `Idempotency-Key`, quota `award`): only on a closed RFQ (a due RFQ is closed first); creates the order and its snapshot in one transaction; 409 `rfq_not_closed`, `award_exists`, `rfq_not_awardable`, `quotation_not_submitted`, `revision_superseded`, `quotation_expired`, `invitation_not_accepted`, `factory_not_verified`, `conflict_of_interest`, `quotation_already_awarded` | no (additive) | 5.3 |
| Orders under `/v1/organizations/{org_id}/orders` for both parties (E34 list, E35 read, E41 document download, audited); read-only until 5.4 | no (additive) | 5.3 |
| `RfqRead` gains `award` (order id and number, factory name) for the buyer; notifications gain `rfq.awarded`; email preferences gain the non-editable `orders` category | no (additive) | 5.3 |
| Order transitions under `/orders/{order_id}` (`OrderTransition` body `{version, reason?, note?}`, quota `order_write`): `POST /confirm` (E36, factory owner), `/decline` (E37, factory owner, reason), `/start` (E38, factory member), `/complete` (E39, buyer owner), `/cancel` (E40, buyer owner from pending, either owner after confirmation, reason and note), `/request-completion` (E43, factory member, once, optional note); 409 `order_state`, `version_mismatch`, `completion_already_requested`; 422 `reason_required`; the other side gets 404 | no (additive) | 5.4 |
| `OrderRead` and `OrderSummary` gain `actions` (the transitions the caller may perform now); an order ended before completion returns its RFQ to `closed` (not reopened) and another factory's existing quotation can be awarded | no (additive) | 5.4 |
| Notifications gain `order.confirmed`, `order.declined`, `order.started`, `order.completed`, `order.cancelled`, `order.completion_requested` (category `orders`) and `rfq.not_selected` (category `sourcing`, once per invitation, at confirmation) | no (additive) | 5.4 |
| **Idempotency retention (PD5-31, PD5-55):** a stored response is kept 7 days, then purged by the daily `maintenance.idempotency_cleanup`; the key row stays as a permanent tombstone. A retry with a purged key and the same request answers 409 `idempotency_key_expired` and is **never executed again**; the same key with another request still answers 422 `idempotency_key_reuse`. Applies to every keyed route, including the existing `POST /v1/admin/factories` and the Phase 4 capability create (until now a replay was served forever) | **yes** (behaviour of late retries after 7 days) | 5.5 |
| Staff support reads under `/v1/staff/sourcing` (E44 search by exact RFQ or order number, E45 RFQ, E46 quotation, E47 order, E48 file download): every staff role, read-only (other methods 405), `X-Support-Reason` required (`customer_request`, `incident`, `abuse_review`, `other`; else 422 `support_reason_required`), quota `staff_support_read`, every read audited (`staff.sourcing_viewed`, `staff.sourcing_file_downloaded`) before data is returned; drafts are 404. `OrderRead` now shares its fields with `StaffOrderRead` (field order in the schema changed; no field added or removed) | no (additive) | 5.5 |
| Notifications gain `rfq.deadline_reminder` (category `sourcing`, once per invitation and deadline value, 24 hours or less before the deadline) | no (additive) | 5.5 |

Member mutations lock the organization row (`SELECT … FOR UPDATE`) first, then
re-read the caller's and the target's memberships, so concurrent changes are
serialized per organization and the last-owner rule always holds. Staff
organization members are not managed here yet (404; Step 2.7).

Every unsafe request under `/v1/auth` needs an allowed `Origin` and
`X-Packly-CSRF: 1`. The schema is committed as `openapi.json`; a test fails
when it drifts (regenerate: `PACKLY_WRITE_OPENAPI=1 uv run pytest
tests/test_openapi.py`). Interactive API docs are served by FastAPI at `/docs`.

## Core infrastructure (`src/packly/core/`)

| Module | Responsibility |
|---|---|
| `config.py` | Settings (pydantic-settings), validated at import |
| `db.py` | Async SQLAlchemy engine and session dependency (`get_db`) |
| `redis.py` | Async Redis client |
| `ratelimit.py` | slowapi limiter on Redis (1 s connect and socket timeouts; synchronous) |
| `security.py` | JWT creation and decoding, refresh-token generation and hashing |
| `recovery_crypto.py` | Sealing of refresh successors for idempotent recovery (HKDF-SHA256, AES-256-GCM) |
| `csrf.py` | `AuthCsrfMiddleware` (Origin and `X-Packly-CSRF` on `/v1/auth`) |
| `auth_ratelimit.py` | Refresh limits per token hash and per IP (atomic Lua) |
| `db_errors.py` | Which database errors mean 503 during authentication |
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
| `REDIS_URL` | yes | `redis://` or `rediss://`. Production: `rediss://` with a password, no query parameters |
| `DATABASE_SSL_ROOT_CERT` | production | Absolute path of the PostgreSQL server's CA certificate, mounted read-only and not owned or writable by the app. TLS parameters in `DATABASE_URL` are refused in production. Not read elsewhere |
| `REDIS_SSL_CA_CERTS` | no | Production: CA file for Redis, same checks; when unset the image's system trust store verifies Redis |
| `JWT_SECRET_KEY` | yes | In production: at least 32 characters, not a placeholder |
| `OTP_SECRET_KEY` | yes | Same rules; must differ from `JWT_SECRET_KEY` in production |
| `FORWARDED_ALLOW_IPS` | production | Proxy IPs or CIDR ranges; `*`, `0.0.0.0/0`, `::/0` rejected. Also read by uvicorn |
| `ACCESS_TOKEN_EXPIRE_SECONDS` | no | Default 900 |
| `AUTH_ALLOWED_ORIGINS` | yes (except `APP_ENV=test`) | Comma-separated browser origins allowed to call `/v1/auth` (`scheme://host[:port]`; HTTPS only in production; no wildcard, `null` or path). Test default `https://test` |
| `AUTH_COOKIE_SECURE` | yes (except `APP_ENV=test`) | `true`; `false` only with `APP_ENV=development` (cookie then named `packly_rt`, without `Secure`). Test default `true` |
| `SESSION_ABSOLUTE_DAYS` | no | Default 30 |
| `SESSION_IDLE_DAYS` | no | Default 7; must not exceed the absolute limit |
| `SESSION_REFRESH_RECOVERY_SECONDS` | no | Default 30; only 5 to 30 accepted |
| `OTP_TTL` | no | Seconds, default 300 |
| `MAX_ATTEMPTS` | no | Wrong guesses allowed per code before it is deleted, default 5 |
| `EMAIL_PROVIDER` | production | `console` (default; development and test), `resend` (required in production), or `outbox` (browser end-to-end tests only; accepted only with `APP_ENV=test`) |
| `EMAIL_OUTBOX_DIR` | with `outbox` | Directory where the outbox sender writes each code to `<sha256(email)>.code` |
| `RESEND_API_KEY` | with `resend` | Resend API key; never logged |
| `EMAIL_FROM` | with `resend` | Sender, e.g. `Packly <no-reply@your-verified-domain>`; the domain must be verified in Resend |
| `JWT_ALGORITHM` | no | Only `HS256` is accepted |
| `LLM_KEY` | — | Removed in Step 2.8 and refused at startup if present (even empty) |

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

## Session operations (Step 2.1)

- **Migration `7a3e9c1b5d20`:** upgrade revokes every existing session
  (`revoke_reason = 'migration'`), so everyone signs in again. **Downgrade
  deletes all session data** (`refresh_tokens` dropped, every `sessions` row
  deleted); users, organizations and memberships are untouched.
- **Signing-key change:** replace `JWT_SECRET_KEY` and restart. Every access
  token becomes invalid at once; clients refresh with their cookies and get
  tokens signed with the new key, so nobody is signed out. Recoveries sealed
  in the last 30 s before the change can no longer be opened and count as
  reuse: a user whose refresh response was lost in those seconds signs in
  again. There is no key overlap (`kid`).
- **Cleanup:** `uv run python scripts/cleanup_sessions.py [--retention-days
  30]` deletes sessions that ended more than 30 days ago (tokens by cascade)
  and erases expired recovery data, in the database named by
  `DATABASE_URL`. Prints only counts. Not scheduled yet (needs hosting).
- **Monitoring:** watch the rates of `auth.refresh_reuse`,
  `auth.refresh_replayed`, `auth.csrf_rejected` and `auth.unavailable`.
- **Existing development `.env`:** add `AUTH_ALLOWED_ORIGINS` (the frontend's
  origin) and `AUTH_COOKIE_SECURE`; the application refuses to start
  without them outside `APP_ENV=test`.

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

Tests marked `e2e_db` drop and recreate `packly_e2e` (derived from the
validated test database; nothing else is touched) and are deselected unless
opted in, as CI steps 12 to 19 do (one module per step):

```powershell
$env:PACKLY_RUN_E2E_DB_TESTS = "1"
uv run pytest -q tests/test_e2e_lifecycle.py tests/test_e2e_seed.py
uv run pytest -q tests/test_members_concurrency.py   # real commits, Step 2.5
uv run pytest -q tests/test_invitations_concurrency.py   # Step 2.6
uv run pytest -q tests/phase4/test_capability_concurrency.py
uv run pytest -q tests/phase4/test_verification_concurrency.py
uv run pytest -q tests/phase5/test_sourcing_concurrency.py
uv run pytest -q tests/phase5/test_order_concurrency.py
uv run pytest -q tests/phase5/test_reminder_concurrency.py   # reminder ledger, worker retries
Remove-Item Env:PACKLY_RUN_E2E_DB_TESTS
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
configuration errors including the Step 2.8 TLS rules, no API documentation,
a read-only CA volume, offline migrations, graceful shutdown) without real
services. It runs in CI (job "Production image and TLS integration", with
PowerShell 7) and locally:

```powershell
docker build -t packly:local packly
powershell -ExecutionPolicy Bypass -File packly\scripts\verify-image.ps1 -Image packly:local
```

The same job runs the Docker tests (real PostgreSQL and Redis over TLS, CA
checks as UID 10001), which also run locally with
`PACKLY_RUN_DOCKER_TESTS=1 PACKLY_IMAGE=packly:local uv run pytest -q
tests/test_tls_integration.py tests/test_production_image.py`. Production
requirements, rollout and rollback: `docs/operations/production-datastores.md`.
No deployment uses the image yet.
