"""Phase 3, Step 3.2: periodic slots and maintenance jobs (real PostgreSQL)."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from packly.runtime.jobs import schedule as schedule_module
from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.kinds import load_all
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import REGISTRY
from packly.runtime.jobs.schedule import SCHEDULES, Schedule, enqueue_due
from packly.runtime.jobs.worker import Worker
from tests.runtime import test_jobs
from tests.runtime.test_jobs import job, run_until_idle, sessions_for

engine = test_jobs.engine

# Every scheduled kind must be registered for enqueue_due, whatever other test
# modules ran before this one (before, only the maintenance kinds were
# imported here, so this file failed when run alone: files.purge unknown).
load_all()

HOURLY = Schedule("t", "maintenance.purge_jobs", timedelta(hours=1))


def mid_slot_now() -> datetime:
    """A real current time half a slot away from the next boundary of the
    shortest schedule (sourcing.close_due, 5 minutes since Phase 5). Every
    longer period is a multiple of it on the same epoch, so ``now`` and
    ``now + 1 s`` are in the same slot of every schedule. With
    ``datetime.now()`` the two calls straddled a 5-minute boundary about once
    in 300 runs and queued a second close_due slot (reproduced 2026-12-15 at
    11:34:59.6 UTC: close_due twice), which is correct behaviour, not a
    duplicate."""
    shortest = min(SCHEDULES, key=lambda schedule: schedule.every)
    # The premise: every period is a whole multiple of the shortest one.
    assert all(
        schedule.every % shortest.every == timedelta(0) for schedule in SCHEDULES
    )
    now = shortest.slot(datetime.now(UTC)) + shortest.every / 2
    assert all(
        schedule.slot(now) == schedule.slot(now + timedelta(seconds=1))
        for schedule in SCHEDULES
    )
    return now


def test_every_scheduled_kind_is_registered():
    """``enqueue_due`` refuses an unknown kind, so each schedule's kind must be
    registered by ``load_all`` (the worker and enqueue paths call it)."""
    assert {schedule.kind for schedule in SCHEDULES} <= REGISTRY.keys()
    assert all(REGISTRY[schedule.kind].queue == "maintenance" for schedule in SCHEDULES)


def test_slots_are_stable_within_and_distinct_across_periods():
    t = datetime(2026, 12, 7, 10, 5, tzinfo=UTC)
    assert HOURLY.dedupe_key(t) == HOURLY.dedupe_key(t + timedelta(minutes=50))
    assert HOURLY.dedupe_key(t) != HOURLY.dedupe_key(t + timedelta(minutes=55))
    assert HOURLY.slot(t) == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


async def test_concurrent_schedulers_enqueue_each_slot_once(engine):
    sessions = sessions_for(engine)
    now = mid_slot_now()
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
        "orphaned_emails": 0,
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


async def test_a_maintenance_worker_runs_the_scheduler(engine, monkeypatch):
    """The worker's scheduler queues one job per schedule and the worker runs
    each to success.

    The scheduler calls ``enqueue_due`` without ``now``, which reads
    ``datetime.now(UTC)`` in the schedule module (its only runtime use of the
    name). That one name is pinned here to a mid-slot time, so a real slot
    boundary during the test cannot queue a second slot. The worker, the job
    leases and the database clock keep real time."""
    frozen = mid_slot_now()

    class _FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            # Same contract as datetime.now: aware in ``tz``, else naive local.
            if tz is None:
                return frozen.astimezone().replace(tzinfo=None)
            return frozen.astimezone(tz)

    monkeypatch.setattr(schedule_module, "datetime", _FrozenClock)
    assert schedule_module.datetime.now(UTC) == frozen

    async def all_jobs() -> list[tuple[str, str]]:
        async with sessions_for(engine)() as s:
            result = await s.execute(select(Jobs.kind, Jobs.status))
            return [(kind, status) for kind, status in result]

    # The ``engine`` fixture empties ``jobs`` before (and after) each test on
    # the guarded ``*_test`` database; checked here, not assumed, so no
    # earlier job can satisfy the checks below.
    assert await all_jobs() == []

    expected = sorted((schedule.kind, "succeeded") for schedule in SCHEDULES)
    w = _maintenance_worker(engine)
    w.schedule_interval_s = 0.05
    runner = asyncio.create_task(w.run())
    try:
        # Wait (at most 10 s) until every job queued by the scheduler is one
        # of its kinds, once each, and succeeded. A failing job stays queued or
        # running for its retry, and a second slot would add a row: either
        # keeps the rows from ever matching.
        for _ in range(200):
            rows = sorted(await all_jobs())
            if rows == expected:
                break
            await asyncio.sleep(0.05)
        assert rows == expected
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
        now = mid_slot_now()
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
        "orphaned_emails": 0,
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
                " (gen_random_uuid(), 'r.old_queued', 'queued', now() - interval '181 days'),"
                " (gen_random_uuid(), 'r.orphan_queued', 'queued', now() - interval '2 hours')"
            )
        )
        # r.old_queued still has a live send job; r.orphan_queued has none.
        owed = await s.scalar(
            text("SELECT id FROM email_messages WHERE kind = 'r.old_queued'")
        )
        await enqueue(
            s, "email.send", {"message_id": str(owed)}, dedupe_key=f"email:{owed}"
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
        # A queued message with a live job is still owed; one whose job is gone
        # is closed as failed (Phase 7.2), visible until its own retention.
        assert kinds == {"r.new_sent", "r.old_queued", "r.orphan_queued"}
        assert events == {"new"}
        async with sessions() as s:
            closed = (
                await s.execute(
                    text(
                        "SELECT kind, status, last_error_code FROM email_messages"
                        " WHERE kind IN ('r.old_queued', 'r.orphan_queued')"
                        " ORDER BY kind"
                    )
                )
            ).all()
        assert [tuple(r) for r in closed] == [
            ("r.old_queued", "queued", None),
            ("r.orphan_queued", "failed", "send_job_ended"),
        ]
    finally:
        async with sessions() as s, s.begin():
            await s.execute(
                text(
                    "DELETE FROM jobs WHERE kind = 'email.send' AND dedupe_key IN"
                    " (SELECT 'email:' || id::text FROM email_messages"
                    " WHERE kind LIKE 'r.%')"
                )
            )
            await s.execute(text("DELETE FROM email_messages WHERE kind LIKE 'r.%'"))
            await s.execute(text("DELETE FROM webhook_events WHERE provider = 'r'"))
