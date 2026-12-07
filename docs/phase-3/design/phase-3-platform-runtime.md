# Phase 3: Platform Runtime (design)

> **DRAFT — NOT APPROVED.** Nothing in this document is implemented. It is
> the Stage A plan of the two-stage delivery model: one complete plan, one
> approval, then one implementation campaign (Stage B). Implementation starts
> only after explicit approval of this whole document, including the answers
> to the open questions in section 15.

| | |
|---|---|
| Based on | `main` at `4f45f9f` (Step 2.5 merged) |
| Date | 2026-12-06 |
| Phase 2 status | Steps 2.0–2.5 merged. Steps 2.6 (invitations), 2.7 (staff) and 2.8 (hardening, the Phase 2 completion gate) are being delivered in parallel (Track A, decided 2026-12-06); this design is updated as they land. |
| Scope | Runtime capabilities only. No matching, RFQ, AI or product features are implemented in Phase 3. |

## Contents

1. Current architecture assessment
2. Problems Phase 3 must solve
3. Principles and non-goals
4. Proposed architecture
5. Technology decisions
6. PostgreSQL and Redis responsibilities
7. Background jobs: model and lifecycle
8. Reliability: retries, idempotency, failure handling, recovery
9. Email and notifications
10. Observability
11. Rate limiting and operational protection
12. Long-running and AI workloads (runtime foundations vs. later AI features)
13. Security and tenant isolation
14. API and frontend implications
15. Decision log and open questions
16. Testing strategy
17. Implementation roadmap (steps 3.0–3.9)
18. Risk register
19. Rollback strategy
20. Phase 3 definition of done

Diagrams are Mermaid (rendered by GitHub): system architecture 4.1, data flow 4.3, deployment topology 4.4, job lifecycle 7.3, failure and retry lifecycle 8.2, AI pipeline pattern 12.3, step dependencies 17.1.

---

## 1. Current architecture assessment

Everything below was read in the code at the base commit; file paths are
relative to `packly/src/packly/` unless stated.

### 1.1 What exists

| Area | Current state | Evidence |
|---|---|---|
| Application shape | FastAPI modular monolith, one process (uvicorn, one worker unless `WEB_CONCURRENCY`), modules `identity` and `catalog` with models/schemas/repository/service/router layers | `main.py`, `packly/README.md` |
| Lifecycle | Lifespan validates settings and owns shutdown of the module-level engine and Redis client; no connections at startup; `/healthz` (liveness, no dependencies) and `/readyz` (PostgreSQL + Redis, 2 s, cached 1 s, single flight) | `core/lifecycle.py`, `core/health.py` |
| Database | PostgreSQL 16 + pgvector, SQLAlchemy 2 async over **asyncpg**, default pool, `pool_pre_ping`; services own commits; READ COMMITTED with explicit `FOR UPDATE` lock order for sessions and memberships; **no `statement_timeout` or `lock_timeout`** (Step 2.5 risk R4) | `core/db.py`, `modules/identity/sessions.py`, Step 2.5 design 10 |
| Migrations | Alembic, 9 revisions, head `8c4f2d6e9a71`; CI runs upgrade, downgrade, upgrade and `alembic check` on the test database; migrations are a one-off command, never at startup | `migrations/`, `.github/workflows/ci.yml` |
| Redis | One async client (2 s socket timeouts) used for OTP codes and send quotas (Lua), refresh limits (Lua), per-user product limits (Lua). slowapi (IP limits) uses its **own synchronous** client on the event loop | `core/redis.py`, `utils/otp.py`, `core/auth_ratelimit.py`, `core/user_limits.py`, `core/ratelimit.py` |
| Email | `EmailSender` protocol: console (dev/test), outbox file (e2e), Resend (one HTTPS call, 5 s total bound). Only sign-in codes are sent, **inline in the request**; no retry; the code is stored only after the provider accepted it; failure → 503 `email_unavailable` | `modules/identity/email_sender.py`, `modules/identity/router.py` |
| Audit | Append-only `audit_events` (trigger refuses UPDATE/DELETE/TRUNCATE), written in the same transaction as the change, per-action metadata allow-list | `core/audit.py` |
| Idempotency | `idempotency_keys` table with `Idempotency-Key` replay for catalog writes (request hash, in-progress 409) | `core/idempotency.py` |
| Logging | structlog JSON for structlog loggers; request id bound per request (`X-Request-ID` accepted if well-formed); access log per request. **Many modules use the standard `logging` module with `%` formatting, which is not rendered as JSON** (`logging.basicConfig(format="%(message)s")`) | `core/logging.py`, `core/middleware.py` |
| Errors | Uniform error body `{code, message, details, request_id}`; unhandled exceptions → 500 `internal_error` with `log.exception` | `core/errors.py` |
| Security | Access JWT (`sub`, `sid`) checked against the live session; HttpOnly refresh cookie with rotation and recovery; CSRF middleware (Origin + custom header); `OrgAccess` / `StaffAccess`; tenant scoping in repository queries (no RLS by plan decision) | Step 2.1 design, `modules/identity/deps.py` |
| Rate limits | slowapi IP limits; refresh limits (token and IP); per-user limits for organization creation; per-IP flood limit for member mutations (first route dependency) | `core/ratelimit.py`, `core/auth_ratelimit.py`, `core/user_limits.py` |
| AI groundwork | `capabilities.embedding vector(1024)` exists and is never populated; `llm_key` setting exists and is unused | `modules/catalog/models.py`, `core/config.py` |
| Container | Pinned multi-stage image, non-root, read-only root, uvicorn with `--proxy-headers`, healthcheck on `/healthz`; verified by `scripts/verify-image.ps1` | `packly/Dockerfile` |
| CI | Backend (lint, format, mypy, migrations, pytest, `packly_e2e` lifecycle and member concurrency), frontend (types, lint, unit, build), browser (Chromium, Firefox, WebKit) after both | `.github/workflows/ci.yml` |
| Hosting | **None.** No production Compose, no deployment, no backups, no monitoring | `README.md`, `PROGRESS.md` |

### 1.2 What is missing

- Any way to run work outside an HTTP request: no worker, queue, scheduler or
  periodic maintenance.
- Retry or delivery tracking for any external call.
- Metrics, error tracking, alerting, dashboards.
- Database statement and lock timeouts.
- A pattern for operations that take longer than an HTTP request (202 +
  status), needed by every future AI workload.
- Cleanup of data that only grows: used refresh tokens, expired idempotency
  keys, rejected recovery data (today cleaned lazily per session).

### 1.3 Technical debt relevant to Phase 3

| # | Debt | Why it matters now |
|---|---|---|
| TD1 | slowapi's synchronous Redis client runs on the event loop (up to ~1 s per call when Redis is slow) | A worker and more Redis traffic make loop stalls more likely; recorded in Known limitations |
| TD2 | Standard-library log records are not JSON and carry no request id | Job logs must be correlated and machine-readable |
| TD3 | No `statement_timeout` / `lock_timeout` | A stuck lock can hold an API request or a job forever (Step 2.5 R4) |
| TD4 | Settings validated at import time by three modules | A worker entry point must import the same modules; the behaviour must stay identical |
| TD5 | Unhandled errors only go to stdout | No error tracking |
| TD6 | Gunicorn with Uvicorn workers deferred (PROGRESS: "deferred to Phase 32", a typo for Phase 3) | Process model is decided in this phase (D3.9) |

## 2. Problems Phase 3 must solve

