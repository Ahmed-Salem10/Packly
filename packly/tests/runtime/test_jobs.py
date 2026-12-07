"""Phase 3, Step 3.1: jobs core against the real test PostgreSQL.

Workers run their own transactions, so these tests COMMIT rows in
``packly_test`` (jobs tables only, no organization rows) and delete them
before and after each test.
"""

import asyncio
import uuid
from collections import Counter

import pytest
import structlog
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from packly.cli import jobs as jobs_cli
from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.tls import database_connect_args
from packly.runtime.jobs.enqueue import PayloadTooLarge, enqueue
from packly.runtime.jobs.models import JobAttempts, Jobs
from packly.runtime.jobs.registry import (
    REGISTRY,
    JobCancelled,
    JobPayload,
    PermanentJobError,
    TransientJobError,
    UnknownJobKind,
    job_kind,
)
from packly.runtime.jobs.worker import Worker, reap_expired
from tests.conftest import GUARD


class Item(JobPayload):
    n: int
    note: str = ""


RUNS: Counter = Counter()
BEHAVIOUR: dict[int, str] = {}
GATES: dict[int, asyncio.Event] = {}


async def _handler(ctx, payload: Item):
    RUNS[payload.n] += 1
    behaviour = BEHAVIOUR.get(payload.n, "ok")
    if behaviour == "transient":
        raise TransientJobError("provider_5xx", retry_after=0)
    if behaviour == "permanent":
        raise PermanentJobError("target_gone")
    if behaviour == "bug":
        raise ValueError("boom")
    if behaviour == "slow":
        await asyncio.sleep(5)
    if behaviour == "gate":
        await GATES[payload.n].wait()
    if behaviour == "gate_then_fail":
        await GATES[payload.n].wait()
        raise TransientJobError("provider_5xx", retry_after=0)
    if behaviour == "cancel_aware":
        await GATES[payload.n].wait()
        if await ctx.cancel_requested():
            raise JobCancelled
    if behaviour == "unserializable":
        return {"when": object()}
    if behaviour == "correlation":
        from packly.core.logging import current_correlation_id

        return {"correlation": current_correlation_id()}
    if behaviour == "progress":
        await ctx.progress(done=1, total=2, stage="half")
    return {"n": payload.n}


if "test.item" not in REGISTRY:
    job_kind(
        "test.item",
        Item,
        max_attempts=3,
        timeout_s=1.0,
        lease_s=30.0,
        backoff_base_s=0.01,
        backoff_cap_s=0.01,
    )(_handler)
    job_kind(
        "test.short_lease",
        Item,
        max_attempts=2,
        timeout_s=0.5,
        lease_s=1.0,
        backoff_base_s=0.01,
        backoff_cap_s=0.01,
    )(_handler)


