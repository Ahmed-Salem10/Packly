# Job worker: operations and recovery

The worker runs background jobs from the `jobs` table in PostgreSQL. It is the
API image with a different command and the same settings.

```
python -m packly.worker [--queues default,email,maintenance] [--concurrency 4]
                        [--drain-seconds 30] [--health-port 9101] [--health-host 127.0.0.1]
```

Locally: `docker compose --profile app up -d --build` starts `backend` and
`worker` (they share the `filedata` volume for file storage).

## Delivery semantics

**At least once.** A job can run more than once: its lease can expire while
it is still running (a long pause, a lost connection), and a worker can stop
after the work but before recording the result. Every handler is written to
be safe to repeat: email sends use a provider idempotency key, stages
overwrite their output, and state changes are guarded. Nothing here provides
exactly-once execution. See `docs/phase-3/review-3.0-3.2.md`.

## Deployment order

1. Run migrations as a one-off: `alembic upgrade head`. Never at startup.
2. Roll out the API.
3. Roll out the workers. A new job kind must be known to a worker before the
   API enqueues it; jobs of an unknown kind stay queued, they are not lost.

## Sizing and queues

| Queue | Jobs | Notes |
|---|---|---|
| `default` | general work | |
| `email` | `email.send` | behind the provider circuit breaker |
| `maintenance` | `maintenance.purge_jobs`, `maintenance.sessions_cleanup`, `files.purge` | scheduled; each run is claimed by one worker |
| `ai` | long operations | per-organization running limits (`max_running_per_org`) |

Scale by adding worker processes; claims use `FOR UPDATE SKIP LOCKED`, so
workers never take the same job. Each worker needs `concurrency + 2`
database connections (jobs, heartbeat, LISTEN).

## Health

| Endpoint (internal port 9101) | Meaning | Use |
|---|---|---|
| `/healthz` | the claim loop ran recently | liveness: restart when it fails |
| `/readyz` | `/healthz` + database reachable + LISTEN connected | alerting |
| `/metrics` | Prometheus text | scraping |

The port binds to loopback by default. Expose it only on an internal network
(`--health-host`), never publicly. Metrics never carry tenant ids, user ids,
payloads or addresses (`docs/operations/observability.md`).

## Graceful shutdown

On SIGTERM or SIGINT the worker stops claiming, lets running jobs finish for
`--drain-seconds`, then releases the jobs still running back to `queued`
without counting the attempt, and exits. Set the orchestrator's grace period
above the drain time (Compose: `stop_grace_period: 45s` for a 30 s drain). If
the process is killed instead, its leases expire and the reaper requeues
those jobs: they run again (at least once).

## Recovery runbook

| Symptom | Check | Action |
|---|---|---|
| `jobs_oldest_queued_seconds` rising | `workers_live`, worker logs | Start or restart workers; check `/readyz`. |
| Worker not ready, `worker_claim_failed` in logs | `/readyz`, database reachability | The worker keeps retrying (backoff up to 30 s) without exiting. Fix the database or network. |
| Worker process died | orchestrator restarts | Jobs it held return after their lease (and run again: at least once). |
| Jobs stuck `running` | `python -m packly.cli.jobs list --status running` | Wait for the lease to expire (the reaper requeues them); never edit rows by hand. |
| Many `dead` jobs | `python -m packly.cli.jobs show <id>` for `last_error_code` | Fix the cause, then `python -m packly.cli.jobs requeue <id>` (audited). |
| Job must not run | — | `python -m packly.cli.jobs cancel <id>`: queued jobs end now, running jobs at their next checkpoint (audited). |
| Emails deferred with `provider_circuit_open` | `circuit_breaker_open{provider="email"}`, provider status | Nothing: the breaker probes every 60 s and closes when the provider recovers. Deferrals do not use attempts, so messages wait out the outage. |
| Redis down | API `/readyz` | Rate-limited routes answer 503 (fail closed). The worker keeps running; the circuit breaker lets calls through. |
| PostgreSQL down | `/readyz` | Workers stay up and retry; nothing is lost (jobs live in PostgreSQL). |
| Files missing after a restore | logs for `file_object_missing` | See `docs/operations/file-storage.md` (back up the volume with the database). |

All CLI commands run in the same image with the production settings:
`docker compose --profile app run --rm worker python -m packly.cli.jobs list`.
