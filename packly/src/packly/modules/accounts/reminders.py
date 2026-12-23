"""``accounts.subscription_reminders`` (hourly): a week before a factory's
subscription ends, a day before, and when it has ended.

Each stage is sent once per end date (``subscription_reminders``). Only the
latest due stage is sent, so a late run never sends "a week left" and "a day
left" together. Each factory is re-read under its lock, in its own
transaction: a renewal in between suppresses the reminder. A period that
ended more than ``STALE`` ago (the job was down) is not reported."""

import uuid
from datetime import datetime, timedelta

import structlog
from sqlalchemy import exists, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.accounts import notify as notices
from packly.modules.accounts.models import SubscriptionReminders
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import clock
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("accounts.reminders")

WEEK = timedelta(days=7)
DAY = timedelta(days=1)
STALE = timedelta(days=7)
EVENT = {
    "week": "subscription_ending",
    "day": "subscription_ending",
    "ended": "subscription_ended",
}


class NoPayload(JobPayload):
    pass


def stage(ends_at: datetime, now: datetime) -> str | None:
    if ends_at <= now:
        return "ended" if ends_at > now - STALE else None
    if ends_at <= now + DAY:
        return "day"
    return "week" if ends_at <= now + WEEK else None


def _unsent(now: datetime):
    """Organizations whose current stage has no row yet."""
    ends = Organizations.subscription_ends_at

    def sent(name: str):
        return exists().where(
            SubscriptionReminders.organization_id == Organizations.id,
            SubscriptionReminders.ends_at == ends,
            SubscriptionReminders.stage == name,
        )

    return select(Organizations.id).where(
        or_(
            (ends > now - STALE) & (ends <= now) & ~sent("ended"),
            (ends > now) & (ends <= now + DAY) & ~sent("day"),
            (ends > now + DAY) & (ends <= now + WEEK) & ~sent("week"),
        )
    )


async def send_one(db: AsyncSession, org_id: uuid.UUID) -> bool:
    org = await db.scalar(
        select(Organizations).where(Organizations.id == org_id).with_for_update()
    )
    if org is None or org.subscription_ends_at is None:
        return False
    current = stage(org.subscription_ends_at, await clock.db_clock(db))
    if current is None:
        return False
    recorded = await db.scalar(
        insert(SubscriptionReminders)
        .values(organization_id=org_id, ends_at=org.subscription_ends_at, stage=current)
        .on_conflict_do_nothing()
        .returning(SubscriptionReminders.organization_id)
    )
    if recorded is None:
        return False
    await notices.to_members(db, org_id, EVENT[current], org.subscription_ends_at)
    return True


async def subscription_reminders(ctx: JobContext, _payload: NoPayload) -> dict:
    async with ctx.sessions() as session:
        now = await clock.db_clock(session)
        due = list(await session.scalars(_unsent(now)))
    sent = 0
    for org_id in due:
        async with ctx.sessions() as session, session.begin():
            sent += await send_one(session, org_id)
    if sent:
        log.info("subscription_reminders_sent", count=sent)
    return {"sent": sent}


job_kind(
    "accounts.subscription_reminders",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=300,
    lease_s=600,
)(subscription_reminders)
