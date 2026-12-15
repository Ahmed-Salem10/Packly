"""Deadline reminders (Phase 5, Step 5.5; PD5-34, architecture section 6).

Hourly, ``sourcing.deadline_reminders`` finds the invitations to remind:
pending or accepted, of an RFQ still effectively published whose deadline
is 24 hours or less after the database clock, without a submitted quotation
(a withdrawn quotation may be submitted again, so it is reminded too), and
not yet reminded of that deadline value (no ``rfq_reminder_deliveries``
row). For each it enqueues one ``sourcing.deadline_reminder`` job (reading
them in pages of ``BATCH`` in deadline and id order, so none is skipped)
with the dedupe key ``reminder:<invitation_id>:<deadline as epoch
seconds>:<scan window>``. Repeated scans in one window (``SCAN_WINDOW``, the
scan's period) queue nothing new; a later window may queue the invitation
again while it is still due and not yet reminded, so a send suppressed by a
submission is retried after a withdrawal. The job dedupe is an optimization
only.

Correctness is the ledger. The send job takes the global lock order (RFQ
shared, then the invitation for update; architecture section 4.1), reads the
database clock, and only then re-checks every condition with a fresh
statement, whose READ COMMITTED snapshot includes every write it waited
for: a submission, revoke, decline, close, cancel or extension in between
suppresses it, and the deadline must still equal the one it was queued for.
It then inserts the ``(invitation, deadline)`` ledger row and, only if that
insert succeeded, the notifications and email messages, all in one
transaction. A re-run of the same job (the job runtime delivers at least
once: a crash, a lost lease or a failed completion after the commit) finds
the row and creates nothing. An extension to a new deadline value allows one
new reminder.

Email: each email message is sent by its own ``email.send`` job with the
provider idempotency key ``email:<message id>``, kept across that job's
retries. The provider (Resend) replays the first accepted send for 24 hours
only, so a retry of one message is deduplicated within that window, not
forever; inbox delivery is not guaranteed at all. This is at most one email
message per recipient, invitation and deadline, not exactly-once delivery.
"""

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import exists, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.sourcing import clock, locks
from packly.modules.sourcing import notify as notices
from packly.modules.sourcing.models import (
    Quotation,
    Rfq,
    RfqInvitation,
    RfqReminderDelivery,
)
from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("sourcing.reminders")

WINDOW = timedelta(hours=24)
# The scan runs hourly (runtime.jobs.schedule); one job key per window.
SCAN_WINDOW = timedelta(hours=1)
BATCH = 500
KIND = "rfq.deadline_reminder"


class NoPayload(JobPayload):
    pass


class ReminderPayload(JobPayload):
    invitation_id: uuid.UUID
    deadline_epoch: int


def epoch(deadline: datetime) -> int:
    return int(deadline.astimezone(UTC).timestamp())


def scan_window(now: datetime) -> int:
    """The scan window of a database clock reading (hours since the epoch)."""
    return epoch(now) // int(SCAN_WINDOW.total_seconds())


def dedupe_key(invitation_id: uuid.UUID, deadline: datetime, window: int) -> str:
    return f"reminder:{invitation_id}:{epoch(deadline)}:{window}"


def _due(now: datetime):
    submitted = exists().where(
        Quotation.invitation_id == RfqInvitation.id, Quotation.status == "submitted"
    )
    delivered = exists().where(
        RfqReminderDelivery.invitation_id == RfqInvitation.id,
        RfqReminderDelivery.deadline == Rfq.quote_deadline,
    )
    return (
        select(RfqInvitation.id, Rfq.quote_deadline)
        .join(Rfq, Rfq.id == RfqInvitation.rfq_id)
        .where(
            Rfq.status == "published",
            Rfq.quote_deadline > now,
            Rfq.quote_deadline <= now + WINDOW,
            RfqInvitation.status.in_(("pending", "accepted")),
            ~submitted,
            ~delivered,
        )
    )


async def deadline_reminders(ctx: JobContext, _payload: NoPayload) -> dict:
    """Queue a send job for every due invitation, ``BATCH`` at a time in
    (deadline, id) order. Each page starts after the last row of the previous
    one, so already-queued invitations (still due until they submit) never
    hide later ones; each page is queued in its own transaction."""
    async with ctx.sessions() as session:
        now = await clock.db_clock(session)
    window = scan_window(now)
    candidates = 0
    after: tuple[datetime, uuid.UUID] | None = None
    while True:
        page = _due(now).order_by(Rfq.quote_deadline, RfqInvitation.id).limit(BATCH)
        if after is not None:
            page = page.where(tuple_(Rfq.quote_deadline, RfqInvitation.id) > after)
        async with ctx.sessions() as session:
            due = (await session.execute(page)).all()
        if not due:
            break
        async with ctx.sessions() as session, session.begin():
            for invitation_id, deadline in due:
                await enqueue(
                    session,
                    "sourcing.deadline_reminder",
                    {
                        "invitation_id": str(invitation_id),
                        "deadline_epoch": epoch(deadline),
                    },
                    dedupe_key=dedupe_key(invitation_id, deadline, window),
                )
        candidates += len(due)
        if len(due) < BATCH:
            break
        after = (due[-1][1], due[-1][0])
    return {"candidates": candidates}


async def send_one(
    db: AsyncSession, payload: ReminderPayload, job_id: uuid.UUID | None = None
) -> bool:
    """Lock (RFQ shared, then the invitation), re-check with a fresh
    statement, record the delivery and notify the factory: at most once per
    invitation and deadline value. False when not due or already reminded."""
    rfq_id = await db.scalar(  # no lock yet: the RFQ comes first
        select(RfqInvitation.rfq_id).where(RfqInvitation.id == payload.invitation_id)
    )
    if rfq_id is None:
        return False
    rfq = await locks.lock_rfq(db, rfq_id, shared=True)
    invitation = await locks.lock_invitation(db, payload.invitation_id)
    if rfq is None or invitation is None:
        return False
    now = await clock.db_clock(db)
    # A new statement after the locks: its snapshot sees every write the
    # locks waited for (a submission, which writes only the quotation, too).
    row = (
        await db.execute(_due(now).where(RfqInvitation.id == invitation.id))
    ).one_or_none()
    if row is None or epoch(row[1]) != payload.deadline_epoch:
        return False
    recorded = await db.scalar(
        insert(RfqReminderDelivery)
        .values(invitation_id=invitation.id, deadline=row[1], job_id=job_id)
        .on_conflict_do_nothing()
        .returning(RfqReminderDelivery.invitation_id)
    )
    if recorded is None:  # already reminded of this deadline
        return False
    await notices.to_org(
        db, invitation.factory_org_id, KIND, rfq, {"invitation_id": invitation.id}
    )
    return True


async def deadline_reminder(ctx: JobContext, payload: ReminderPayload) -> dict:
    async with ctx.sessions() as session, session.begin():
        sent = await send_one(session, payload, ctx.job_id)
    if sent:
        log.info("deadline_reminder_sent", invitation_id=str(payload.invitation_id))
    return {"sent": sent}


job_kind(
    "sourcing.deadline_reminders",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=120,
    lease_s=600,
)(deadline_reminders)

job_kind(
    "sourcing.deadline_reminder",
    ReminderPayload,
    queue="maintenance",
    max_attempts=5,
    timeout_s=60,
    lease_s=300,
)(deadline_reminder)
