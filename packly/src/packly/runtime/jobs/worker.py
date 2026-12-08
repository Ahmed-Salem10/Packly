"""The job worker (design 7.4, 8).

One worker process claims jobs from its queues with ``FOR UPDATE SKIP
LOCKED`` in a short transaction, runs each in its own task with a timeout and
a fresh session, extends leases while jobs run (heartbeat), and completes
each job in a transaction guarded by ``locked_by`` and ``status`` so a worker
that lost its lease can never complete a job another worker reclaimed.

Wake-up: ``LISTEN packly_jobs`` on a dedicated connection plus a poll
interval (NOTIFY is lost while no listener is connected).

Expired leases (a crashed worker) are reclaimed by :func:`reap_expired`,
which every worker runs on an interval; the statement is idempotent, so
several workers running it is harmless (deviation from design 7.4, which
scheduled the reaper as a maintenance job: one fewer moving part, and the
reaper keeps working when the scheduler does not).

Delivery semantics (design 8.3): AT LEAST ONCE. A handler may run more than
once for the same job -- after a crash between the handler's side effect and
the completion transaction, after a lost lease, or after a database error at
completion. Exactly-once execution is NOT provided; handlers must be
idempotent (provider idempotency keys, upserts keyed by the job or business
id, re-checking state in their own transaction). What IS guaranteed: a job's
final state is written once, by its current owner only (every transition is
guarded by ``locked_by`` and ``status``), and every job ends ``succeeded``,
``dead`` or ``cancelled`` or is retried.

Cancellation is cooperative: a queued job with ``cancel_requested`` is never
claimed and is closed as ``cancelled`` by the reaper sweep; a running handler
checks ``ctx.cancel_requested()`` and raises :class:`JobCancelled`. A
handler that finishes its work is recorded as ``succeeded`` even if a cancel
arrived meanwhile (its effects happened); a failing one is not retried.
"""

import asyncio
import contextlib
import functools
import json
import os
import random
import socket
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from packly.core.logging import bind_correlation
from packly.core.metrics import (
    JOB_DURATION,
    JOBS_BY_STATE,
    JOBS_FINISHED,
    JOBS_OLDEST_QUEUED,
    JOBS_REAPED,
    VERIFICATION_OLDEST,
    VERIFICATION_OPEN,
    WORKER_HEARTBEAT_AGE,
    WORKERS_LIVE,
)
from packly.runtime.jobs.enqueue import NOTIFY_CHANNEL
from packly.runtime.jobs.models import MAX_PAYLOAD_BYTES
from packly.runtime.jobs.registry import (
    REGISTRY,
    JobCancelled,
    JobContext,
    JobDeferred,
    JobKind,
    PermanentJobError,
    TransientJobError,
)

log = structlog.get_logger("jobs.worker")
VERSION = "1"