| # | Problem | Why it matters to Packly |
|---|---|---|
| P1 | No reliable asynchronous execution | Invitation emails, notifications, document ingestion, embeddings and matching all take seconds to minutes and call external providers; they cannot run inside a request |
| P2 | External delivery is coupled to business transactions | A business change (e.g. an invitation) must commit even when the email provider is down, and the email must eventually go out exactly once from the user's point of view |
| P3 | No retry, backoff or failure record | Transient provider errors become user-visible failures; permanent ones are invisible |
| P4 | No duplicate protection for side effects | At-least-once execution sends duplicate emails or writes duplicate results unless every effect is idempotent |
| P5 | No visibility | Without metrics, queue backlog and error tracking, a stuck worker or a provider outage is discovered by users |
| P6 | No resource protection for expensive work | AI calls cost money per request; one tenant must not exhaust the budget or the workers |
| P7 | No long-running-operation contract | The frontend needs one pattern (submit, poll, show progress, show failure) instead of one per feature |
| P8 | Growing tables and no maintenance runner | Refresh tokens and idempotency keys accumulate forever |

## 3. Principles and non-goals

**Principles.**
1. One codebase, one image, two process types (API and worker). No new service unless a measured need appears.
2. PostgreSQL is the system of record, including for jobs. Redis holds only data that may be lost (limits, short-lived coordination, caches).
3. A job is enqueued in the same transaction as the business change that requires it (transactional outbox), or not at all.
4. Execution is at-least-once; every handler is idempotent; every external side effect carries an idempotency key.
5. Authorization is re-checked when a job runs; a job never carries more authority than the state at execution time allows.
6. No secrets, tokens or sign-in codes in job payloads, logs or metrics labels.
7. Fail closed and visible: permanent failures stop retrying, are recorded, alerted and can be replayed by an operator.

**Non-goals.** Matching, ranking, RFQs, document upload UI, choice of an AI
provider, object storage, multi-region, Kubernetes, microservices, a message
broker other than PostgreSQL, real-time push (WebSockets/SSE).

## 4. Proposed architecture

### 4.1 System architecture

```mermaid
flowchart LR
  subgraph Browser
    SPA[React SPA]
  end
  subgraph Image["One container image"]
    API["API process<br/>uvicorn · FastAPI"]
    W["Worker process<br/>python -m packly.worker"]
  end
  PG[("PostgreSQL 16<br/>business data · jobs · email log<br/>audit · notifications")]
  R[("Redis 7<br/>OTP · rate limits · quotas<br/>circuit breaker state")]
  RS[Resend]
  AIP["AI provider<br/>(future, Q7)"]
  ET["Error tracking<br/>(Sentry-compatible, Q3)"]
  M["Metrics scraper<br/>(Prometheus-compatible, Q4)"]

  SPA -- HTTPS JSON --> API
  API -- "SQL (enqueue in same tx)" --> PG
  API -- limits/OTP --> R
  API -- "OTP email (inline, unchanged)" --> RS
  W -- "claim / complete (SKIP LOCKED)" --> PG
  PG -. "NOTIFY jobs" .-> W
  W -- quotas/breaker --> R
  W -- "idempotent send" --> RS
  W -. future .-> AIP
  RS -- "signed webhooks" --> API
  API & W -- errors --> ET
  M -- "/metrics" --> API & W
```

### 4.2 Component boundaries

New code lives in a `runtime` package beside `core`, plus one new module:

| Component | Location | Responsibility | Depends on |
|---|---|---|---|
| Jobs core | `packly/runtime/jobs/` (`models.py`, `enqueue.py`, `registry.py`, `worker.py`, `scheduler.py`, `ops.py`) | Job table, `enqueue()` in the caller's session, handler registry, worker loop, leases, retries, dead jobs, periodic schedules, operator commands | `core.db`, `core.config`, `runtime.observability` |
| Worker entry point | `packly/worker.py` (`python -m packly.worker`) | Process lifecycle, signals, queue selection, health/metrics port | jobs core |
| Observability | `packly/runtime/observability/` | Logging configuration (structlog + stdlib bridge, redaction), correlation context, metrics registry, error-tracking init | `core.config` |
| Protection | `packly/runtime/limits/` | Async Redis limiters (replacing the sync slowapi path, Q6), per-tenant quotas, circuit breaker | `core.redis` |
| Email delivery | `packly/modules/notifications/email/` | `email_messages` log, templates, `email.send` handler with provider idempotency, Resend webhook, suppression list | jobs core, existing `EmailSender` |
| Notifications | `packly/modules/notifications/` | In-app notifications, preferences, inbox API (scope: Q5) | jobs core, identity (membership checks) |
| Operations | `packly/runtime/operations/` | Generic long-running operation resource (`/v1/operations/{id}`) backed by the job row | jobs core, identity (`OrgAccess`) |
| AI provider client | `packly/runtime/providers/` | Timeouts, retries, breaker, per-tenant budget, usage accounting for any external AI API; no business logic | limits, observability |

Business modules call only `enqueue()` and register handlers; they never
touch worker internals. The worker imports the same modules as the API, so
settings validation (TD4) is identical in both processes.

### 4.3 Data flow: business change → job → external effect

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant A as API (request tx)
  participant P as PostgreSQL
  participant W as Worker
  participant X as Provider (Resend / AI)
  C->>A: POST (e.g. create invitation)
  A->>P: BEGIN; business rows; audit; INSERT job (queued); NOTIFY jobs
  A->>P: COMMIT (job and change atomically)
  A-->>C: 201 / 202 (+ operation id)
  P-->>W: NOTIFY delivered on commit (wake-up only)
  W->>P: claim: UPDATE … WHERE id IN (SELECT … FOR UPDATE SKIP LOCKED) RETURNING
  W->>P: re-read state; re-check authorization (handler tx)
  W->>X: call with Idempotency-Key = job id (timeout)
  X-->>W: 2xx / 4xx / 5xx / timeout
  W->>P: BEGIN; record effect; mark job succeeded / retry / dead; COMMIT
  X-->>A: webhook (signed) → update delivery status
```

### 4.4 Deployment topology

No hosting exists yet (README, PROGRESS); the topology below is the target
the design must fit, independent of the provider chosen later.

```mermaid
flowchart TB
  subgraph Edge
    LB["TLS reverse proxy / load balancer<br/>serves the SPA static files<br/>(same site as the API, Step 2.1 O1)"]
  end
  subgraph App["Application tier (one image)"]
    A1["API ×N<br/>uvicorn --workers k"]
    WE["worker: email + default<br/>concurrency 4"]
    WM["worker: maintenance<br/>(reaper, retention, cleanup)"]
    WA["worker: ai (later phases)<br/>own concurrency, can be stopped"]
  end
  subgraph Data
    PG[("PostgreSQL 16 + pgvector<br/>managed, backups + PITR")]
    RD[("Redis 7<br/>no persistence required")]
  end
  LB --> A1
  A1 --> PG & RD
  WE & WM & WA --> PG
  WE & WA --> RD
  WE --> RS[Resend]
  RS -- webhooks --> LB
  MON["metrics scraper + error tracking + alerts"] -.-> A1 & WE & WM & WA
