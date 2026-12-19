"""Maintenance job kinds (Phase 3, Step 3.2, design D3.13).

Retention: succeeded and cancelled jobs 7 days, dead jobs 30 days (operators
need time to triage), stopped or silent worker heartbeats 1 day. Ended
sessions and expired refresh-recovery data are removed by the existing,
tested ``SessionService.cleanup`` (Step 2.1, design 14.4); this module only
schedules it.

Deletes run in bounded batches so a large backlog never holds long locks.
"""

from typing import Any

import structlog
from sqlalchemy import text

from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("jobs.maintenance")

SUCCEEDED_RETENTION_DAYS = 7
DEAD_RETENTION_DAYS = 30
HEARTBEAT_RETENTION_DAYS = 1
EMAIL_RETENTION_DAYS = 180
WEBHOOK_EVENT_RETENTION_DAYS = 30
NOTIFICATION_READ_RETENTION_DAYS = 90
NOTIFICATION_RETENTION_DAYS = 180
SESSION_RETENTION_DAYS = 30
BATCH = 1000
MAX_BATCHES = 50

_PURGE_JOBS = text(
    f"""
    DELETE FROM jobs WHERE id IN (
        SELECT id FROM jobs
        WHERE (status IN ('succeeded', 'cancelled')
               AND finished_at < now() - interval '{SUCCEEDED_RETENTION_DAYS} days')
           OR (status = 'dead'
               AND finished_at < now() - interval '{DEAD_RETENTION_DAYS} days')
        LIMIT {BATCH})
    """
)
_PURGE_HEARTBEATS = text(
    "DELETE FROM worker_heartbeats WHERE COALESCE(stopped_at, seen_at) "
    f"< now() - interval '{HEARTBEAT_RETENTION_DAYS} days'"
)


# Phase 7.2: a message whose send job ended without closing it (the job died
# by lease expiry or timeout on its last attempt, or was cancelled) or no
# longer exists would stay ``queued`` forever, never purged below. Close it as
# ``failed`` so it is visible and eventually removed. A message whose job is
# still alive is left alone (the handler's staleness guard closes it).
_CLOSE_ORPHANED_EMAILS = text(
    """
    UPDATE email_messages m
    SET status = 'failed', last_error_code = 'send_job_ended', updated_at = now()
    WHERE m.status = 'queued'
      AND m.created_at < now() - interval '1 hour'
      AND NOT EXISTS (
        SELECT 1 FROM jobs j
        WHERE j.kind = 'email.send' AND j.dedupe_key = 'email:' || m.id::text
          AND j.status IN ('queued', 'running'))
    """
)

# Email messages: finished ones only (a queued message is still owed a send).
_PURGE_EMAILS = text(
    "DELETE FROM email_messages WHERE status <> 'queued' "
    f"AND created_at < now() - interval '{EMAIL_RETENTION_DAYS} days'"
)
# Replays older than the signature tolerance (5 minutes) are already refused.
_PURGE_WEBHOOK_EVENTS = text(
    "DELETE FROM webhook_events "
    f"WHERE received_at < now() - interval '{WEBHOOK_EVENT_RETENTION_DAYS} days'"
)


_PURGE_NOTIFICATIONS = text(
    "DELETE FROM notifications WHERE (read_at IS NOT NULL AND read_at < now() - "
    f"interval '{NOTIFICATION_READ_RETENTION_DAYS} days') "
    f"OR created_at < now() - interval '{NOTIFICATION_RETENTION_DAYS} days'"
)


class NoPayload(JobPayload):
    pass


@job_kind(
    "maintenance.purge_jobs",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=300,
    lease_s=900,
)
async def purge_jobs(ctx: JobContext, _payload: NoPayload) -> dict[str, Any]:
    deleted = 0
    for _ in range(MAX_BATCHES):
        async with ctx.sessions() as session, session.begin():
            count = (await session.execute(_PURGE_JOBS)).rowcount  # type: ignore[attr-defined]
        deleted += count
        if count < BATCH:
            break
    async with ctx.sessions() as session, session.begin():
        workers = (await session.execute(_PURGE_HEARTBEATS)).rowcount  # type: ignore[attr-defined]
        orphaned = (await session.execute(_CLOSE_ORPHANED_EMAILS)).rowcount  # type: ignore[attr-defined]
        emails = (await session.execute(_PURGE_EMAILS)).rowcount  # type: ignore[attr-defined]
        events = (await session.execute(_PURGE_WEBHOOK_EVENTS)).rowcount  # type: ignore[attr-defined]
        notes = (await session.execute(_PURGE_NOTIFICATIONS)).rowcount  # type: ignore[attr-defined]
    log.info(
        "jobs_purged",
        jobs=deleted,
        heartbeats=workers,
        orphaned_emails=orphaned,
        emails=emails,
        webhook_events=events,
        notifications=notes,
    )
    return {
        "jobs": deleted,
        "heartbeats": workers,
        "orphaned_emails": orphaned,
        "emails": emails,
        "webhook_events": events,
        "notifications": notes,
    }


@job_kind(
    "maintenance.sessions_cleanup",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=300,
    lease_s=900,
)
async def sessions_cleanup(ctx: JobContext, _payload: NoPayload) -> dict[str, Any]:
    from packly.modules.identity.sessions import SessionService

    async with ctx.sessions() as session:
        deleted, cleared = await SessionService(session).cleanup(SESSION_RETENTION_DAYS)
    return {"sessions": deleted, "recoveries": cleared}


# Phase 5, Step 5.5 (PD5-31, PD5-55): idempotency responses are kept 7 days.
# The body is purged and the row kept as a permanent minimal tombstone (rows
# are never deleted), so a late retry answers idempotency_key_expired instead
# of executing again. A key without a stored response (status_code NULL)
# exists only inside its uncommitted business transaction and is never
# touched.
IDEMPOTENCY_RETENTION_DAYS = 7
IDEMPOTENCY_BATCH = BATCH  # rows per transaction (architecture section 6)
_PURGE_IDEMPOTENCY = text(
    f"""
    UPDATE idempotency_keys
    SET response_body = NULL, response_purged_at = now()
    WHERE id IN (
        SELECT id FROM idempotency_keys
        WHERE status_code IS NOT NULL
          AND response_purged_at IS NULL
          AND created_at < now() - interval '{IDEMPOTENCY_RETENTION_DAYS} days'
        ORDER BY created_at
        LIMIT :batch
        FOR UPDATE SKIP LOCKED)
    """
)


@job_kind(
    "maintenance.idempotency_cleanup",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=300,
    lease_s=900,
)
async def idempotency_cleanup(ctx: JobContext, _payload: NoPayload) -> dict[str, Any]:
    purged = 0
    for _ in range(MAX_BATCHES):  # a larger backlog continues on the next day
        async with ctx.sessions() as session, session.begin():
            count = (
                await session.execute(_PURGE_IDEMPOTENCY, {"batch": IDEMPOTENCY_BATCH})
            ).rowcount  # type: ignore[attr-defined]
        purged += count
        if count < IDEMPOTENCY_BATCH:
            break
    log.info("idempotency_responses_purged", keys=purged)
    return {"purged": purged}