_CLAIM = text(
    """
    UPDATE jobs SET status = 'running', attempts = attempts + 1,
        locked_by = :worker,
        lease_until = now() + make_interval(
            secs => COALESCE((CAST(:leases AS jsonb) ->> kind)::float, :default_lease)),
        started_at = COALESCE(started_at, now())
    WHERE id IN (
        SELECT id FROM jobs
        WHERE status = 'queued' AND run_at <= now()
          AND queue = ANY(:queues) AND kind = ANY(:kinds)
          AND NOT cancel_requested AND attempts < max_attempts
        ORDER BY priority, run_at
        LIMIT :limit
        FOR UPDATE SKIP LOCKED)
    RETURNING id, kind, payload, attempts, max_attempts, organization_id,
              actor_user_id, correlation_id
    """
)
# Kinds with a per-organization running limit (Step 3.7, design 7.5). The
# transaction first takes a transaction-scoped advisory lock, so claims of
# limited kinds are serialized and the running counts below are exact. An
# organization at its limit is excluded from the scan (a flooding tenant
# cannot fill the scan window), and the window function stops one batch from
# claiming more than the remaining room of one organization.
_CLAIM_LOCK = text("SELECT pg_advisory_xact_lock(:key)")
_CLAIM_FAIR = text(
    """
    WITH candidates AS (
        SELECT j.id, j.kind, j.organization_id, j.priority, j.run_at
        FROM jobs j
        WHERE j.status = 'queued' AND j.run_at <= now()
          AND j.queue = ANY(:queues) AND j.kind = ANY(:kinds)
          AND NOT j.cancel_requested AND j.attempts < j.max_attempts
          AND (
            (CAST(:org_limits AS jsonb) ->> j.kind) IS NULL
            OR j.organization_id IS NULL
            OR (SELECT count(*) FROM jobs r
                WHERE r.status = 'running' AND r.kind = j.kind
                  AND r.organization_id = j.organization_id)
               < (CAST(:org_limits AS jsonb) ->> j.kind)::int)
        ORDER BY j.priority, j.run_at
        LIMIT :scan
        FOR UPDATE SKIP LOCKED),
    ranked AS (
        SELECT c.id, c.priority, c.run_at,
               (CAST(:org_limits AS jsonb) ->> c.kind)::int AS lim,
               c.organization_id,
               row_number() OVER (PARTITION BY c.kind, c.organization_id
                                  ORDER BY c.priority, c.run_at) AS rn,
               (SELECT count(*) FROM jobs r
                WHERE r.status = 'running' AND r.kind = c.kind
                  AND r.organization_id = c.organization_id) AS running
        FROM candidates c),
    chosen AS (
        SELECT id FROM ranked
        WHERE lim IS NULL OR organization_id IS NULL OR running + rn <= lim
        ORDER BY priority, run_at
        LIMIT :limit)
    UPDATE jobs SET status = 'running', attempts = attempts + 1,
        locked_by = :worker,
        lease_until = now() + make_interval(
            secs => COALESCE((CAST(:leases AS jsonb) ->> kind)::float, :default_lease)),
        started_at = COALESCE(started_at, now())
    WHERE id IN (SELECT id FROM chosen)
    RETURNING id, kind, payload, attempts, max_attempts, organization_id,
              actor_user_id, correlation_id
    """
)
_CLAIM_LOCK_KEY = 0x7061636B6C79  # "packly": claims of fairness-limited kinds
_ATTEMPT_START = text(
    "INSERT INTO job_attempts (job_id, attempt, worker_id) "
    "VALUES (:id, :attempt, :worker) "
    # A released attempt (shutdown) is not counted and is reused.
    "ON CONFLICT (job_id, attempt) DO UPDATE SET worker_id = EXCLUDED.worker_id, "
    "started_at = now(), finished_at = NULL, outcome = NULL, error_code = NULL"
)
_ATTEMPT_END = text(
    "UPDATE job_attempts SET finished_at = now(), outcome = :outcome, "
    "error_code = :code WHERE job_id = :id AND attempt = :attempt "
    "AND finished_at IS NULL"
)
_GUARD = "WHERE id = :id AND locked_by = :worker AND status = 'running'"
_SUCCEED = text(
    "UPDATE jobs SET status = 'succeeded', result = CAST(:result AS jsonb), "
    "lease_until = NULL, locked_by = NULL, finished_at = now() " + _GUARD
)
_DEAD = text(
    "UPDATE jobs SET status = 'dead', last_error_code = :code, "
    "last_error_at = now(), lease_until = NULL, locked_by = NULL, "
    "finished_at = now() " + _GUARD
)
_CANCELLED = text(
    "UPDATE jobs SET status = 'cancelled', lease_until = NULL, locked_by = NULL, "
    "finished_at = now() " + _GUARD
)
_RETRY = text(
    "UPDATE jobs SET status = 'queued', last_error_code = :code, "
    "last_error_at = now(), run_at = now() + make_interval(secs => :delay), "
    "lease_until = NULL, locked_by = NULL " + _GUARD
)
_RELEASE = text(
    "UPDATE jobs SET status = 'queued', run_at = now(), lease_until = NULL, "
    "locked_by = NULL, attempts = GREATEST(attempts - 1, 0) " + _GUARD
)
_DEFER = text(
    "UPDATE jobs SET status = 'queued', last_error_code = :code, "
    "last_error_at = now(), run_at = now() + make_interval(secs => :delay), "
    "lease_until = NULL, locked_by = NULL, attempts = GREATEST(attempts - 1, 0) "
    + _GUARD
)
_EXTEND = text(
    "UPDATE jobs SET lease_until = now() + make_interval(secs => :lease) "
    + _GUARD
    + " RETURNING cancel_requested"
)
_PROGRESS = text("UPDATE jobs SET progress = CAST(:progress AS jsonb) " + _GUARD)
_CANCEL_FLAG = text("SELECT cancel_requested FROM jobs WHERE id = :id")
_REAP = text(
    """
    WITH expired AS (
        SELECT id FROM jobs
        WHERE status = 'running' AND lease_until < now()
        FOR UPDATE SKIP LOCKED)
    UPDATE jobs j SET
        status = CASE WHEN j.attempts >= j.max_attempts THEN 'dead' ELSE 'queued' END,
        finished_at = CASE WHEN j.attempts >= j.max_attempts THEN now() END,
        run_at = now(), lease_until = NULL, locked_by = NULL,
        last_error_code = 'lease_expired', last_error_at = now()
    FROM expired WHERE j.id = expired.id
    RETURNING j.id, j.attempts, j.status
    """
)
# Queued jobs whose cancel was requested are never claimed: close them.
_SWEEP_CANCELLED = text(
    "UPDATE jobs SET status = 'cancelled', finished_at = now() "
    "WHERE status = 'queued' AND cancel_requested RETURNING id"
)
_REAP_ATTEMPTS = text(
    "UPDATE job_attempts SET finished_at = now(), outcome = 'lease_expired' "
    "WHERE job_id = ANY(:ids) AND finished_at IS NULL"
)


