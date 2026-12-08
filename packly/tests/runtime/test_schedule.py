"""Phase 3, Step 3.2: periodic slots and maintenance jobs (real PostgreSQL)."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

import packly.runtime.jobs.maintenance  # noqa: F401  (registers the kinds)
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import REGISTRY
from packly.runtime.jobs.schedule import SCHEDULES, Schedule, enqueue_due
from packly.runtime.jobs.worker import Worker
from tests.runtime import test_jobs
from tests.runtime.test_jobs import job, run_until_idle, sessions_for

engine = test_jobs.engine

HOURLY = Schedule("t", "maintenance.purge_jobs", timedelta(hours=1))


def test_slots_are_stable_within_and_distinct_across_periods():
    t = datetime(2026, 12, 7, 10, 5, tzinfo=UTC)
    assert HOURLY.dedupe_key(t) == HOURLY.dedupe_key(t + timedelta(minutes=50))
    assert HOURLY.dedupe_key(t) != HOURLY.dedupe_key(t + timedelta(minutes=55))
    assert HOURLY.slot(t) == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


async def test_concurrent_schedulers_enqueue_each_slot_once(engine):
    sessions = sessions_for(engine)
    now = datetime.now(UTC)
    await asyncio.gather(*(enqueue_due(sessions, now) for _ in range(5)))
    await enqueue_due(sessions, now + timedelta(seconds=1))  # same slots
    async with sessions() as s:
        kinds = (await s.scalars(select(Jobs.kind).order_by(Jobs.kind))).all()
    assert kinds == sorted(schedule.kind for schedule in SCHEDULES)


def _maintenance_worker(engine) -> Worker:
    kinds = {k: v for k, v in REGISTRY.items() if v.queue == "maintenance"}
    return Worker(engine, queues=("maintenance",), kinds=kinds, poll_interval_s=0.05)


async def _finished(engine, status: str, days_ago: float) -> object:
    async with sessions_for(engine)() as s, s.begin():
        return (
            await s.execute(
                text(
                    "INSERT INTO jobs (id, kind, queue, status, payload, max_attempts,"
                    " attempts, finished_at) VALUES (gen_random_uuid(), 'test.item',"
                    " 'default', :st, '{}', 1, 1, now() - make_interval(days => :d))"
                    " RETURNING id"
                ),
                {"st": status, "d": days_ago},
            )
        ).scalar_one()


async def test_retention_purges_only_expired_jobs(engine):
    keep = [
        await _finished(engine, "succeeded", 6),
        await _finished(engine, "cancelled", 6),
        await _finished(engine, "dead", 29),
    ]
    gone = [
        await _finished(engine, "succeeded", 8),
        await _finished(engine, "cancelled", 8),
        await _finished(engine, "dead", 31),
    ]
    async with sessions_for(engine)() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO worker_heartbeats (worker_id, queues, version, seen_at,"
                " stopped_at) VALUES ('old', '{default}', '1', now() - interval '2 days',"
                " now() - interval '2 days'), ('live', '{default}', '1', now(), NULL)"
            )
        )
    await enqueue_due(sessions_for(engine), schedules=(SCHEDULES[0],))
    await run_until_idle(_maintenance_worker(engine))
    async with sessions_for(engine)() as s:
        remaining = set((await s.scalars(select(Jobs.id))).all())
        workers = set(
            (await s.scalars(text("SELECT worker_id FROM worker_heartbeats"))).all()
        )
        purge = await s.scalar(
            select(Jobs).where(Jobs.kind == "maintenance.purge_jobs")
        )
    assert set(keep) <= remaining
    assert remaining.isdisjoint(gone)
    assert workers == {"live"}
    assert purge is not None and purge.status == "succeeded"
    assert purge.result == {
        "jobs": 3,
        "heartbeats": 1,
        "emails": 0,
        "webhook_events": 0,
        "notifications": 0,
    }


async def test_sessions_cleanup_job_runs_the_session_service(engine):
    await enqueue_due(sessions_for(engine), schedules=(SCHEDULES[1],))
    await run_until_idle(_maintenance_worker(engine))
    async with sessions_for(engine)() as s:
        row = await s.scalar(
            select(Jobs).where(Jobs.kind == "maintenance.sessions_cleanup")
        )
        assert row is not None
    finished = await job(engine, row.id)
    assert finished.status == "succeeded"
    assert set(finished.result or {}) == {"sessions", "recoveries"}


async def test_a_maintenance_worker_runs_the_scheduler(engine):
    w = _maintenance_worker(engine)
    w.schedule_interval_s = 0.05
    runner = asyncio.create_task(w.run())
    try:
        for _ in range(200):
            async with sessions_for(engine)() as s:
                done = await s.scalar(
                    select(func.count())
                    .select_from(Jobs)
                    .where(Jobs.status == "succeeded")
                )
            if done == len(SCHEDULES):
                break
            await asyncio.sleep(0.05)
        assert done == len(SCHEDULES)
    finally:
        w.stop()
        await asyncio.wait_for(runner, 10)


def test_slots_are_utc_whatever_the_input_timezone():
    from datetime import timezone

    cairo = timezone(timedelta(hours=2))
    utc_time = datetime(2026, 12, 7, 10, 30, tzinfo=UTC)
    assert HOURLY.dedupe_key(utc_time) == HOURLY.dedupe_key(utc_time.astimezone(cairo))
    assert HOURLY.dedupe_key(utc_time).endswith("10:00:00+00:00")


async def test_naive_time_is_refused(engine):
    import pytest

    with pytest.raises(ValueError, match="timezone-aware"):
        await enqueue_due(sessions_for(engine), datetime(2026, 12, 7, 10, 0))


async def test_concurrent_scheduler_processes_with_separate_engines(engine):
    """Separate engines = separate connection pools, like separate workers."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from packly.core.config import get_settings
    from packly.core.tls import database_connect_args
    from tests.conftest import GUARD

    engines = [
        create_async_engine(
            GUARD.database_url, connect_args=database_connect_args(get_settings())
        )
        for _ in range(4)
    ]
    try:
        now = datetime.now(UTC)
        await asyncio.gather(
            *(enqueue_due(sessions_for(e), now) for e in engines for _ in range(3))
        )
    finally:
        for e in engines:
            await e.dispose()
    async with sessions_for(engine)() as s:
        assert await s.scalar(select(func.count()).select_from(Jobs)) == len(SCHEDULES)