```

| Component | Count (initial) | Scaling signal | Notes |
|---|---|---|---|
| API | 2 (availability) | CPU, p95 latency | stateless; `--proxy-headers` with `FORWARDED_ALLOW_IPS` set to the proxy |
| Worker (email + default) | 1–2 | `jobs_oldest_queued_age_seconds` | horizontal: `SKIP LOCKED` claims are safe with any count |
| Worker (maintenance) | 1 | — | periodic slots are deduplicated, so 2 is also safe |
| Worker (ai) | 0 in Phase 3 | queue age, provider limits | added with the first AI feature |
| PostgreSQL | 1 primary | connections, CPU | connection budget: API pool × API processes + workers × (concurrency + 2) must stay below `max_connections` with headroom; a pooler is a hosting decision |
| Redis | 1 | memory | loss tolerated (section 6) |

Deploy order for every release: run migrations (one-off, expand-only) →
start new workers → start new API → stop old processes (each drains on
SIGTERM). Contract migrations ship one release later.

## 5. Technology decisions

### 5.1 Queue technology (D3.1)

| Option | Fit | Assessment |
|---|---|---|
| **In-house PostgreSQL job table on SQLAlchemy/asyncpg** (`FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY` wake-up, polling fallback) | Uses the existing driver, session and transaction; enqueue is part of the caller's transaction | **Recommended.** No new infrastructure or driver; transactional outbox for free; jobs are queryable with SQL, joinable with tenants, covered by migrations and backups; tenant-aware claiming is possible. Cost: about 600–900 lines we own, plus tests |
| Procrastinate (PostgreSQL queue) | Mature PostgreSQL queue with retries, locks, periodic tasks, stalled-job retry (documented) | Strong second choice. Its documented transactional enqueue uses a psycopg (or SQLAlchemy psycopg2) connection, not our asyncpg session, so atomic enqueue would need a second driver and pool or an extra outbox table; its schema is library-owned; tenant-aware fairness would sit outside it |
| arq (Redis) | asyncio-native | README states **maintenance-only mode**; jobs live in Redis (durability depends on Redis persistence, which our Redis is not configured for); no transactional enqueue |
| Celery (Redis/RabbitMQ broker) | Most widely used | Documented pools are prefork, eventlet, gevent, solo and threads — no asyncio pool, so our async SQLAlchemy/httpx code would need sync wrappers; adds a broker and a result backend; no transactional enqueue |
| Dramatiq (Redis/RabbitMQ broker) | Simple API | Adds a broker; synchronous actor model; no transactional enqueue |
| Taskiq / SAQ | asyncio-native | Not evaluated in depth; Redis-first designs carry the same durability and outbox problems as arq |

**Throughput check.** A `SKIP LOCKED` queue on PostgreSQL handles hundreds of
jobs per second on modest hardware; Packly's foreseeable load (emails,
document processing per factory) is orders of magnitude lower. The design
keeps the job table narrow and indexed on the claim predicate, and purges
finished jobs, so table size stays bounded. If throughput ever becomes the
limit, the `enqueue()` / handler API is the seam to swap the backend.

**Why not Redis for the queue.** Redis here is a cache-class dependency
(OTP codes and limit counters may be lost). Making it the system of record
for jobs would require persistence configuration, backups and a second
consistency domain, and enqueue could never be atomic with the business
change.

### 5.2 Other decisions (summary; full log in section 15)

| # | Decision | Recommendation |
|---|---|---|
| D3.2 | Process model | Same image; API: uvicorn (multiple worker processes via `--workers` when hosted, replacing the deferred Gunicorn plan, TD6); worker: `python -m packly.worker --queues …` |
| D3.3 | Wake-up | `LISTEN jobs` on a dedicated asyncpg connection + polling every 2 s as a fallback (NOTIFY is lost when no listener is connected) |
| D3.4 | Leases | `lease_until` + heartbeat every lease/3; expired leases are reclaimed by a reaper; no session-level locks held across handler execution |
| D3.5 | Retries | Exponential backoff with full jitter, per-kind `max_attempts`, retry only on classified transient errors |
| D3.6 | Scheduling | `run_at` for delays; periodic schedules declared in code; each slot enqueued with a unique `dedupe_key` (no leader election) |
| D3.7 | Email | Business emails through `email.send` jobs with provider `Idempotency-Key`; OTP stays inline (section 9.1) |
| D3.8 | Metrics | Prometheus text exposition (`prometheus-client`) on an internal port per process |
| D3.9 | Error tracking | Sentry-compatible SDK, enabled only when a DSN is configured, PII off, scrubbing on (vendor: Q3) |
| D3.10 | Limits | Replace the synchronous slowapi storage path with async Lua limiters on the existing client (Q6) |
| D3.11 | DB timeouts | Per-connection `statement_timeout` and `lock_timeout` (API and worker values differ); revocation paths keep their fail-closed semantics |

## 6. PostgreSQL and Redis responsibilities

| Data | Store | Reason | Loss impact |
|---|---|---|---|
| Business data, audit | PostgreSQL | System of record | — |
| Jobs (queued, running, history, dead) | PostgreSQL | Atomic with business changes; queryable; backed up | — |
| Email messages and delivery status | PostgreSQL | Compliance, support, dedupe | — |
| In-app notifications, preferences | PostgreSQL | User-visible state | — |
| Operation status/progress | PostgreSQL (job row) | Survives restarts; tenant-checked reads | — |
| OTP codes and send quotas | Redis (unchanged) | Short TTL, atomic Lua | Users request a new code |
| IP / refresh / per-user limits | Redis (unchanged) | Hot counters with TTL | Limits reset early (accepted) |
| Per-tenant quotas (AI calls, emails per day) | Redis | Hot counters | Quota resets early; hard budget also in PostgreSQL usage table (12.4) |
| Circuit-breaker state per provider | Redis | Shared across processes, short TTL | Breaker closes early; calls retry normally |
| Worker heartbeats | PostgreSQL (`worker_heartbeats`) | Health and stale-lease reclaim decisions need durable, SQL-visible state | — |

Redis remains optional for correctness of jobs: if Redis is down, jobs that
need a limiter or breaker are retried later (transient error), all others run.

## 7. Background jobs: model and lifecycle

### 7.1 Schema (migration `3.1`)

```
jobs
  id               uuid pk (uuid7: time-ordered)
  kind             text  not null            -- registered handler name, e.g. 'email.send'
  queue            text  not null default 'default'   -- 'default' | 'email' | 'ai' | 'maintenance'
  status           text  not null            -- queued | running | succeeded | dead | cancelled
  payload          jsonb not null            -- ids and small values only; ≤ 8 KiB (CHECK)
  dedupe_key       text  null                -- unique per kind while set
  organization_id  uuid  null fk organizations(id) on delete cascade
  actor_user_id    uuid  null fk users(id)  on delete set null
  correlation_id   text  null                -- request id that enqueued it
  priority         smallint not null default 100   -- lower runs first
  run_at           timestamptz not null default now()
  attempts         int  not null default 0
  max_attempts     int  not null
  lease_until      timestamptz null
  locked_by        text  null                -- worker id
  last_error_code  text  null                -- classified code, never raw provider text
  last_error_at    timestamptz null
  progress         jsonb null                -- {done, total, stage} for operations
  result           jsonb null                -- small, safe summary for operations
  created_at, started_at, finished_at timestamptz

  CHECK status IN (...); CHECK attempts <= max_attempts; CHECK octet_length(payload::text) <= 8192
  CHECK (status = 'running') = (lease_until IS NOT NULL AND locked_by IS NOT NULL)
  UNIQUE (kind, dedupe_key)                                   -- NULLs never conflict
  INDEX jobs_claim ON (queue, priority, run_at) WHERE status = 'queued'
  INDEX jobs_lease ON (lease_until) WHERE status = 'running'
  INDEX jobs_org ON (organization_id, created_at) WHERE organization_id IS NOT NULL

worker_heartbeats
  worker_id text pk, queues text[], started_at, seen_at, version text

job_attempts            -- one row per attempt, for debugging and metrics backfill
  job_id fk, attempt int, started_at, finished_at, outcome text, error_code text
  pk (job_id, attempt)