async def reap_expired(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Requeue (or kill at max attempts) running jobs whose lease expired."""
    async with sessions() as session, session.begin():
        rows = (await session.execute(_REAP)).all()
        if rows:
            await session.execute(_REAP_ATTEMPTS, {"ids": [r.id for r in rows]})
        swept = (await session.execute(_SWEEP_CANCELLED)).all()
    for row in swept:
        log.info("job_cancelled", job_id=str(row.id))
    for row in rows:
        log.warning("job_lease_expired", job_id=str(row.id), status=row.status)
    if rows:
        JOBS_REAPED.inc(len(rows))
    return len(rows)


_SAMPLE_STATES = text(
    "SELECT queue, kind, status, count(*) AS n FROM jobs "
    "WHERE status IN ('queued', 'running', 'dead') GROUP BY queue, kind, status"
)
_SAMPLE_OLDEST = text(
    "SELECT queue, EXTRACT(EPOCH FROM now() - min(run_at)) AS age FROM jobs "
    "WHERE status = 'queued' AND run_at <= now() GROUP BY queue"
)
_SAMPLE_WORKERS = text(
    "SELECT count(*) AS live, COALESCE(max(EXTRACT(EPOCH FROM now() - seen_at)), 0) "
    "AS oldest FROM worker_heartbeats WHERE stopped_at IS NULL "
    "AND seen_at > now() - interval '10 minutes'"
)

_SAMPLE_VERIFICATION = text(
    "SELECT kind, count(*) AS n, COALESCE(EXTRACT(EPOCH FROM now()"
    " - min(submitted_at)), 0) AS age FROM verification_requests"
    " WHERE status = 'submitted' GROUP BY kind"
)


async def sample_queue_metrics(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Refresh the queue gauges (design 10.3); counts only, no job data."""
    async with sessions() as session:
        states = (await session.execute(_SAMPLE_STATES)).all()
        oldest = (await session.execute(_SAMPLE_OLDEST)).all()
        workers = (await session.execute(_SAMPLE_WORKERS)).one()
        verification = (await session.execute(_SAMPLE_VERIFICATION)).all()
    JOBS_BY_STATE.replace(
        ({"queue": r.queue, "kind": r.kind, "status": r.status}, r.n) for r in states
    )
    JOBS_OLDEST_QUEUED.replace(({"queue": r.queue}, float(r.age)) for r in oldest)
    WORKERS_LIVE.set(workers.live)
    WORKER_HEARTBEAT_AGE.set(float(workers.oldest))
    counts = {r.kind: r.n for r in verification}
    VERIFICATION_OPEN.replace(
        ({"kind": kind}, counts.get(kind, 0)) for kind in ("review", "re_review")
    )
    VERIFICATION_OLDEST.set(max((float(r.age) for r in verification), default=0.0))


def default_worker_id() -> str:
    return f"{socket.gethostname()[:64]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


@dataclass
class _Running:
    task: asyncio.Task
    kind: JobKind
    attempt: int
    lost_lease: bool = False


@dataclass
class Worker:
    engine: AsyncEngine
    queues: tuple[str, ...] = ("default",)
    concurrency: int = 4
    poll_interval_s: float = 2.0
    heartbeat_interval_s: float = 10.0
    reap_interval_s: float = 30.0
    # Enqueue periodic slots (Step 3.2); on for workers serving maintenance.
    schedule_interval_s: float | None = None
    drain_s: float = 30.0
    worker_id: str = field(default_factory=default_worker_id)
    kinds: dict[str, JobKind] = field(default_factory=lambda: REGISTRY)
    rng: random.Random = field(default_factory=random.Random)

    def __post_init__(self) -> None:
        # A lease must be renewed well before it expires: beat at most every
        # third of the shortest lease this worker runs.
        shortest = min((k.lease_s for k in self.kinds.values()), default=90.0)
        self.heartbeat_interval_s = min(self.heartbeat_interval_s, shortest / 3)
        self.sessions = async_sessionmaker(
            self.engine, expire_on_commit=False, autoflush=False
        )
        self._running: dict[uuid.UUID, _Running] = {}
        self._wake = asyncio.Event()
        self._stopping = asyncio.Event()
        self.listening = False
        self.loop_tick = 0.0  # monotonic time of the last claim-loop pass

    # ───────────── public ─────────────
    def stop(self) -> None:
        """Stop claiming; :meth:`run` drains and returns."""
        self._stopping.set()
        self._wake.set()

    @property
    def running_count(self) -> int:
        return len(self._running)

    async def run(self) -> None:
        await self._register()
        listener = asyncio.create_task(self._listen(), name="jobs-listen")
        heartbeat = asyncio.create_task(self._heartbeat_loop(), name="jobs-heartbeat")
        reaper = asyncio.create_task(self._reap_loop(), name="jobs-reaper")
        scheduler = asyncio.create_task(self._schedule_loop(), name="jobs-schedule")
        log.info("worker_started", worker_id=self.worker_id, queues=list(self.queues))
        try:
            failures = 0
            while not self._stopping.is_set():
                self.loop_tick = asyncio.get_running_loop().time()
                try:
                    await self.run_once()
                    failures = 0
                except Exception as error:  # noqa: BLE001 - next tick retries
                    # PostgreSQL unreachable, a failover: keep the process and
                    # retry with backoff. /readyz reports the database state.
                    failures += 1
                    log.warning(
                        "worker_claim_failed",
                        error=type(error).__name__,
                        failures=failures,
                    )
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._stopping.wait(),
                            min(30.0, self.poll_interval_s * 2**failures),
                        )
                    continue
                self._wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), self.poll_interval_s)
        finally:
            await self._drain()
            for task in (listener, heartbeat, reaper, scheduler):
                task.cancel()
            await asyncio.gather(
                listener, heartbeat, reaper, scheduler, return_exceptions=True
            )
            await self._unregister()
            log.info("worker_stopped", worker_id=self.worker_id)

    async def run_once(self) -> int:
        """Claim as many jobs as there are free slots and start them."""
        free = self.concurrency - len(self._running)
        if free <= 0 or self._stopping.is_set():
            return 0
        claimed = await self._claim(free)
        for row in claimed:
            spec = self.kinds[row.kind]
            task = asyncio.create_task(self._execute(row, spec), name=f"job-{row.id}")
            self._running[row.id] = _Running(task, spec, row.attempts)
            task.add_done_callback(functools.partial(self._on_done, row.id))
        return len(claimed)

    async def wait_idle(self) -> None:
        while self._running:
            await asyncio.gather(
                *(r.task for r in list(self._running.values())), return_exceptions=True
            )

    # ───────────── claim / execute / complete ─────────────
    async def _claim(self, limit: int) -> list[Any]:
        leases = json.dumps({name: k.lease_s for name, k in self.kinds.items()})
        org_limits = {
            name: k.max_running_per_org
            for name, k in self.kinds.items()
            if k.max_running_per_org is not None
        }
        params: dict[str, Any] = {
            "worker": self.worker_id,
            "leases": leases,
            "default_lease": 90.0,
            "queues": list(self.queues),
            "kinds": list(self.kinds),
            "limit": limit,
        }
        async with self.sessions() as session, session.begin():
            if org_limits:
                await session.execute(_CLAIM_LOCK, {"key": _CLAIM_LOCK_KEY})
                statement = _CLAIM_FAIR
                params |= {
                    "org_limits": json.dumps(org_limits),
                    "scan": min(limit * 10, 200),
                }
            else:
                statement = _CLAIM
            rows = (await session.execute(statement, params)).all()
            for row in rows:
                await session.execute(
                    _ATTEMPT_START,
                    {"id": row.id, "attempt": row.attempts, "worker": self.worker_id},
                )
        return list(rows)

    def _on_done(self, job_id: uuid.UUID, _task: asyncio.Task) -> None:
        self._done(job_id)

    def _done(self, job_id: uuid.UUID) -> None:
        self._running.pop(job_id, None)
        self._wake.set()  # a slot is free

    async def _execute(self, row: Any, spec: JobKind) -> None:
        structlog.contextvars.clear_contextvars()
        bind_correlation(
            job_id=str(row.id),
            # Jobs enqueued from here inherit this id (design 10.2).
            correlation_id=row.correlation_id or str(row.id),
            organization_id=str(row.organization_id) if row.organization_id else None,
        )
        structlog.contextvars.bind_contextvars(kind=spec.name, attempt=row.attempts)
        context = JobContext(
            job_id=row.id,
            kind=spec.name,
            attempt=row.attempts,
            max_attempts=row.max_attempts,
            organization_id=row.organization_id,
            actor_user_id=row.actor_user_id,
            correlation_id=row.correlation_id,
            sessions=self.sessions,
            report_progress=lambda value: self._progress(row.id, value),
            is_cancel_requested=lambda: self._cancel_flag(row.id),
        )
        started = asyncio.get_running_loop().time()
        try:
            await self._run(row, spec, context)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            # The completion transaction itself failed (database down): the
            # job stays running and the reaper retries it after the lease.
            log.error("job_completion_failed", error=type(error).__name__)
        finally:
            JOB_DURATION.observe(
                asyncio.get_running_loop().time() - started, kind=spec.name
            )

    async def _run(self, row: Any, spec: JobKind, context: JobContext) -> None:
        try:
            payload = spec.payload.model_validate(row.payload)
            async with asyncio.timeout(spec.timeout_s):
                result = await spec.handler(context, payload)
            try:
                encoded = json.dumps(result)
            except (TypeError, ValueError):
                raise PermanentJobError("result_not_serializable") from None
            if len(encoded.encode()) > MAX_PAYLOAD_BYTES:
                raise PermanentJobError("result_too_large")
        except asyncio.CancelledError:
            entry = self._running.get(row.id)
            if entry is not None and entry.lost_lease:
                log.warning("job_lease_lost")  # another worker may own it now
                raise
            # Shutdown: give the job back now (not counted as an attempt).
            await self._finish(row, _RELEASE, {}, "released", None)
            log.info("job_released")
            raise
        except JobCancelled:
            await self._finish(row, _CANCELLED, {}, "cancelled", None)
            log.info("job_cancelled")
        except JobDeferred as deferred:
            if await self._cancel_flag(row.id):
                await self._finish(row, _CANCELLED, {}, "cancelled", deferred.code)
                log.info("job_cancelled", error_code=deferred.code)
            else:
                params = {"code": deferred.code, "delay": deferred.delay_s}
                await self._finish(row, _DEFER, params, "deferred", deferred.code)
                log.info("job_deferred", error_code=deferred.code)
        except PermanentJobError as error:
            await self._finish(row, _DEAD, {"code": error.code}, "dead", error.code)
            log.error("job_dead", error_code=error.code)
        except TransientJobError as error:
            await self._retry_or_dead(row, spec, error.code, error.retry_after)
        except TimeoutError:
            await self._retry_or_dead(row, spec, "timeout", None)
        except Exception as error:
            code = f"unhandled:{type(error).__name__}"[:64]
            log.exception("job_failed_unhandled", error=type(error).__name__)
            await self._retry_or_dead(row, spec, code, None)
        else:
            done = await self._finish(
                row, _SUCCEED, {"result": encoded}, "succeeded", None
            )
            if done:
                log.info("job_succeeded")
            else:
                log.warning("job_completion_discarded")  # lease lost meanwhile

    async def _retry_or_dead(
        self, row: Any, spec: JobKind, code: str, retry_after: float | None
    ) -> None:
        if await self._cancel_flag(row.id):  # do not retry cancelled work
            await self._finish(row, _CANCELLED, {}, "cancelled", code)
            log.info("job_cancelled", error_code=code)
            return
        if row.attempts >= row.max_attempts:
            await self._finish(row, _DEAD, {"code": code}, "dead", code)
            log.error("job_dead", error_code=code)
            return
        delay = spec.backoff(row.attempts, retry_after, self.rng)
        await self._finish(row, _RETRY, {"code": code, "delay": delay}, "retry", code)
        log.warning("job_retry_scheduled", error_code=code, delay_s=round(delay, 1))

    async def _finish(
        self,
        row: Any,
        statement: Any,
        params: dict[str, Any],
        outcome: str,
        code: str | None,
    ) -> bool:
        """Apply a guarded transition; False if this worker no longer owns it."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(
                statement, {"id": row.id, "worker": self.worker_id, **params}
            )
            owned = bool(result.rowcount)  # type: ignore[attr-defined]
            JOBS_FINISHED.inc(
                kind=row.kind,
                outcome=("retried" if outcome == "retry" else outcome)
                if owned
                else "discarded",
            )
            if owned:
                await session.execute(
                    _ATTEMPT_END,
                    {
                        "id": row.id,
                        "attempt": row.attempts,
                        "outcome": outcome,
                        "code": code,
                    },
                )
        return owned

    async def _progress(self, job_id: uuid.UUID, value: dict[str, Any]) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                _PROGRESS,
                {"id": job_id, "worker": self.worker_id, "progress": json.dumps(value)},
            )

    async def _cancel_flag(self, job_id: uuid.UUID) -> bool:
        async with self.sessions() as session:
            return bool((await session.execute(_CANCEL_FLAG, {"id": job_id})).scalar())

    # ───────────── leases, reaper, listener ─────────────
    async def extend_leases(self) -> None:
        for job_id, entry in list(self._running.items()):
            try:
                async with self.sessions() as session, session.begin():
                    row = (
                        await session.execute(
                            _EXTEND,
                            {
                                "id": job_id,
                                "worker": self.worker_id,
                                "lease": entry.kind.lease_s,
                            },
                        )
                    ).first()
            except Exception as error:  # noqa: BLE001 - next beat retries
                log.warning("lease_extend_failed", error=type(error).__name__)
                continue
            if row is None:  # reclaimed by the reaper: stop working on it
                entry.lost_lease = True
                entry.task.cancel()
        async with self.sessions() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE worker_heartbeats SET seen_at = now() WHERE worker_id = :w"
                ),
                {"w": self.worker_id},
            )

    async def _heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_interval_s)
            try:
                await self.extend_leases()
            except Exception as error:  # noqa: BLE001
                log.warning("heartbeat_failed", error=type(error).__name__)

    async def _reap_loop(self) -> None:
        while True:
            try:
                await reap_expired(self.sessions)
            except Exception as error:  # noqa: BLE001
                log.warning("reaper_failed", error=type(error).__name__)
            await asyncio.sleep(self.reap_interval_s)

    async def sample_loop(self, interval_s: float = 15.0) -> None:
        while True:
            try:
                await sample_queue_metrics(self.sessions)
            except Exception as error:  # noqa: BLE001
                log.warning("metrics_sample_failed", error=type(error).__name__)
            await asyncio.sleep(interval_s)

    def health(self, now: float) -> tuple[bool, bool]:
        """(alive, ready): alive while the claim loop has run within three
        poll intervals; ready when alive and the LISTEN connection is open."""
        alive = (now - self.loop_tick) < max(3 * self.poll_interval_s, 10.0)
        return alive, alive and self.listening

    async def _schedule_loop(self) -> None:
        if self.schedule_interval_s is None:
            return
        from packly.runtime.jobs.schedule import enqueue_due

        while True:
            try:
                await enqueue_due(self.sessions)
            except Exception as error:  # noqa: BLE001
                log.warning("schedule_failed", error=type(error).__name__)
            await asyncio.sleep(self.schedule_interval_s)

    async def _listen(self) -> None:
        """LISTEN with reconnect; the poll interval covers any gap."""
        delay = 1.0
        while True:
            try:
                async with self.engine.connect() as conn:
                    raw = await conn.get_raw_connection()
                    driver: Any = raw.driver_connection

                    def on_notify(*_args: Any) -> None:
                        self._wake.set()

                    await driver.add_listener(NOTIFY_CHANNEL, on_notify)
                    self.listening = True
                    delay = 1.0
                    try:
                        while not driver.is_closed():
                            await asyncio.sleep(5)
                    finally:
                        self.listening = False
                        with contextlib.suppress(Exception):
                            await driver.remove_listener(NOTIFY_CHANNEL, on_notify)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001
                self.listening = False
                log.warning("listen_failed", error=type(error).__name__)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    async def _drain(self) -> None:
        if not self._running:
            return
        tasks = [r.task for r in self._running.values()]
        log.info("worker_draining", running=len(tasks))
        _done, pending = await asyncio.wait(tasks, timeout=self.drain_s)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _register(self) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                text(
                    "INSERT INTO worker_heartbeats (worker_id, queues, version) "
                    "VALUES (:w, :q, :v) ON CONFLICT (worker_id) DO UPDATE "
                    "SET seen_at = now(), stopped_at = NULL"
                ),
                {"w": self.worker_id, "q": list(self.queues), "v": VERSION},
            )

    async def _unregister(self) -> None:
        with contextlib.suppress(Exception):
            async with self.sessions() as session, session.begin():
                await session.execute(
                    text(
                        "UPDATE worker_heartbeats SET stopped_at = now(), "
                        "seen_at = now() WHERE worker_id = :w"
                    ),
                    {"w": self.worker_id},
                )


def select_kinds(queues: Iterable[str]) -> dict[str, JobKind]:
    wanted = set(queues)
    return {name: k for name, k in REGISTRY.items() if k.queue in wanted}
