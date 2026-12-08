# Phase 3: adversarial review of Steps 3.0–3.2

Date: 2026-12-07. Scope: logging and redaction, job delivery, audit and
migrations, scheduling. Every finding below has a regression test.

## Delivery semantics (stated once, binding for every job kind)

**At least once.** A handler can run more than once for the same job:

- after a crash between the handler's side effect and the completion
  transaction;
- after its lease expires (stalled process, long GC, network partition) and
  another worker reclaims it;
- after a database error while writing the completion.

**Exactly-once execution is not provided and must never be claimed.**
Handlers must be idempotent: provider idempotency keys (`email:<message id>`),
upserts keyed by the job or business id, and re-checking state in their own
transaction.

What *is* guaranteed:

- a job's state transitions are written only by its current owner (every
  `UPDATE` is guarded by `locked_by` and `status = 'running'`);
- a worker that lost ownership cannot complete, retry, extend or overwrite
  the job;
- every job ends `succeeded`, `dead` or `cancelled`, or is retried.

## Findings and fixes

| # | Area | Finding | Fix | Test |
|---|---|---|---|---|
| R1 | Jobs | A queued job with `cancel_requested` (cancel requested while running, then retried, released or reaped) was never claimed and stayed `queued` forever | The reaper sweep closes such jobs as `cancelled`; a failing handler with a cancel request is not retried | `test_cancelled_queued_job_is_closed_not_left_queued`, `test_failed_job_with_cancel_requested_is_not_retried`, `test_expired_lease_with_cancel_requested_ends_cancelled` |
| R2 | Jobs | A handler that finished its work was recorded `cancelled` if a cancel arrived meanwhile: misleading, because its effects happened | Success is recorded as `succeeded`. Cancellation is cooperative: the handler checks `ctx.cancel_requested()` and raises `JobCancelled` | `test_finished_work_is_succeeded_even_if_cancel_arrived`, `test_cooperative_cancel_ends_cancelled` |
| R3 | Jobs | A non-JSON-serialisable result raised outside the handler's error handling: the task died and the job stayed `running` until its lease expired, then re-ran forever | Serialisation is inside the guarded block; the failure is permanent (`result_not_serializable`). Results over 8 KiB are refused (`result_too_large`) | `test_unserializable_result_is_a_permanent_failure` |
| R4 | Jobs | A database error in the completion transaction escaped as an unretrieved task exception | Logged as `job_completion_failed`; the reaper recovers the job after its lease | `test_crash_after_the_handler_before_completion_reruns_the_job` |
| R5 | Jobs | The heartbeat interval (10 s default) could exceed a kind's lease | The worker beats at most every third of its shortest lease | `test_heartbeat_is_faster_than_the_shortest_lease` |
| R6 | Jobs | `requeue` of a dead job kept a stale `cancel_requested`, so the job would never run | `requeue` clears it | `test_requeue_clears_a_stale_cancel_request` |
| R7 | Correlation | A job enqueued with no request had no correlation id, so jobs it enqueued had none either | The worker binds `correlation_id = job's correlation id or its own id` | `test_jobs_inherit_the_request_correlation_id` |
| R8 | Logging | Secrets written as `name=value`, `name: value` or `name 'value'` inside free text (exception messages, query strings, positional log arguments) were not redacted | Inline secret-pair redaction for secret names; safe names (`status_code`, `error_code`, …) are kept | `test_inline_secret_pairs_are_redacted`, `test_safe_text_is_not_redacted`, exception tests for structlog and stdlib `exc_info` |
| R9 | Migrations | `b7e2a9c1d0f4` relied on Alembic's naming convention for constraint names; run in any other context (tests, tooling) it targeted the wrong name | Explicit final names (`op.f`) | `test_downgrade_then_upgrade_without_job_events` |
| R10 | Scheduling | A naive `now` produced a wrong slot silently | Refused; slots are always computed and keyed in UTC | `test_naive_time_is_refused`, `test_slots_are_utc_whatever_the_input_timezone` |

## Verified without change

- Ownership races: an old worker's heartbeat after reclaim does not extend
  the new owner's lease; its completion is discarded
  (`test_old_worker_heartbeat_cannot_extend_the_new_owners_lease`,
  `test_a_reclaimed_job_cannot_be_completed_by_the_old_worker`).
- Crash before the handler starts: reaped and re-run
  (`test_crash_before_the_handler_starts_is_recovered`); shutdown releases
  running jobs without counting the attempt.
- 3 workers × 40 jobs: every job ran once, with 40 attempt rows (no
  failures were injected, so no re-runs were expected).
- Schedulers in separate connection pools (4 engines × 3 calls): one job per
  slot.
- Retention boundaries (6/8 days; 29/31 days dead); purge is idempotent and
  reports counts in the job result.
- Audit: the application map equals the newest migration's map; the
  database refuses unknown actions and extra metadata keys; job audit rows
  are append-only; downgrade refuses while job audit events exist.
- Redaction is defence in depth: call sites still log ids and types, never
  values.