@pytest.fixture
async def engine(verified_test_db):
    engine = create_async_engine(
        GUARD.database_url, connect_args=database_connect_args(get_settings())
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await _wipe(sessions)
    RUNS.clear()
    BEHAVIOUR.clear()
    GATES.clear()
    yield engine
    await _wipe(sessions)
    await engine.dispose()


async def _wipe(sessions) -> None:
    async with sessions() as s, s.begin():
        await s.execute(text("DELETE FROM jobs"))
        await s.execute(text("DELETE FROM worker_heartbeats"))


def sessions_for(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def add(engine, n: int, kind: str = "test.item", **kw) -> uuid.UUID:
    async with sessions_for(engine)() as s, s.begin():
        return await enqueue(s, kind, {"n": n}, **kw)


async def job(engine, job_id) -> Jobs:
    async with sessions_for(engine)() as s:
        found = await s.get(Jobs, job_id)
    assert found is not None
    return found


def worker(engine, **kw) -> Worker:
    kinds = {k: REGISTRY[k] for k in ("test.item", "test.short_lease")}
    return Worker(engine, kinds=kinds, poll_interval_s=0.05, **kw)


async def run_until_idle(w: Worker, rounds: int = 50) -> None:
    for _ in range(rounds):
        await w.run_once()
        await w.wait_idle()
        async with sessions_for(w.engine)() as s:
            left = await s.scalar(
                select(func.count())
                .select_from(Jobs)
                .where(Jobs.status.in_(("queued", "running")))
            )
        if not left:
            return
        await asyncio.sleep(0.02)  # a retry may be scheduled a few ms ahead


# ───────────────────────── enqueue ─────────────────────────
async def test_rolled_back_enqueue_leaves_no_job(engine):
    async with sessions_for(engine)() as s, s.begin():
        await enqueue(s, "test.item", {"n": 1})
        await s.rollback()
    async with sessions_for(engine)() as s:
        assert await s.scalar(select(func.count()).select_from(Jobs)) == 0


async def test_enqueue_records_kind_queue_and_correlation(engine):
    structlog.contextvars.bind_contextvars(request_id="req-abcdef12")
    try:
        job_id = await add(engine, 1)
    finally:
        structlog.contextvars.clear_contextvars()
    row = await job(engine, job_id)
    assert (row.kind, row.queue, row.status, row.attempts) == (
        "test.item",
        "default",
        "queued",
        0,
    )
    assert row.max_attempts == 3
    assert row.correlation_id == "req-abcdef12"
    assert row.payload == {"n": 1, "note": ""}


async def test_dedupe_key_returns_the_existing_job(engine):
    first = await add(engine, 1, dedupe_key="event:1")
    again = await add(engine, 2, dedupe_key="event:1")
    assert first == again
    async with sessions_for(engine)() as s:
        assert await s.scalar(select(func.count()).select_from(Jobs)) == 1


async def test_unknown_kind_and_invalid_payload_fail_at_enqueue(engine):
    async with sessions_for(engine)() as s:
        with pytest.raises(UnknownJobKind):
            await enqueue(s, "no.such.kind", {})
        with pytest.raises(ValidationError):
            await enqueue(s, "test.item", {"n": "x"})
        with pytest.raises(ValidationError):  # extra keys are refused
            await enqueue(s, "test.item", {"n": 1, "secret": "x"})
        with pytest.raises(PayloadTooLarge):
            await enqueue(s, "test.item", {"n": 1, "note": "x" * 9000})


async def test_database_refuses_inconsistent_rows(engine):
    async with sessions_for(engine)() as s:
        with pytest.raises(Exception, match="running_has_lease"):
            async with s.begin():
                await s.execute(
                    text(
                        "INSERT INTO jobs (id, kind, queue, status, payload, max_attempts)"
                        " VALUES (gen_random_uuid(), 'x', 'default', 'running', '{}', 1)"
                    )
                )


# ───────────────────────── execution outcomes ─────────────────────────
async def test_success_records_result_and_attempt(engine):
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.result) == ("succeeded", 1, {"n": 1})
    assert row.locked_by is None and row.lease_until is None and row.finished_at
    async with sessions_for(engine)() as s:
        attempt = await s.get(JobAttempts, (job_id, 1))
        assert attempt.outcome == "succeeded" and attempt.finished_at


async def test_transient_errors_retry_then_die_at_max_attempts(engine):
    BEHAVIOUR[1] = "transient"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert row.status == "dead"
    assert row.attempts == 3 and RUNS[1] == 3
    assert row.last_error_code == "provider_5xx"


async def test_transient_then_success(engine):
    BEHAVIOUR[1] = "transient"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w.run_once()
    await w.wait_idle()
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.last_error_code) == (
        "queued",
        1,
        "provider_5xx",
    )
    BEHAVIOUR[1] = "ok"
    await asyncio.sleep(0.05)
    await run_until_idle(w)
    assert (await job(engine, job_id)).status == "succeeded"


async def test_permanent_error_is_dead_immediately(engine):
    BEHAVIOUR[1] = "permanent"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.last_error_code) == ("dead", 1, "target_gone")


async def test_unclassified_exception_is_retried_with_its_type_only(engine):
    BEHAVIOUR[1] = "bug"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert row.status == "dead" and RUNS[1] == 3
    assert row.last_error_code == "unhandled:ValueError"


async def test_timeout_is_transient(engine):
    BEHAVIOUR[1] = "slow"
    job_id = await add(engine, 1, kind="test.short_lease")
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.last_error_code) == ("dead", 2, "timeout")