```

`dedupe_key` is permanent per kind (not only while queued): an event that
must cause one email causes one job ever. Kinds that legitimately repeat use
a key containing the varying part (e.g. the periodic slot).

### 7.2 Enqueue API

```python
await enqueue(
    session,                       # the caller's AsyncSession, same transaction
    kind="email.send",
    payload={"message_id": str(msg.id)},
    organization_id=org_id, actor_user_id=user_id,
    dedupe_key=f"invitation:{inv.id}:created",   # optional
    run_at=None, priority=100,
)
```

- Inserts with `ON CONFLICT (kind, dedupe_key) DO NOTHING` and returns the
  existing job id on conflict (idempotent enqueue).
- Executes `NOTIFY jobs, '<queue>'` in the same transaction (delivered only
  on commit; rolled back with it).
- Never commits. Validates the payload against the registered kind's
  Pydantic model at enqueue time (unknown kind: error at enqueue, not at run).
- Copies the current request id into `correlation_id`.

### 7.3 Lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued: enqueue (in business tx)
  queued --> running: claim (SKIP LOCKED, attempts+1, lease)
  running --> succeeded: handler ok (completion tx)
  running --> queued: transient error and attempts < max (run_at = now + backoff)
  running --> dead: permanent error, or attempts = max
  running --> queued: lease expired (worker crash) and attempts < max
  running --> dead: lease expired and attempts = max
  queued --> cancelled: operator / owner cancel
  dead --> queued: operator requeue (attempts reset, audited)
  succeeded --> [*]: purged after retention
  dead --> [*]: purged after longer retention
```

### 7.4 Worker loop

1. Start: register `worker_heartbeats` row, open the LISTEN connection, start
   the metrics/health port, install SIGTERM/SIGINT handlers.
2. Claim up to `free_slots` jobs from the configured queues in one statement:
   `UPDATE jobs SET status='running', attempts=attempts+1, locked_by=:w,
   lease_until=now()+lease(kind), started_at=coalesce(started_at, now())
   WHERE id IN (SELECT id FROM jobs WHERE status='queued' AND run_at<=now()
   AND queue = ANY(:queues) ORDER BY priority, run_at LIMIT :n
   FOR UPDATE SKIP LOCKED) RETURNING …` — committed immediately (short tx).
3. Run each job in its own task with `asyncio.timeout(timeout(kind))` and a
   fresh `AsyncSession`; bind `job_id`, `kind`, `attempt`, `correlation_id`,
   `organization_id` into the log context.
4. Heartbeat task: every `lease/3`, extend `lease_until` for jobs still held
   by this worker (`WHERE locked_by=:w AND status='running'`); a job whose
   lease could not be extended is cancelled locally (another worker may have
   reclaimed it).
5. Complete: in one transaction, the handler's DB effects (when it has any)
   and the job transition, guarded by `WHERE id=:id AND locked_by=:w AND
   status='running'` (a reclaimed job cannot be completed by the old worker).
6. Wait for NOTIFY or the poll interval, whichever comes first.
7. Shutdown on SIGTERM: stop claiming, wait up to `drain_seconds` for running
   jobs, then cancel them (their leases expire and they are retried), mark
   the heartbeat row stopped, close connections.

Reaper (maintenance queue, every 30 s, single slot via `dedupe_key`):
running jobs with `lease_until < now()` → queued with backoff, or dead at
`max_attempts`; `worker_heartbeats` rows not seen for 5 minutes are deleted.

### 7.5 Concurrency limits

- Per worker process: `--concurrency N` (default 4).
- Per queue: separate worker processes (or `--queues email` with its own
  concurrency) so slow AI jobs cannot starve email.
- Per kind: optional `max_running` enforced in the claim query with a
  `count(*) … status='running' AND kind=:k` guard (advisory, re-checked).
- Per tenant (AI queue): claim skips organizations already at their running
  limit (window over running jobs grouped by `organization_id`); Redis quota
  bounds submissions.

## 8. Reliability: retries, idempotency, failure handling, recovery

### 8.1 Error classification

Handlers raise or return one of:

| Class | Examples | Outcome |
|---|---|---|
| `Transient` | timeout, connection error, provider 5xx/429, Redis unavailable, DB serialization/deadlock | retry with backoff (429: at least `Retry-After`) |
| `Permanent` | provider 4xx other than 408/409/429, validation of payload, target deleted, authorization no longer holds | dead immediately (or `succeeded` with a `skipped` result when "nothing to do" is the correct outcome, e.g. invitation revoked) |
| Unclassified exception | bugs | treated as transient up to `max_attempts`, then dead; always reported to error tracking |

Backoff: `delay = min(cap, base · 2^(attempt-1))` with full jitter
(`uniform(0, delay)`); defaults base 10 s, cap 1 h; per-kind overrides.

### 8.2 Failure and retry lifecycle

```mermaid
sequenceDiagram
  autonumber
  participant W1 as Worker 1
  participant P as PostgreSQL
  participant X as Provider
  participant W2 as Worker 2
  W1->>P: claim job J (attempts=1, lease 60 s)
  W1->>X: send (Idempotency-Key = J)
  X-->>W1: 503
  W1->>P: J → queued, run_at = now + jitter(10 s), last_error_code=provider_5xx
  W2->>P: claim J (attempts=2)
  W2->>X: send (same key)
  Note over W2: process killed before completion
  P->>P: reaper: lease expired → J queued (attempts stays 2)
  W1->>P: claim J (attempts=3)
  W1->>X: send (same key) → provider returns the original result, no second email
  W1->>P: J → succeeded (completion guarded by locked_by)
  Note over P: at attempts = max with a failure: J → dead, alert, operator requeue
```

### 8.3 Idempotency layers

1. **Enqueue**: `UNIQUE (kind, dedupe_key)`; the business transaction and the
   job commit together.
2. **Execution**: completion is guarded by `locked_by` and `status`; a stale
   worker's completion updates zero rows and is discarded.
3. **Database effects**: written in the completion transaction, or keyed by
   the job id with a unique constraint.
4. **External effects**: provider idempotency key = job id (Resend keeps keys
   24 h, max 256 characters — documented); for providers without keys, the
   handler records an "attempt started" marker and checks provider state
   before re-sending where the provider allows it, otherwise documents the
   duplicate risk for that kind.

Exactly-once is not claimed. The guarantee is: every enqueued job runs at
least once or ends in `dead`/`cancelled`, and each documented effect is
applied at most once.

### 8.4 Timeouts

`timeout(kind)` < `lease(kind)`; defaults: email 30 s / lease 90 s,
maintenance 5 min / 15 min, AI (future) per kind up to 15 min / 45 min.
Inside handlers, DB statements use the worker's `statement_timeout`.

### 8.5 Dead jobs and operator actions

- `dead` jobs are kept 30 days (succeeded: 7 days; cancelled: 7 days).
- Operator commands (`python -m packly.runtime.jobs.ops`): `list --status
  dead`, `show <id>`, `requeue <id>` (attempts reset; audited
  `job.requeued`), `cancel <id>`, `purge`. A staff UI is later (Phase 2.7's
  `StaffAccess` exists then; a read-only staff endpoint can be added).
- Alert on any new dead job (section 10.5).

### 8.6 Recovery after crashes and deployments

| Event | Behaviour |
|---|---|
| Worker killed mid-job | Lease expires; reaper requeues; next attempt uses the same idempotency key |
| Deployment (rolling) | SIGTERM → drain; unfinished jobs retried by new workers; schema changes follow expand/contract so old and new workers coexist |
| API crash after commit | Job is committed; worker runs it |
| API crash before commit | Neither change nor job exists (atomic) |
| NOTIFY lost (listener reconnecting) | Poll interval picks the job up |
| PostgreSQL restart | Workers reconnect with backoff; running jobs' completions fail and leases expire; jobs retried |
| Redis outage | Jobs needing limiters/breakers fail transiently and retry; others run |
| Poison job (always crashes) | Bounded by `max_attempts` → dead; never blocks other jobs (SKIP LOCKED) |

## 9. Email and notifications

### 9.1 Sign-in codes stay inline

OTP delivery keeps today's semantics: reserve quota → send → store the code
only after the provider accepted it. Queuing it would either store a code
before delivery (changing the approved Phase 1 security model) or make the
user wait on a queue. Phase 3 adds only metrics (`email_send_total{kind="otp",
outcome}`) and error tracking to that path.

