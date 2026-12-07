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
    assert purge.result == {"jobs": 3, "heartbeats": 1}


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