async def test_progress_is_recorded(engine):
    BEHAVIOUR[1] = "progress"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    assert (await job(engine, job_id)).progress == {
        "done": 1,
        "total": 2,
        "stage": "half",
    }


# ───────────────────────── leases, reaper, stale workers ─────────────────────────
async def _expire(engine, job_id) -> None:
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text(
                "UPDATE jobs SET lease_until = now() - interval '1 second' WHERE id = :i"
            ),
            {"i": job_id},
        )


async def test_reaper_requeues_an_expired_lease_and_kills_at_max(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1, kind="test.short_lease")
    crashed = worker(engine)
    await crashed.run_once()  # claimed; the "process" then dies
    await _expire(engine, job_id)
    assert await reap_expired(sessions_for(engine)) == 1
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.last_error_code) == (
        "queued",
        1,
        "lease_expired",
    )

    second = worker(engine)
    await second.run_once()  # attempt 2 of 2
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    assert (await job(engine, job_id)).status == "dead"
    for w in (crashed, second):
        for entry in list(w._running.values()):
            entry.task.cancel()
    GATES[1].set()


async def test_a_reclaimed_job_cannot_be_completed_by_the_old_worker(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    old, new = worker(engine), worker(engine)
    await old.run_once()
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    await new.run_once()  # new owner, attempt 2
    GATES[1].set()  # both handlers finish now
    await old.wait_idle()
    await new.wait_idle()
    row = await job(engine, job_id)
    assert row.status == "succeeded" and row.attempts == 2
    assert RUNS[1] == 2  # at-least-once: the effect ran twice, completion once


async def test_heartbeat_cancels_work_whose_lease_was_lost(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w._register()
    await w.run_once()
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    await w.extend_leases()
    await w.wait_idle()
    assert w.running_count == 0
    assert (await job(engine, job_id)).status == "queued"


async def test_heartbeat_extends_a_live_lease(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w._register()
    await w.run_once()
    before = (await job(engine, job_id)).lease_until
    await asyncio.sleep(0.05)
    await w.extend_leases()
    assert (await job(engine, job_id)).lease_until > before
    GATES[1].set()
    await w.wait_idle()


# ───────────────────────── concurrency and shutdown ─────────────────────────
async def test_many_workers_run_every_job_exactly_once(engine):
    ids = [await add(engine, n) for n in range(40)]
    workers = [worker(engine, concurrency=4) for _ in range(3)]

    async def drive(w: Worker) -> None:
        for _ in range(30):
            await w.run_once()
            await asyncio.sleep(0)
        await w.wait_idle()

    await asyncio.gather(*(drive(w) for w in workers))
    for w in workers:
        await run_until_idle(w)
    async with sessions_for(engine)() as s:
        statuses = Counter((await s.scalars(select(Jobs.status))).all())
        attempts = await s.scalar(select(func.count()).select_from(JobAttempts))
    assert statuses == {"succeeded": 40}
    assert attempts == 40
    assert all(RUNS[n] == 1 for n in range(40)) and len(ids) == 40


async def test_shutdown_releases_running_jobs_without_counting_them(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    w = worker(engine, drain_s=0.1)
    runner = asyncio.create_task(w.run())
    for _ in range(100):
        if w.running_count:
            break
        await asyncio.sleep(0.02)
    w.stop()
    await asyncio.wait_for(runner, 10)
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.locked_by) == ("queued", 0, None)
    BEHAVIOUR[1] = "ok"
    await run_until_idle(worker(engine))
    assert (await job(engine, job_id)).status == "succeeded"  # attempt row reused


async def test_shutdown_lets_a_job_finish_inside_the_drain_window(engine):
    GATES[2] = asyncio.Event()
    BEHAVIOUR[2] = "gate"
    job_id = await add(engine, 2)
    w = worker(engine, drain_s=10)
    runner = asyncio.create_task(w.run())
    for _ in range(100):
        if w.running_count:
            break
        await asyncio.sleep(0.02)
    w.stop()  # SIGTERM: stop claiming, keep running jobs
    await asyncio.sleep(0.1)
    assert not runner.done()
    GATES[2].set()  # the job finishes during the drain
    await asyncio.wait_for(runner, 10)
    row = await job(engine, job_id)
    assert (row.status, row.attempts, row.locked_by) == ("succeeded", 1, None)


async def test_the_claim_loop_survives_a_database_error(engine, monkeypatch):
    w = worker(engine)
    w.poll_interval_s = 0.01
    calls = {"n": 0}
    real = w.run_once

    async def flaky():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise OSError("connection refused")
        return await real()

    monkeypatch.setattr(w, "run_once", flaky)
    job_id = await add(engine, 3)
    runner = asyncio.create_task(w.run())
    for _ in range(300):
        if (await job(engine, job_id)).status == "succeeded":
            break
        await asyncio.sleep(0.02)
    w.stop()
    await asyncio.wait_for(runner, 10)
    assert calls["n"] > 2 and (await job(engine, job_id)).status == "succeeded"


async def test_notify_wakes_a_listening_worker(engine):
    w = Worker(engine, kinds={"test.item": REGISTRY["test.item"]}, poll_interval_s=30)
    runner = asyncio.create_task(w.run())
    try:
        for _ in range(200):
            if w.listening:
                break
            await asyncio.sleep(0.02)
        assert w.listening
        job_id = await add(engine, 7)
        for _ in range(200):
            if (await job(engine, job_id)).status == "succeeded":
                break
            await asyncio.sleep(0.02)
        assert (await job(engine, job_id)).status == "succeeded"  # well under 30 s
    finally:
        w.stop()
        await asyncio.wait_for(runner, 10)


# ───────────────────────── operator commands ─────────────────────────
async def test_requeue_dead_and_cancel_queued_are_audited(engine):
    """audit_events is append-only, so the operator actions run in a
    transaction that is rolled back after the assertions."""
    BEHAVIOUR[1] = "permanent"
    dead_id = await add(engine, 1)
    queued_id = await add(engine, 2)
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET run_at = now() + interval '1 hour' WHERE id = :i"),
            {"i": queued_id},
        )
    await run_until_idle(worker(engine))
    async with sessions_for(engine)() as s:
        await s.begin()
        try:
            assert await jobs_cli.requeue(s, dead_id)
            assert not await jobs_cli.requeue(s, queued_id)  # only dead jobs
            assert await jobs_cli.cancel(s, queued_id) == "cancelled"
            await s.flush()
            dead = await s.get(Jobs, dead_id, populate_existing=True)
            queued = await s.get(Jobs, queued_id, populate_existing=True)
            assert (dead.status, dead.attempts) == ("queued", 0)
            assert queued.status == "cancelled" and queued.finished_at is not None
            events = (
                await s.execute(
                    select(AuditEvents.action, AuditEvents.event_metadata).where(
                        AuditEvents.target_type == "job"
                    )
                )
            ).all()
            assert sorted(events) == [
                ("job.cancelled", {"kind": "test.item"}),
                ("job.requeued", {"kind": "test.item"}),
            ]
        finally:
            await s.rollback()


async def _request_cancel(engine, job_id) -> None:
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET cancel_requested = true WHERE id = :i"), {"i": job_id}
        )


async def test_cooperative_cancel_ends_cancelled(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "cancel_aware"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w.run_once()
    await _request_cancel(engine, job_id)
    GATES[1].set()
    await w.wait_idle()
    assert (await job(engine, job_id)).status == "cancelled"


async def test_finished_work_is_succeeded_even_if_cancel_arrived(engine):
    """The handler's effects happened: recording 'cancelled' would lie."""
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w.run_once()
    await _request_cancel(engine, job_id)
    GATES[1].set()
    await w.wait_idle()
    assert (await job(engine, job_id)).status == "succeeded"


async def test_failed_job_with_cancel_requested_is_not_retried(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate_then_fail"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w.run_once()
    await _request_cancel(engine, job_id)
    GATES[1].set()
    await w.wait_idle()
    row = await job(engine, job_id)
    assert row.status == "cancelled" and row.finished_at is not None


async def test_cancelled_queued_job_is_closed_not_left_queued(engine):
    """Regression: a queued job with cancel_requested is never claimed; the
    reaper sweep must close it or it stays 'queued' forever."""
    job_id = await add(engine, 1)
    await _request_cancel(engine, job_id)
    await run_until_idle(worker(engine), rounds=1)
    assert RUNS[1] == 0
    await reap_expired(sessions_for(engine))
    row = await job(engine, job_id)
    assert row.status == "cancelled" and row.finished_at is not None


async def test_expired_lease_with_cancel_requested_ends_cancelled(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    w = worker(engine)
    await w.run_once()
    await _request_cancel(engine, job_id)
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    assert (await job(engine, job_id)).status == "cancelled"
    for entry in list(w._running.values()):
        entry.task.cancel()
    GATES[1].set()


async def test_requeue_clears_a_stale_cancel_request(engine):
    BEHAVIOUR[1] = "permanent"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    await _request_cancel(engine, job_id)
    async with sessions_for(engine)() as s:
        await s.begin()
        try:
            assert await jobs_cli.requeue(s, job_id)
            await s.flush()
            row = await s.get(Jobs, job_id, populate_existing=True)
            assert row is not None and row.cancel_requested is False
        finally:
            await s.rollback()


# ───────────────────────── crash points (review B) ─────────────────────────
async def test_crash_after_the_handler_before_completion_reruns_the_job(engine):
    """At-least-once: the effect happened, the completion did not commit."""
    job_id = await add(engine, 1)
    crashed = worker(engine)
    original = crashed._finish

    async def die(*_a, **_k):
        raise ConnectionError("process died")  # completion never commits

    crashed._finish = die  # type: ignore[method-assign]
    await crashed.run_once()
    await crashed.wait_idle()
    assert (await job(engine, job_id)).status == "running"  # still leased
    crashed._finish = original  # type: ignore[method-assign]
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.attempts) == ("succeeded", 2)
    assert RUNS[1] == 2  # documented: handlers must be idempotent


async def test_crash_before_the_handler_starts_is_recovered(engine):
    """Claimed (attempt counted) but the process died before running it."""
    job_id = await add(engine, 1)
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text(
                "UPDATE jobs SET status='running', attempts=1, locked_by='dead-worker',"
                " lease_until = now() - interval '1 second' WHERE id = :i"
            ),
            {"i": job_id},
        )
    await reap_expired(sessions_for(engine))
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.attempts, RUNS[1]) == ("succeeded", 2, 1)


async def test_old_worker_heartbeat_cannot_extend_the_new_owners_lease(engine):
    GATES[1] = asyncio.Event()
    BEHAVIOUR[1] = "gate"
    job_id = await add(engine, 1)
    old, new = worker(engine), worker(engine)
    await old._register()
    await old.run_once()
    await _expire(engine, job_id)
    await reap_expired(sessions_for(engine))
    await new.run_once()
    before = await job(engine, job_id)
    await old.extend_leases()  # stale worker beats after losing the job
    after = await job(engine, job_id)
    assert after.locked_by == new.worker_id == before.locked_by
    assert after.lease_until == before.lease_until
    await old.wait_idle()  # its task was cancelled, no completion
    assert old.running_count == 0
    GATES[1].set()
    await new.wait_idle()
    assert (await job(engine, job_id)).status == "succeeded"


async def test_unserializable_result_is_a_permanent_failure(engine):
    BEHAVIOUR[1] = "unserializable"
    job_id = await add(engine, 1)
    await run_until_idle(worker(engine))
    row = await job(engine, job_id)
    assert (row.status, row.last_error_code, RUNS[1]) == (
        "dead",
        "result_not_serializable",
        1,
    )


async def test_jobs_inherit_the_request_correlation_id(engine):
    BEHAVIOUR[1] = "correlation"
    BEHAVIOUR[2] = "correlation"
    structlog.contextvars.bind_contextvars(request_id="req-corr-1")
    try:
        with_request = await add(engine, 1)
    finally:
        structlog.contextvars.clear_contextvars()
    without = await add(engine, 2)
    await run_until_idle(worker(engine))
    assert (await job(engine, with_request)).result == {"correlation": "req-corr-1"}
    assert (await job(engine, without)).result == {"correlation": str(without)}


def test_heartbeat_is_faster_than_the_shortest_lease(engine):
    w = worker(engine)  # test.short_lease has a 1 s lease
    assert w.heartbeat_interval_s <= 1.0 / 3