### 9.2 Business email pipeline

```
email_messages
  id uuid pk, kind text (template name), to_user_id uuid null, to_address_hash text,
  organization_id uuid null, job_id uuid unique, status text
  (queued | sent | delivered | bounced | complained | failed | suppressed),
  provider_message_id text null, last_error_code text null,
  created_at, sent_at, updated_at
email_suppressions
  address_hash text pk, reason text (bounce | complaint), created_at
webhook_events
  provider text, event_id text, received_at; pk (provider, event_id)
```

- The address itself is not stored in `email_messages`: the handler resolves
  it at send time from `to_user_id` (users can change email; a revoked
  recipient gets nothing). For recipients without an account (none exist in
  Phase 2's in-app invitation model) a separate encrypted column is a later
  decision.
- `email.send` handler: load message → check suppression and preferences →
  render template (code-owned, no user HTML) → Resend with `Idempotency-Key:
  email:<message id>` → record `sent` and provider id in the completion
  transaction.
- `POST /v1/webhooks/resend`: verifies the Svix signature headers over the
  raw body with `RESEND_WEBHOOK_SECRET`, rejects timestamps older than 5
  minutes, stores the event id (duplicate deliveries ignored), updates the
  message status; `email.bounced` (permanent) and complaints add a
  suppression. Excluded from CSRF (no cookie, signature-authenticated) and
  rate limited per IP.
- Transactional security mail (sign-in, ownership changes) is never
  suppressible by preferences; only by hard bounces.

### 9.3 In-app notifications (scope Q5)

```
notifications
  id uuid7 pk, user_id fk, organization_id fk null, kind text, payload jsonb (ids only),
  created_at, read_at null; index (user_id, created_at desc) and partial (user_id) where read_at is null
notification_preferences
  user_id fk, category text, email_enabled bool; pk (user_id, category)
```

API: `GET /v1/me/notifications?after&limit`, `POST
/v1/me/notifications/{id}/read`, `POST /v1/me/notifications/read-all`,
`GET/PUT /v1/me/notification-preferences`. A notification references an
organization only if the user is still a member when it is read (filtered
in the query). Frontend: header bell with unread count (polling every 60 s
and on focus), list panel, preferences section.

## 10. Observability

### 10.1 Logging

- One configuration for structlog and the standard library
  (`structlog.stdlib.ProcessorFormatter`), so every line is JSON with
  `timestamp`, `level`, `logger`, `event`, `request_id` or `job_id`.
- Redaction processor (last before rendering): drops or masks keys
  `authorization`, `cookie`, `set-cookie`, `token`, `refresh_token`,
  `access_token`, `code`, `otp`, `password`, `api_key`, `secret`; masks
  email-shaped values with the existing `mask_email`; truncates long strings.
- Existing logging-policy tests (Step 2.1 T19) extend to worker logs.

### 10.2 Correlation

`X-Request-ID` → `correlation_id` on every job enqueued by that request →
bound in the worker's log context and sent as a tag to error tracking and as
the `X-Request-ID` on outbound provider calls (where accepted). Jobs enqueued
by jobs inherit the parent's correlation id.

### 10.3 Metrics (Prometheus exposition, internal port)

| Metric | Labels |
|---|---|
| `http_requests_total`, `http_request_duration_seconds` | method, route template, status class |
| `jobs_enqueued_total` | kind, queue |
| `jobs_finished_total` | kind, outcome (succeeded/retried/dead/cancelled) |
| `job_duration_seconds` | kind |
| `jobs_queued`, `jobs_running`, `jobs_dead` (gauges, sampled every 15 s by one worker) | queue, kind |
| `jobs_oldest_queued_age_seconds` | queue |
| `worker_heartbeat_age_seconds` | worker |
| `email_send_total` | kind, outcome |
| `provider_calls_total`, `provider_call_duration_seconds`, `circuit_breaker_open` | provider, outcome |
| `rate_limited_total` | limiter |

No user ids, organization ids, emails or paths with ids as labels
(cardinality and privacy).

### 10.4 Error tracking

Sentry-compatible SDK (works with Sentry SaaS and self-hosted GlitchTip —
Q3), initialised only when `ERROR_TRACKING_DSN` is set; `send_default_pii=False`;
`before_send` runs the same redaction; tags: `request_id`/`job_id`, `kind`,
`app_env`, release (image digest). Captures unhandled API errors and
dead/unclassified job failures.

### 10.5 Health and alerting

- Worker exposes `/healthz` (loop alive) and `/readyz` (DB reachable and the
  LISTEN connection open) on its internal port; container healthcheck uses it.
- API `/readyz` unchanged.
- Alert rules (documented, wired when hosting exists, Q4):
  any new `dead` job; `jobs_oldest_queued_age_seconds{queue="email"} > 300`;
  no worker heartbeat for 2 minutes; 5xx rate > 2 % for 5 minutes;
  `email_send_total{outcome="failed"}` rate spike; breaker open > 10 minutes;
  readiness failing.
- Dashboard panels: request rate/latency/errors; queue depth and oldest age
  per queue; job outcomes per kind; worker count and heartbeat age; email
  outcomes; provider latency and breaker state.

## 11. Rate limiting and operational protection

| Protection | Design |
|---|---|
| IP limits (TD1) | Replace slowapi's synchronous storage with async Lua fixed/sliding-window limiters on the existing async client; same limits and responses; `limiter.enabled` semantics preserved for tests (Q6) |
| Auth/abuse | Unchanged (OTP quotas, refresh limits, CSRF); webhook endpoint per-IP limit + signature |
| Per-tenant quotas | New submissions that enqueue expensive work (AI operations, bulk emails) count against per-organization daily quotas (Redis Lua, like `user_limits`) and are refused with 429 `quota_exceeded` + `Retry-After` |
| Worker concurrency | Section 7.5 |
| External APIs | Shared provider client: connect/read/total timeouts, retries only through jobs (no in-call retry loops), circuit breaker per provider in Redis (open after N consecutive transient failures, half-open probe), honour `Retry-After` |
| Database | `statement_timeout` (API 10 s, worker 60 s default, per-kind override) and `lock_timeout` (API 5 s, worker 10 s) set per connection; session refresh/revocation paths documented to fail closed on timeout (no token issued) |
| Request size | Middleware rejects bodies over 1 MiB on JSON routes (413), before parsing |
| Job payload | ≤ 8 KiB CHECK; large inputs referenced by id |

## 12. Long-running and AI workloads

This section separates two things on purpose:

- **Runtime foundations (Phase 3, built and tested):** the operation
  contract, job chains with checkpoints, the provider client, per-tenant
  budgets, usage accounting, queue isolation, cancellation.
- **AI product features (later phases, designed only as consumers here):**
  document ingestion, extraction, embeddings, indexing, factory matching and
  ranking. Phase 3 must make them possible without re-architecture; it does
  not build them, choose their models or define their business rules.

### 12.1 Operation contract (Phase 3)

`POST` endpoints that start long work return `202 Accepted` with
`{operation_id, status_url}`. `GET /v1/operations/{id}` (member of the job's
organization, checked like `OrgAccess`; otherwise 404) returns
`{id, kind, status, progress: {stage, done, total}, result, error_code,
created_at, updated_at}`. `POST /v1/operations/{id}/cancel` for owners where
the kind allows it: a queued job becomes `cancelled`; a running job gets a
cancellation flag that the handler checks between checkpoints (cooperative,
never a killed transaction). The operation **is** the parent job row (no
second table). `result` holds only small, safe summaries (counts, ids);
large outputs live in their own tables.

### 12.2 Future AI workloads and the runtime each needs

| Workload (later phase) | Shape | Runtime need from Phase 3 | Notes for the later design |
|---|---|---|---|
| **Document ingestion** (factory catalogues, spec sheets, RFQ attachments) | Upload → store → parse; seconds to minutes per file | `ai` queue, operation contract, payload by reference (document id), per-tenant quota, size limits before enqueue | Needs object storage (not in Phase 3, Q7): files never go into job payloads or PostgreSQL rows; malware scanning and file-type allow-list belong to that phase |
| **Extraction** (structured capability data from documents) | One or many provider calls per document; may be partial | Provider client (timeouts, breaker, `Retry-After`, budget), checkpoints keyed `(document_id, stage, version)`, permanent vs transient errors | Extracted fields are suggestions until a person confirms them (product rule to decide later); prompt-injection-resistant handling of document text |
| **Embeddings** | Batch calls, idempotent per `(entity, model_version)` | Batching inside a job, per-provider concurrency limits, usage accounting | `capabilities.embedding vector(1024)` exists; a model change means a new version column or table and a backfill job, never in-place mixing of models |
| **Indexing** | Build or refresh vector indexes | `maintenance`-class long job with progress; `CREATE INDEX CONCURRENTLY` runs outside a transaction, so it is a migration/operator task, not a normal job | pgvector HNSW indexes support `vector` up to 2,000 dimensions (1024 fits); memory and build time are sized with real data |
| **Matching / ranking** | Interactive query: a buyer's need → ranked factories | **Not a job.** Runs in the request with a statement timeout and a latency budget; only pre-computation (embeddings, features) is asynchronous | Filtered vector search over tenant-visible factories; ranking logic, explanations and fairness are product decisions for that phase |

### 12.3 Pipeline pattern (Phase 3 provides; later phases use)

```mermaid
flowchart LR
  U[Upload accepted<br/>202 + operation id] --> P[document.parse]
  P --> X[document.extract]
  X --> E[capability.embed<br/>batch]
  E --> I[index.refresh<br/>if needed]
  P & X & E -. progress .-> O[(parent job:<br/>operation status)]
  X -. provider call .-> AIP[AI provider]
  E -. provider call .-> AIP
```

- Each stage is its own job kind with its own `max_attempts`, timeout and
  queue; a stage enqueues the next one in its completion transaction
  (exactly once: `dedupe_key = "<document_id>:<stage>:<version>"`).
- Each stage writes its output keyed by `(document_id, stage, version)`, so
  a retry overwrites instead of duplicating, and a re-run with a new
  model version leaves the old output intact until switched.
- The parent job aggregates child progress; cancelling the parent stops
  enqueueing further stages and marks queued children cancelled.

### 12.4 Provider calls (Phase 3)

All AI calls go through the provider client (section 11): per-call timeout,
breaker, per-tenant quota, cost accounting row `provider_usage(organization_id,
provider, model, units, cost_estimate, job_id, created_at)` written in the
completion transaction. Model/provider timeouts and 5xx/429 are transient up
to `max_attempts`; content-policy or invalid-input responses are permanent.
Prompts and model outputs are never logged; only sizes, ids and outcome
codes. Provider credentials are settings (`SecretStr`), validated at start
like `RESEND_API_KEY`.

### 12.5 Isolation of expensive work

- A dedicated `ai` queue served by its own worker process(es), so slow or
  failing AI work never delays email or maintenance.
- Per-tenant running limit in the claim query (7.5) and per-tenant daily
  quotas (11), so one organization cannot exhaust shared capacity.
- A global kill switch: stopping the `ai` workers pauses all AI spend
  without affecting the API or other queues; queued jobs wait.

### 12.6 What Phase 3 delivers for AI

The runtime pieces above, plus one **test-only** job kind that exercises a
full long operation (multi-stage chain, progress, cancel, timeout, retry,
checkpoint overwrite) and a fake provider for tests. No provider SDK, no
object storage, no embeddings written, no matching. Choosing a provider,
object storage and the ingestion pipeline are a later phase (Q7).

## 13. Security and tenant isolation

| Requirement | Mechanism | Test |
|---|---|---|
| Payloads contain no secrets, tokens, codes or email addresses | Pydantic payload models per kind (ids, enums, small numbers); CHECK on size; review rule | unit: models reject extra fields; log/payload scan test |
| Handlers re-check authority | Each handler re-reads membership/role/object state in its transaction; "no longer allowed" → `succeeded(skipped)` or `dead(permanent)` per kind | integration: remove membership between enqueue and run |
| Operations readable only by the organization's members | `GET /v1/operations/{id}` filters by `organization_id` + live membership; unknown and foreign ids both 404 | security: guessed-id tests (as Step 2.5 15.2) |
| Tenant fairness | Per-tenant running limit and quotas (7.5, 11) | concurrency test with two tenants |
| Webhooks authentic and not replayable | Svix signature over raw body, 5-minute timestamp window, event-id dedupe | invalid signature, old timestamp, duplicate id |
| Operator actions audited | `job.requeued`, `job.cancelled` audit actions (system actor or staff user) | audit assertions |
| Logs and errors redacted | Shared redaction processor | extend T19 to worker and error-tracking `before_send` |
| Least privilege | Worker uses the same DB role initially; a separate role without DDL rights is documented for hosting | doc review |
| Deleting an organization | `jobs.organization_id ON DELETE CASCADE`; running jobs fail permanently on re-check | integration |

RLS remains deferred (Phase 2 plan decision) — jobs are scoped by explicit
queries like every other table.

## 14. API and frontend implications

| Change | Detail |
|---|---|
| New endpoints | `/v1/operations/{id}`, `/v1/operations/{id}/cancel`, `/v1/webhooks/resend`, notifications endpoints (Q5) |
| New error codes | `quota_exceeded` (429), `operation_not_cancellable` (409), `payload_too_large` (413) |
| OpenAPI | Regenerated; `api:check` covers it; characterization route snapshot updated |
| Frontend | `useOperation(id)` hook (TanStack Query polling with backoff 1 s → 10 s, stops on terminal state); `OperationStatus` component (progress, failure message in Arabic, retry button where allowed); notification bell and list (Q5); Arabic messages for new codes |
| CSRF | Webhook path excluded from `AuthCsrfMiddleware`'s guarded set only by an explicit, tested allow-list |

## 15. Decision log and open questions

### 15.1 Decisions proposed (approve or change)

| # | Decision | Recommendation | Rejected alternatives |
|---|---|---|---|
| D3.1 | Queue | In-house PostgreSQL job table (5.1) | Procrastinate, arq, Celery, Dramatiq, Taskiq/SAQ |
| D3.2 | Process model | One image, API + worker processes; uvicorn `--workers` for the API | Gunicorn + Uvicorn workers (extra layer, no benefit for this stack); separate worker image |
| D3.3 | Wake-up | LISTEN/NOTIFY + 2 s poll | Poll only (latency); NOTIFY only (lossy) |
| D3.4 | Leases and heartbeats | `lease_until` + heartbeat + reaper | Holding row locks for the whole job (long transactions, pool exhaustion); advisory locks (lost on connection drop, invisible to SQL monitoring) |
| D3.5 | Retry policy | Exponential + full jitter, classified errors, per-kind max | Fixed delay; infinite retries |
| D3.6 | Periodic jobs | In-code schedules + unique slot keys | cron container; leader election |
| D3.7 | Email | Queue business email with provider idempotency; OTP inline | Queue OTP too |
| D3.8 | Metrics | Prometheus exposition | OpenTelemetry collector now (more moving parts before hosting exists) — revisit with hosting |
| D3.9 | Error tracking | Sentry-compatible SDK, DSN-gated | Logs only |
| D3.10 | IP limiting | Async Lua limiters replacing slowapi storage | Keep slowapi (TD1 remains) |
| D3.11 | DB timeouts | Per-connection statement and lock timeouts | None (R4 remains) |
| D3.12 | Operations | Job row is the operation | Separate operations table |
| D3.13 | Retention | succeeded/cancelled 7 days, dead 30 days, email log 180 days, webhook events 30 days | Keep forever |

### 15.2 Open questions that need your decision

| # | Question | Options | Recommendation |
|---|---|---|---|
| **Q1** | Should Phase 3 add an email notification for new invitations (the first real producer of `email.send`)? Step 2.6 ships in-app only, per the plan | add in Step 3.5 (preference-controlled) / keep in-app only | **Add in 3.5**, opt-out per user; it proves the pipeline end to end with a real business event |
| **Q2** | Build the queue in-house or adopt Procrastinate? | in-house (D3.1) / Procrastinate + psycopg | **In-house** |
| **Q3** | Error-tracking vendor | Sentry SaaS (paid above free tier) / self-hosted GlitchTip (ops burden) / none until hosting | **Sentry-compatible SDK now, DSN optional; vendor chosen with hosting** |
| **Q4** | Metrics/alerting backend | Depends on hosting (managed Prometheus/Grafana, provider-native, self-hosted) | **Expose Prometheus metrics and document alert rules now; wire a backend with hosting** |
| **Q5** | In-app notifications and preferences in Phase 3, or email infrastructure only? | include (9.3, step 3.5) / defer to the feature phase that first needs them | **Include the backend and a minimal bell**; it is runtime infrastructure every later feature uses |
| **Q6** | Replace slowapi's synchronous limiter path (TD1)? Behaviour and limits stay identical | replace / keep | **Replace** |
| **Q7** | AI provider, object storage, ingestion pipeline | later phase | **Later phase**; Phase 3 ships the runtime and a fake provider only |
| **Q8** | The Resend webhook needs a public HTTPS URL | build and test now, enable with hosting / defer | **Build and test now** (signature tests need no hosting) |

## 16. Testing strategy

| Level | What | Where |
|---|---|---|
| Unit | backoff math and jitter bounds; error classification; payload models; redaction processor; schedule slot computation; limiter scripts (against test Redis) | `tests/runtime/` |
| Integration (real PostgreSQL, `packly_test`) | enqueue in a rolled-back transaction leaves no job; committed enqueue + NOTIFY; dedupe conflict returns the existing id; claim order (priority, run_at); completion guard; retention purge | `tests/runtime/test_jobs_*.py` |
| Concurrency (real commits, `packly_e2e`, opt-in like CI step 13) | N workers × M jobs: every job runs, none twice concurrently (asserted by an execution log with a unique constraint); concurrent duplicate enqueue → one job; lease expiry reclaim while the old worker is paused (gate pattern from Step 2.1 T9); heartbeat extension prevents reclaim; per-tenant running limit under contention | `tests/runtime/test_jobs_concurrency.py` (new CI step) |
| Failure injection | kill a worker task mid-handler (cancel) → retried with same idempotency key; DB connection dropped before completion; provider 500/429/timeout via `httpx.MockTransport`; Redis down for limiter/breaker; NOTIFY listener disconnected → poll still runs jobs; poison job → dead after max; SIGTERM drain with a long job | `tests/runtime/test_jobs_failures.py` |
| Email | idempotency header equals message id on every attempt; suppression honoured; webhook signature valid/invalid/stale/duplicate; status transitions; OTP path unchanged (existing tests) | `tests/notifications/` |
| Security | operations guessed-id 404; foreign-tenant notifications invisible; payload secret scan; CSRF allow-list only for the webhook; log/error redaction (T19 extended) | `tests/test_operations.py`, `tests/notifications/` |
| Migration | upgrade/downgrade/upgrade, drift check; constraints refuse invalid rows (status, payload size, running ⇔ lease) | existing CI steps + constraint tests |
| Frontend | `useOperation` polling/backoff/terminal states; notification bell; Arabic messages | vitest |
| Browser | one operation flow (test-only kind) and the notification bell, in all three browsers at the final gate only (browser-test policy) | `frontend/e2e/runtime.spec.ts` |
| Container | worker starts, reports healthy, drains on SIGTERM (scripted with Docker, like `verify-image.ps1`) | `scripts/verify-worker.ps1` |

## 17. Implementation roadmap

Risk: L/M/H. Complexity: S (≤ 1 day), M (2–4 days), L (≥ 5 days).
Every step: no weakened tests; OpenAPI and types regenerated when the API
changes; targeted tests while developing; full browser suite only at 3.9.

### Step 3.0 — Runtime foundations (logging, correlation, DB timeouts)

- **Scope:** unified structlog + stdlib JSON logging with redaction (TD2);
  correlation helpers; per-connection `statement_timeout`/`lock_timeout`
  (D3.11, TD3) with fail-closed handling in refresh/revocation paths; body
  size limit middleware.
- **Files:** `core/logging.py` → `runtime/observability/logging.py`,
  `core/db.py`, `core/middleware.py`, `main.py`, tests.
- **DB:** none (connection settings only). **API:** 413 `payload_too_large`.
  **Frontend:** message for 413.
- **Tests:** unit (redaction, JSON for stdlib records); integration
  (statement timeout raises a classified error; refresh under lock timeout
  issues no token); T19 extended. **CI:** none new.
- **Acceptance / DoD:** every log line JSON with request id; no forbidden
  value in any captured log; timeouts active on API connections; all suites
  green. **Risk:** M (timeouts touch every query). **Complexity:** M.
- **Rollback:** revert; no schema change.

### Step 3.1 — Jobs core

- **Scope:** `jobs`, `job_attempts`, `worker_heartbeats` (migration);
  `enqueue()`; registry with payload models; worker loop (claim, lease,
  heartbeat, timeout, completion guard, retries, dead, reaper); graceful
  shutdown; `python -m packly.worker`; operator commands; audit actions
  `job.requeued`, `job.cancelled`.
- **Files:** `runtime/jobs/*`, `worker.py`, `core/audit.py` (actions),
  migration, `docker-compose.yml` (worker service, profile `app`).
- **Tests:** unit, integration, concurrency, failure injection (16).
  **CI:** new step "Job concurrency and failure tests (packly_e2e)".
- **Acceptance / DoD:** concurrency suite proves no double execution and no
  lost job under kill/restart; dead and requeue paths audited; migration
  round trip; drift clean. **Risk:** H (core reliability). **Complexity:** L.
- **Rollback:** no producer uses jobs yet → revert code; downgrade drops the
  tables.

### Step 3.2 — Scheduling and maintenance jobs

- **Scope:** delayed jobs; periodic schedules with slot dedupe; maintenance
  kinds: reaper, job retention purge, used refresh-token and expired
  recovery cleanup (respecting Step 2.1 invariants: never delete the unused
  token or anything a live chain needs), expired idempotency keys.
- **Tests:** slot uniqueness under two schedulers; retention boundaries;
  refresh-token cleanup never breaks rotation/recovery (re-run Step 2.1
  recovery tests after cleanup). **Risk:** M. **Complexity:** M.
- **Rollback:** disable schedules by configuration; revert.

### Step 3.3 — Observability

- **Scope:** metrics registry and internal ports (API, worker); queue gauges;
  HTTP metrics middleware; worker health endpoints; error-tracking init
  (DSN-gated) with redaction; alert rules and dashboard spec in
  `docs/operations/`.
- **Tests:** metrics present with bounded labels; no PII in labels; error
  tracking `before_send` redaction; worker health reflects LISTEN state.
- **Risk:** L. **Complexity:** M. **Rollback:** configuration (DSN unset,
  port closed) or revert.

### Step 3.4 — Email delivery pipeline

- **Scope:** `email_messages`, `email_suppressions`, `webhook_events`;
  templates; `email.send` handler with provider idempotency; Resend webhook
  with signature verification; suppression; OTP metrics. Settings
  `RESEND_WEBHOOK_SECRET` (required in production when Resend is selected).
- **Tests:** section 16 email rows; failure injection with MockTransport.
- **Risk:** M. **Complexity:** M. **Rollback:** no business producer until
  3.5/2.6 → revert; downgrade drops tables.

### Step 3.5 — Notifications (if Q5 = include)

- **Scope:** `notifications`, `notification_preferences`; inbox and
  preferences API; enqueue helper `notify(user, kind, …)` that writes the
  in-app row and, per preference, an email job; frontend bell, list,
  preferences; Arabic copy.
- **Tests:** tenant filtering; preference effect; unread counts;
  vitest; browser test at 3.9. **Risk:** M. **Complexity:** M–L.

### Step 3.6 — Rate limiting and provider protection

- **Scope:** async limiters replacing slowapi storage (Q6) with identical
  limits/headers; per-tenant quota helper; circuit breaker; provider client
  base (timeouts, `Retry-After`, metrics).
- **Tests:** existing rate-limit tests unchanged and green; new limiter
  atomicity under concurrency; breaker state machine; Redis-down behaviour
  (503 for HTTP, transient for jobs). **Risk:** M (touches auth paths).
  **Complexity:** M.

### Step 3.7 — Long-running operations

- **Scope:** `/v1/operations/{id}` and cancel; progress API for handlers;
  per-tenant running limit in the claim; test-only long job kind and fake
  provider; frontend `useOperation` + `OperationStatus`.
- **Tests:** guessed-id 404; progress/cancel/timeout/retry flows; two-tenant
  fairness; vitest. **Risk:** M. **Complexity:** M.

### Step 3.8 — Deployment and operations

- **Scope:** worker service in Compose (dev) and a documented production
  topology (API ×N, worker per queue); image entry points; worker container
  verification script; runbooks (`docs/operations/`): deploy order
  (migrate → workers → API), drain, dead-job triage, provider outage,
  backlog, key rotation for webhook secret; README/PROGRESS.
- **Tests:** container script; docs review. **Risk:** L. **Complexity:** S–M.

### Step 3.9 — Phase 3 completion gate

- **Scope:** full failure-injection and concurrency suites; security review
  (sections 13 and 11); characterization/route inventory update; the one
  full three-browser run; CI green on the PR; PROGRESS with real evidence.
- **Acceptance:** section 20. **Risk:** L. **Complexity:** S.

### 17.1 Order, dependencies and parallel work

```mermaid
flowchart LR
  S0[3.0 foundations] --> S1[3.1 jobs core]
  S1 --> S2[3.2 scheduling]
  S1 --> S3[3.3 observability]
  S0 --> S3
  S1 --> S4[3.4 email]
  S4 --> S5[3.5 notifications]
  S0 --> S6[3.6 limits/providers]
  S1 --> S7[3.7 operations]
  S6 --> S7
  S2 & S3 & S5 & S7 --> S8[3.8 deployment/ops]
  S8 --> S9[3.9 gate]
```

Parallelizable after 3.1: {3.2, 3.3, 3.4}, and 3.6 any time after 3.0.
Delivery: one PR per step (3.0–3.8), each merged only with green CI; 3.9 is
the closing PR. Every PR records its evidence in `PROGRESS.md`.

### 17.2 Testing and delivery gates per PR

1. Targeted tests for the step pass locally; backend, frontend, lint, types,
   migrations, API check pass.
2. Concurrency/failure suites for jobs pass when the step touches jobs.
3. No browser run unless the step changes browser-visible behaviour
   (targeted spec in one browser); the full three-browser run happens once
   at 3.9 (CI still runs its browser job on every PR).
4. CI green; merge; `origin/main` verified.

## 18. Risk register

| # | Risk | Type | Likelihood / impact | Mitigation | Rollback |
|---|---|---|---|---|---|
| R1 | Bug in in-house claim/lease logic causes double execution or lost jobs | Technical | M / H | Small core, gate-based concurrency tests, completion guard, idempotent effects | Revert step; jobs table is additive |
| R2 | Job table bloat or claim-index degradation | Technical | L / M | Retention purge, narrow rows, partial indexes, autovacuum note, `job_attempts` purged with jobs | Purge manually; tune retention |
| R3 | Statement/lock timeouts break existing flows | Technical | M / M | Generous defaults, per-path overrides, full suite incl. concurrency suites | Configuration (raise or disable) |
| R4 | NOTIFY storms or listener loss | Technical | L / L | Wake-up only; poll fallback; coalesce wake-ups | None needed |
| R5 | Duplicate emails across attempts > 24 h apart (provider key expiry) | Technical | L / M | `max_attempts` × cap well under 24 h for email kinds; message status check before send | — |
| R6 | Worker runs stale code during rolling deploys | Operational | M / M | Expand/contract migrations; payload versioning per kind; unknown kind → retry later, then dead | Redeploy |
| R7 | No hosting/monitoring backend yet: alerts not wired | Operational | H / M | Metrics and rules ready; Q3/Q4 decided with hosting | — |
| R8 | Operators lack a UI for dead jobs | Operational | M / L | CLI ops; staff UI after 2.7 | — |
| R9 | Payload or log leaks PII/secrets | Security | L / H | Payload models, CHECK size, redaction, tests | Purge affected rows/logs |
| R10 | Cross-tenant operation/notification read | Security | L / H | Explicit org filter + membership, guessed-id tests | Hotfix |
| R11 | Webhook forgery/replay | Security | L / M | Signature, timestamp window, event-id dedupe | Rotate secret |
| R12 | Handler acts on revoked authority | Security | M / M | Mandatory re-check in handler template; test per kind | — |
| R13 | Error-tracking SaaS cost or data residency | Cost/compliance | M / L | DSN-gated; scrubbing; self-host option | Unset DSN |
| R14 | Future AI spend runaway | Cost | M / H | Per-tenant quotas, budget table, breaker, per-queue concurrency | Pause AI queue (stop its worker) |
| R15 | Replacing slowapi changes limit behaviour | Technical | M / M | Existing rate-limit tests unchanged; side-by-side comparison tests | Revert 3.6 |
| R16 | Phase 3 delays Phase 2 completion | Delivery | L / M | Decided 2026-12-06: Phase 2 delivery (Track A) is never blocked by this design; implementation starts only after Phase 2 is complete and this plan is approved | — |

## 19. Rollback strategy

- Every migration is additive and has a tested downgrade; no existing table
  changes shape in Phase 3 (only new tables and new audit actions, which
  extend the allowed-action CHECK).
- Producers are introduced after their infrastructure (3.1 before 3.4/3.5),
  so each step can be reverted without stranding work; queued jobs of a
  removed kind fail permanently and are visible as dead.
- Runtime switches: `JOBS_ENABLED` (API stops enqueueing optional work),
  per-queue worker processes can be stopped independently, DSN and metrics
  ports are configuration.
- Deploy order: migrate → start new workers → start new API → stop old
  workers/API; rollback reverses it.

## 20. Phase 3 definition of done

1. Steps 3.0–3.8 merged with green CI; 3.9 gate passed.
2. Jobs: concurrency, failure-injection and crash-recovery suites pass in CI;
   no double execution and no lost job demonstrated.
3. Email: provider idempotency, suppression and signed webhooks tested;
   OTP behaviour unchanged.
4. Observability: JSON logs with correlation everywhere, metrics exposed,
   error tracking ready (DSN-gated), alert rules and dashboards documented.
5. Protection: async limiters (if Q6), DB timeouts, per-tenant quotas,
   breaker, body limit — all tested.
6. Operations API and frontend pattern shipped with tests (and
   notifications if Q5).
7. Migrations verified (round trip, drift); OpenAPI and types current.
8. Full three-browser suite passed once at the gate; CI browser job green.
9. Deployment, operations runbooks, known limitations and `PROGRESS.md`
   complete and accurate.
