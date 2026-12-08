# Observability (Phase 3, Step 3.3)

## Where things are exposed

| Process | Port | Paths | Default |
|---|---|---|---|
| API | `METRICS_PORT` on `METRICS_HOST` | `/metrics` | off (unset); host `127.0.0.1` |
| Worker | `--health-port` on `--health-host` | `/healthz`, `/readyz`, `/metrics` | `9101` on `127.0.0.1` |

These listeners are separate from the public application. They accept only
`GET` on fixed paths, ignore query strings and headers, close a client that
does not send its request within 5 seconds, and limit request headers to
8 KiB. **Never publish these ports to the internet.** In a container network,
bind them to the internal interface (`--health-host 0.0.0.0` or
`METRICS_HOST=0.0.0.0`) and publish nothing.

The public API keeps `/healthz` (liveness) and `/readyz` (database and
Redis), unchanged from Step 2.2.

## Worker health

- `/healthz` returns 200 while the claim loop has turned within
  `max(3 × poll interval, 10 s)`, and 503 when it has stalled.
- `/readyz` returns 200 when the loop is alive, the `LISTEN` connection is
  open and `SELECT 1` answers within 2 seconds; otherwise 503.

The container healthcheck uses `/healthz` (Step 3.8). A worker that is
alive but not ready still polls, so jobs keep running; readiness tells
operators that wake-ups are late.

## Metrics

Each process keeps its own in-memory registry (no dependency, no shared
state). Prometheus scrapes every process.

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | method, route (template), status_class |
| `http_request_duration_seconds` | histogram | method, route |
| `jobs_enqueued_total` | counter | kind, queue (counted before the caller commits) |
| `jobs_finished_total` | counter | kind, outcome: succeeded, retried, dead, cancelled, released, discarded |
| `job_duration_seconds` | histogram | kind |
| `jobs_reaped_total` | counter | (none) |
| `jobs` | gauge, sampled every 15 s | queue, kind, status (queued, running, dead) |
| `jobs_oldest_queued_age_seconds` | gauge, sampled | queue |
| `workers_live`, `worker_heartbeat_max_age_seconds` | gauge, sampled | (none) |
| `email_send_total` | counter | kind, outcome (Step 3.4) |
| `provider_calls_total`, `provider_call_duration_seconds` | counter, histogram | provider, outcome (Step 3.6) |
| `rate_limited_total` | counter | limiter (Step 3.6) |

### Privacy and cardinality rules (enforced in code)

- Label names are fixed per metric; passing any other label is an error.
- Label values that look like data are replaced by `other`: UUIDs, 16+ hex
  characters, 5+ digit numbers, anything with `@`, spaces, or more than 64
  characters.
- HTTP metrics use the matched route template
  (`/v1/organizations/{org_id}`); unmatched paths are `unmatched`.
- Queue gauges are counts and ages only. No payload, user, organization or
  error text reaches a metric.

## Alert rules (to wire when hosting exists)

| Alert | Expression (PromQL sketch) | For |
|---|---|---|
| New dead job | `increase(jobs_finished_total{outcome="dead"}[10m]) > 0` | 0 m |
| Email backlog | `jobs_oldest_queued_age_seconds{queue="email"} > 300` | 5 m |
| Any backlog | `jobs_oldest_queued_age_seconds > 900` | 10 m |
| No workers | `max(workers_live) == 0` or `max(worker_heartbeat_max_age_seconds) > 120` | 2 m |
| API errors | 5xx share of `http_requests_total` > 2 % | 5 m |
| Email failures | `increase(email_send_total{outcome="failed"}[15m]) > 5` | 0 m |
| Readiness | API `/readyz` or worker `/readyz` failing | 2 m |
| Lease churn | `increase(jobs_reaped_total[15m]) > 10` | 0 m |

## Dashboard panels

Request rate, latency (p50/p95) and errors by route; queue depth and oldest
age per queue; job outcomes per kind; job duration p95 per kind; live
workers and heartbeat age; email outcomes; provider latency and outcomes;
rate-limited requests by limiter.

## Error tracking

Deferred (decision Q3/D3.9): no vendor SDK is added until hosting is
chosen. Structured logs carry the same fields (`request_id`, `job_id`,
`correlation_id`, `kind`, error type) and are redacted by the shared
processor.

## Correlation

`X-Request-ID` → `request_id` in API logs → `correlation_id` on every job the
request enqueues → bound in the worker's log context with `job_id`. Jobs
enqueued by jobs inherit the parent's correlation id. A job enqueued with
no request uses its own id.
