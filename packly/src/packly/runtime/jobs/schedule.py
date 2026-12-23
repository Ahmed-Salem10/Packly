"""Periodic jobs (Phase 3, Step 3.2, design D3.6).

Schedules are declared in code. Every scheduler tick enqueues the current
slot of each schedule with ``dedupe_key = schedule:<name>:<slot start>``;
the permanent per-kind dedupe makes each slot run once however many workers
run the scheduler, without leader election.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packly.runtime.jobs.enqueue import enqueue

log = structlog.get_logger("jobs.schedule")
_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Schedule:
    name: str
    kind: str
    every: timedelta

    def slot(self, now: datetime) -> datetime:
        """Start of the slot containing ``now`` (aligned to a fixed epoch)."""
        elapsed = (now - _EPOCH) // self.every
        return _EPOCH + elapsed * self.every  # aware input -> UTC slot

    def dedupe_key(self, now: datetime) -> str:
        return f"schedule:{self.name}:{self.slot(now).isoformat()}"


SCHEDULES: tuple[Schedule, ...] = (
    Schedule("purge_jobs", "maintenance.purge_jobs", timedelta(hours=1)),
    Schedule("sessions_cleanup", "maintenance.sessions_cleanup", timedelta(days=1)),
    Schedule("files_purge", "files.purge", timedelta(hours=1)),
    Schedule("verification_reconcile", "verification.reconcile", timedelta(hours=1)),
    # Phase 5, Step 5.2: record deadline closes (PD5-44; reads never need it).
    Schedule("close_due", "sourcing.close_due", timedelta(minutes=5)),
    # Phase 5, Step 5.5: deadline reminders (PD5-34) and the idempotency
    # response purge (PD5-31, PD5-55).
    Schedule("deadline_reminders", "sourcing.deadline_reminders", timedelta(hours=1)),
    Schedule(
        "subscription_reminders",
        "accounts.subscription_reminders",
        timedelta(hours=1),
    ),
    Schedule(
        "idempotency_cleanup", "maintenance.idempotency_cleanup", timedelta(days=1)
    ),
)


async def enqueue_due(
    sessions: async_sessionmaker[AsyncSession],
    now: datetime | None = None,
    schedules: tuple[Schedule, ...] = SCHEDULES,
) -> int:
    """Enqueue the current slot of every schedule (idempotent: a slot that is
    already queued, running or finished is absorbed by its dedupe key).
    Returns the number of schedules processed. ``now`` must be timezone-aware;
    slots are computed in UTC."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    for schedule in schedules:
        async with sessions() as session, session.begin():
            await enqueue(
                session, schedule.kind, {}, dedupe_key=schedule.dedupe_key(now)
            )
    return len(schedules)