async def test_maintenance_jobs_are_idempotent(engine):
    await _finished(engine, "succeeded", 8)
    from packly.runtime.jobs import maintenance
    from packly.runtime.jobs.registry import JobContext

    async def nothing(_v):
        return None

    async def no():
        return False

    ctx = JobContext(
        job_id=__import__("uuid").uuid4(),
        kind="maintenance.purge_jobs",
        attempt=1,
        max_attempts=3,
        organization_id=None,
        actor_user_id=None,
        correlation_id=None,
        sessions=sessions_for(engine),
        report_progress=nothing,
        is_cancel_requested=no,
    )
    first = await maintenance.purge_jobs(ctx, maintenance.NoPayload())
    second = await maintenance.purge_jobs(ctx, maintenance.NoPayload())
    assert first["jobs"] == 1
    assert second == {
        "jobs": 0,
        "heartbeats": 0,
        "emails": 0,
        "webhook_events": 0,
        "notifications": 0,
    }


async def test_email_and_webhook_retention(engine):
    sessions = sessions_for(engine)
    async with sessions() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO email_messages (id, kind, status, created_at) VALUES"
                " (gen_random_uuid(), 'r.old_sent', 'sent', now() - interval '181 days'),"
                " (gen_random_uuid(), 'r.new_sent', 'sent', now() - interval '179 days'),"
                " (gen_random_uuid(), 'r.old_queued', 'queued', now() - interval '181 days')"
            )
        )
        await s.execute(
            text(
                "INSERT INTO webhook_events (provider, event_id, received_at) VALUES"
                " ('r', 'old', now() - interval '31 days'), ('r', 'new', now())"
            )
        )
    try:
        await enqueue_due(sessions, schedules=(SCHEDULES[0],))
        await run_until_idle(_maintenance_worker(engine))
        async with sessions() as s:
            kinds = set(
                (
                    await s.scalars(
                        text("SELECT kind FROM email_messages WHERE kind LIKE 'r.%'")
                    )
                ).all()
            )
            events = set(
                (
                    await s.scalars(
                        text("SELECT event_id FROM webhook_events WHERE provider = 'r'")
                    )
                ).all()
            )
        assert kinds == {"r.new_sent", "r.old_queued"}  # a queued message is still owed
        assert events == {"new"}
    finally:
        async with sessions() as s, s.begin():
            await s.execute(text("DELETE FROM email_messages WHERE kind LIKE 'r.%'"))
            await s.execute(text("DELETE FROM webhook_events WHERE provider = 'r'"))
