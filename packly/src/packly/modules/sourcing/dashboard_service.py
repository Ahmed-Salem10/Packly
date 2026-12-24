"""The buyer's dashboard: counts, six months, and the newest events.

Every number is counted from the path organization's own rows. Quotations
follow ``visibility``: only submitted ones count, and a draft never shows up.
Months are Cairo calendar months by the database clock.
"""

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Organizations
from packly.modules.orders.models import Order
from packly.modules.sourcing.models import Quotation, QuotationRevision, Rfq
from packly.modules.sourcing.schemas import (
    BuyerDashboard,
    DashboardEvent,
    DashboardMonth,
)
from packly.modules.sourcing.visibility import VISIBLE_REVISION

ACTIVE_ORDERS = ("pending_confirmation", "confirmed", "in_progress")
EVENTS = 5

_MONTHS = text(
    """
    WITH months AS (
        SELECT generate_series(
            date_trunc('month', clock_timestamp() AT TIME ZONE 'Africa/Cairo')
                - interval '5 months',
            date_trunc('month', clock_timestamp() AT TIME ZONE 'Africa/Cairo'),
            interval '1 month') AS m
    ), first_offers AS (
        SELECT min(r.submitted_at) AS at
        FROM quotations q JOIN quotation_revisions r ON r.quotation_id = q.id
        WHERE q.buyer_org_id = :org AND q.status = 'submitted'
          AND r.status IN ('submitted', 'superseded')
        GROUP BY q.id
    )
    SELECT to_char(m, 'YYYY-MM') AS month,
        (SELECT count(*) FROM rfqs WHERE buyer_org_id = :org
            AND date_trunc('month', created_at AT TIME ZONE 'Africa/Cairo') = m) AS rfqs,
        (SELECT count(*) FROM first_offers
            WHERE date_trunc('month', at AT TIME ZONE 'Africa/Cairo') = m) AS quotations
    FROM months ORDER BY m
    """
)


async def read(db: AsyncSession, org_id: uuid.UUID) -> BuyerDashboard:
    offers = (
        select(
            Quotation.rfq_id.label("rfq_id"),
            func.min(QuotationRevision.submitted_at).label("at"),
        )
        .join(QuotationRevision, QuotationRevision.quotation_id == Quotation.id)
        .where(
            Quotation.buyer_org_id == org_id,
            Quotation.status == "submitted",
            QuotationRevision.status.in_(VISIBLE_REVISION),
        )
        .group_by(Quotation.id, Quotation.rfq_id)
        .subquery()
    )
    first = (
        select(offers.c.rfq_id, func.min(offers.c.at).label("at"))
        .group_by(offers.c.rfq_id)
        .subquery()
    )
    wait = await db.scalar(
        select(func.avg(func.extract("epoch", first.c.at - Rfq.published_at)))
        .select_from(first)
        .join(Rfq, Rfq.id == first.c.rfq_id)
        .where(Rfq.published_at.is_not(None))
    )
    months = (await db.execute(_MONTHS, {"org": org_id})).all()
    return BuyerDashboard(
        rfqs=await db.scalar(
            select(func.count()).select_from(Rfq).where(Rfq.buyer_org_id == org_id)
        )
        or 0,
        quotations=await db.scalar(select(func.count()).select_from(offers)) or 0,
        active_orders=await db.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.buyer_org_id == org_id, Order.status.in_(ACTIVE_ORDERS))
        )
        or 0,
        first_quotation_hours=None if wait is None else round(float(wait) / 3600, 1),
        months=[
            DashboardMonth(month=m.month, rfqs=m.rfqs, quotations=m.quotations)
            for m in months
        ],
        activity=await _activity(db, org_id),
    )


async def _activity(db: AsyncSession, org_id: uuid.UUID) -> list[DashboardEvent]:
    """The newest of each kind, merged; an order appears once, as it is now."""
    published = await db.execute(
        select(Rfq.id, Rfq.number, Rfq.title, Rfq.published_at)
        .where(Rfq.buyer_org_id == org_id, Rfq.published_at.is_not(None))
        .order_by(Rfq.published_at.desc())
        .limit(EVENTS)
    )
    events = [
        DashboardEvent(kind="rfq_published", id=i, number=n, title=t, at=at)
        for i, n, t, at in published
    ]
    received = await db.execute(
        select(
            Rfq.id,
            Rfq.number,
            Rfq.title,
            Organizations.name,
            QuotationRevision.submitted_at,
        )
        .join(Quotation, Quotation.rfq_id == Rfq.id)
        .join(QuotationRevision, QuotationRevision.id == Quotation.current_revision_id)
        .join(Organizations, Organizations.id == Quotation.factory_org_id)
        .where(
            Quotation.buyer_org_id == org_id,
            Quotation.status == "submitted",
            QuotationRevision.status == "submitted",
        )
        .order_by(QuotationRevision.submitted_at.desc())
        .limit(EVENTS)
    )
    events += [
        DashboardEvent(
            kind="quotation_received", id=i, number=n, title=t, factory_name=f, at=at
        )
        for i, n, t, f, at in received
    ]
    changed = func.greatest(
        Order.created_at,
        Order.confirmed_at,
        Order.started_at,
        Order.completed_at,
        Order.ended_at,
    )
    orders = await db.execute(
        select(
            Order.id,
            Order.number,
            Order.rfq_title,
            Order.factory_name,
            Order.status,
            changed,
        )
        .where(Order.buyer_org_id == org_id)
        .order_by(changed.desc())
        .limit(EVENTS)
    )
    events += [
        DashboardEvent(
            kind="order",
            id=i,
            number=n,
            title=t,
            factory_name=f,
            order_status=s,
            at=at,
        )
        for i, n, t, f, s, at in orders
    ]
    return sorted(events, key=lambda e: e.at, reverse=True)[:EVENTS]
