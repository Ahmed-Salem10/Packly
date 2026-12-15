"""``sourcing.close_due`` (Phase 5, Step 5.2; architecture section 6).

Every 5 minutes: for each published RFQ whose deadline has passed (the
partial index ``ix_rfqs_published_deadline``), in its own transaction, lock
the RFQ (``FOR UPDATE SKIP LOCKED``: one busy with an award or a cancel is
left to that request, which records the close itself) and run
``record_due_close``, which re-checks under the lock. Closing is not needed
for correctness: reads already show ``closed`` and writes refuse.

The gauge ``packly_rfqs_overdue_open`` counts published RFQs past their
deadline after the run (alert when above 0 for 30 minutes).
"""

import structlog
from sqlalchemy import func, select

from packly.core import metrics
from packly.modules.sourcing import clock, rfq_service
from packly.modules.sourcing import notify as _notify  # noqa: F401 - registers hooks
from packly.modules.sourcing.models import Rfq
from packly.runtime.jobs.registry import JobContext, JobPayload, job_kind

log = structlog.get_logger("sourcing.closing")

OVERDUE = metrics.gauge(
    "packly_rfqs_overdue_open",
    "Published RFQs past their quotation deadline after the last close run.",
)
BATCH = 200


class NoPayload(JobPayload):
    pass


async def close_due(ctx: JobContext, payload: NoPayload) -> dict:
    closed = 0
    async with ctx.sessions() as session:
        now = await clock.db_clock(session)
        due = list(
            await session.scalars(
                select(Rfq.id)
                .where(Rfq.status == "published", Rfq.quote_deadline <= now)
                .order_by(Rfq.quote_deadline, Rfq.id)
                .limit(BATCH)
            )
        )
    for rfq_id in due:
        async with ctx.sessions() as session, session.begin():
            rfq = await session.scalar(
                select(Rfq)
                .where(Rfq.id == rfq_id)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if rfq is None:
                continue
            if await rfq_service.record_due_close(
                session, rfq, await clock.db_clock(session)
            ):
                closed += 1
    async with ctx.sessions() as session:
        now = await clock.db_clock(session)
        overdue = await session.scalar(
            select(func.count())
            .select_from(Rfq)
            .where(Rfq.status == "published", Rfq.quote_deadline <= now)
        )
    OVERDUE.set(overdue or 0)
    if closed:
        log.info("rfqs_closed_at_deadline", count=closed)
    return {"closed": closed, "overdue": overdue or 0}


job_kind(
    "sourcing.close_due",
    NoPayload,
    queue="maintenance",
    max_attempts=3,
    timeout_s=120,
    lease_s=300,
)(close_due)
