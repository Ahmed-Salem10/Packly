# Phase 3: Platform Runtime — implementation plan and decisions

Design: `docs/phase-3/design/phase-3-platform-runtime.md` (Stage A plan).
Branch `feat/phase-3-platform-runtime`, started from the Phase 2.8 PR head
`1efa514` and rebased onto the 2.8 merge commit once PR #10 merges.

Authorization (2026-12-07): implement the full Phase 3 scope now, without a
separate design approval; open a PR and wait for CI; **never merge without
the owner's explicit approval**; no deployment.

## Decisions taken (owner delegated; the design's recommendations)

| # | Decision |
|---|---|
| D3.1 / Q2 | In-house PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`, LISTEN/NOTIFY + poll) |
| D3.2 | One image; API and worker are separate processes (`python -m packly.worker`) |
| D3.3–D3.6 | Leases + heartbeat + reaper; exponential backoff with full jitter; in-code periodic schedules with unique slot keys |
| D3.7 / Q1 | Business email through `email.send` jobs with provider idempotency; OTP stays inline; invitation email added (opt-out preference) |
| D3.8 / Q4 | Prometheus text exposition; alert rules documented; no backend wired (no hosting yet) |
| D3.9 / Q3 | Error tracking deferred: no vendor SDK added until hosting is chosen; structured logs carry the same fields (avoids an unused dependency) |
| D3.10 / Q6 | Replace slowapi's synchronous Redis path with async limiters, same limits and responses |
| D3.11 | Per-connection `statement_timeout` / `lock_timeout` for API and worker; none for migrations |
| D3.12 | The job row is the long-running operation |
| D3.13 | Retention: succeeded/cancelled 7 d, dead 30 d, email log 180 d, webhook events 30 d |
| Q5 | In-app notifications included, with a minimal bell |
| Q8 | Resend webhook built and tested now; enabled with hosting |
| **Q7 (changed)** | **File storage abstraction is in scope** (owner's Phase 3 scope list): a `FileStorage` protocol with a local-volume backend, tenant-scoped `files` table, validated uploads (size, extension + magic bytes allow-list), authorized download, lifecycle (pending → available → deleted, purge job). Object storage (S3-compatible) is a second backend behind the same protocol, chosen with hosting. No AI parsing, no malware scanning (documented limitation) |

## Steps (one commit series per step, one PR for the phase)

| Step | Content |
|---|---|
| 3.0 | Log redaction and stdlib JSON logs; correlation context; DB statement/lock timeouts; request body size limit |
| 3.1 | Jobs core: tables, `enqueue()`, registry, worker (claim, lease, heartbeat, retries, dead, reaper, drain) |
| 3.2 | Scheduling and maintenance jobs (retention, token cleanup) |
| 3.3 | Metrics exposition and worker health |
| 3.4 | Email pipeline (messages, suppressions, webhook) |
| 3.5 | Notifications (inbox, preferences, bell) |
| 3.6 | Async rate limiting, provider protection |
| 3.7 | Long-running operations API and `useOperation` |
| 3.F | File storage |
| 3.8 | Deployment and operations docs, worker in Compose |
| 3.9 | Completion gate: full suites, security review, browsers, PROGRESS |

Progress against each step is recorded in `PROGRESS.md` with evidence only.
