"""What the Packly owner sees of the work on the platform.

Read-only sums and lists over requests, quotations and orders. A draft
request is listed by its number, title and dates only; a quotation that was
never submitted is listed without its price.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.errors import NotFound
from packly.modules.designs.models import BrandKit, PackagingDesign
from packly.modules.files.models import Files
from packly.modules.identity.models import Organizations, OrgType
from packly.modules.orders import service as orders
from packly.modules.orders.models import Order, OrderMessage
from packly.modules.sourcing.models import (
    Quotation,
    QuotationRevision,
    Rfq,
    RfqInvitation,
)
from packly.modules.sourcing.owner_schemas import (
    OwnerActivity,
    OwnerAttentionOrder,
    OwnerAttentionRfq,
    OwnerDesign,
    OwnerFile,
    OwnerFunnel,
    OwnerInvitation,
    OwnerOrderPage,
    OwnerOrderPath,
    OwnerOrderRow,
    OwnerOverview,
    OwnerPeriod,
    OwnerRfq,
    OwnerStatusCount,
)
from packly.modules.sourcing.rfq_service import effective_status

LIMIT = 50  # rows of each list on an organization's page
WAITING = timedelta(days=2)
ENDED = ("cancelled", "declined")

# Submitted quotations: a draft never counts.
_QUOTED = and_(Quotation.status == "submitted", Quotation.rfq_id == Rfq.id)


async def period_start(db: AsyncSession, period: OwnerPeriod) -> datetime | None:
    """``today`` is the Cairo calendar day; the others count back from now."""
    if period == "all":
        return None
    if period == "today":
        return await db.scalar(
            text(
                "SELECT date_trunc('day', clock_timestamp() AT TIME ZONE"
                " 'Africa/Cairo') AT TIME ZONE 'Africa/Cairo'"
            )
        )
    days = 7 if period == "week" else 30
    return await orders.db_clock(db) - timedelta(days=days)


async def overview(db: AsyncSession, period: OwnerPeriod) -> OwnerOverview:
    start = await period_start(db, period)
    now = await orders.db_clock(db)

    def since(column) -> ColumnElement[bool]:
        return true() if start is None else column >= start

    placed = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(Order.status == "completed"),
                func.count().filter(Order.status.in_(ENDED)),
                func.coalesce(
                    func.sum(Order.total).filter(Order.status.not_in(ENDED)), 0
                ),
            ).where(since(Order.created_at))
        )
    ).one()
    quoted = exists().where(_QUOTED)

    def with_order(*conditions: ColumnElement[bool]) -> ColumnElement[bool]:
        return exists().where(Order.rfq_id == Rfq.id, *conditions)

    funnel = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(quoted),
                func.count().filter(with_order()),
                func.count().filter(with_order(Order.confirmed_at.is_not(None))),
                func.count().filter(with_order(Order.status == "completed")),
            )
            .select_from(Rfq)
            .where(Rfq.published_at.is_not(None), since(Rfq.published_at))
        )
    ).one()
    joined = dict(
        (
            await db.execute(
                select(Organizations.type, func.count())
                .where(
                    Organizations.type.in_((OrgType.buyer, OrgType.factory)),
                    since(Organizations.created_at),
                )
                .group_by(Organizations.type)
            )
        )
        .tuples()
        .all()
    )
    late_orders = await db.scalars(
        select(Order)
        .where(
            or_(
                and_(
                    Order.status == "pending_confirmation",
                    Order.created_at < now - WAITING,
                ),
                and_(
                    Order.status.in_(("confirmed", "in_progress")),
                    Order.completion_requested_at < now - WAITING,
                ),
            )
        )
        .order_by(Order.created_at)
        .limit(20)
    )
    late_rfqs = await db.execute(
        select(Rfq, Organizations.name)
        .join(Organizations, Organizations.id == Rfq.buyer_org_id)
        .where(
            Rfq.status == "published",
            Rfq.quote_deadline > now,
            Rfq.published_at < now - WAITING,
            ~quoted,
        )
        .order_by(Rfq.published_at)
        .limit(20)
    )
    return OwnerOverview(
        period=period,
        order_value=placed[3],
        orders=placed[0],
        orders_completed=placed[1],
        orders_ended=placed[2],
        new_buyers=joined.get(OrgType.buyer, 0),
        new_factories=joined.get(OrgType.factory, 0),
        funnel=OwnerFunnel(
            sent=funnel[0],
            quoted=funnel[1],
            ordered=funnel[2],
            confirmed=funnel[3],
            completed=funnel[4],
        ),
        waiting_orders=[
            OwnerAttentionOrder(
                id=o.id,
                number=o.number,
                title=o.rfq_title,
                buyer_name=o.buyer_name,
                factory_name=o.factory_name,
                waiting_for="confirmation"
                if o.status == "pending_confirmation"
                else "completion",
                since=o.created_at
                if o.status == "pending_confirmation"
                else o.completion_requested_at,  # type: ignore[arg-type]
            )
            for o in late_orders
        ],
        waiting_rfqs=[
            OwnerAttentionRfq(
                buyer_org_id=r.buyer_org_id,
                number=r.number,
                title=r.title,
                buyer_name=buyer,
                since=r.published_at,
            )
            for r, buyer in late_rfqs
        ],
        server_time=now,
    )


def _row(order: Order) -> OwnerOrderRow:
    return OwnerOrderRow(
        id=order.id,
        number=order.number,
        title=order.rfq_title,
        buyer_org_id=order.buyer_org_id,
        buyer_name=order.buyer_name,
        factory_org_id=order.factory_org_id,
        factory_name=order.factory_name,
        total=order.total,
        status=order.status,  # type: ignore[arg-type]
        created_at=order.created_at,
    )


async def order_page(
    db: AsyncSession,
    *,
    period: OwnerPeriod,
    status: str | None,
    after: str | None,
    limit: int,
) -> OwnerOrderPage:
    start = await period_start(db, period)
    query = select(Order)
    if start is not None:
        query = query.where(Order.created_at >= start)
    if status is not None:
        query = query.where(Order.status == status)
    if after:
        created_at, last_id = orders.decode_cursor(after)
        query = query.where(
            or_(
                Order.created_at < created_at,
                and_(Order.created_at == created_at, Order.id < last_id),
            )
        )
    rows = list(
        await db.scalars(
            query.order_by(Order.created_at.desc(), Order.id.desc()).limit(limit + 1)
        )
    )
    page = rows[:limit]
    return OwnerOrderPage(
        items=[_row(o) for o in page],
        next_cursor=orders.encode_cursor(page[-1]) if len(rows) > limit else None,
    )


async def order_path(db: AsyncSession, order: Order) -> OwnerOrderPath:
    """The steps before the order itself (its own dates are on the order)."""
    rfq = await db.get(Rfq, order.rfq_id)
    assert rfq is not None
    invited, first_invited = (
        await db.execute(
            select(func.count(), func.min(RfqInvitation.created_at)).where(
                RfqInvitation.rfq_id == rfq.id
            )
        )
    ).one()
    quotes, lowest, highest, last_at = (
        await db.execute(
            select(
                func.count(),
                func.min(QuotationRevision.total),
                func.max(QuotationRevision.total),
                func.max(QuotationRevision.submitted_at),
            )
            .select_from(Quotation)
            .join(
                QuotationRevision, QuotationRevision.id == Quotation.current_revision_id
            )
            .where(Quotation.rfq_id == rfq.id, Quotation.status == "submitted")
        )
    ).one()
    return OwnerOrderPath(
        rfq_published_at=rfq.published_at,
        factories_invited=invited,
        invited_at=first_invited,
        quotations=quotes,
        lowest_total=lowest,
        highest_total=highest,
        last_quotation_at=last_at,
        chosen_at=order.created_at,
        messages=await db.scalar(
            select(func.count())
            .select_from(OrderMessage)
            .where(OrderMessage.order_id == order.id)
        )
        or 0,
    )


async def activity(db: AsyncSession, org_id: uuid.UUID) -> OwnerActivity:
    """Everything one buyer or factory organization did, newest first."""
    org = await db.get(Organizations, org_id)
    if org is None or OrgType(org.type) not in (OrgType.buyer, OrgType.factory):
        raise NotFound("organization")
    now = await orders.db_clock(db)
    mine = or_(Order.buyer_org_id == org_id, Order.factory_org_id == org_id)
    order_count, order_value = (
        await db.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(Order.total).filter(Order.status.not_in(ENDED)), 0
                ),
            ).where(mine)
        )
    ).one()
    order_rows = await db.scalars(
        select(Order)
        .where(mine)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(LIMIT)
    )

    invited = (
        select(func.count())
        .where(RfqInvitation.rfq_id == Rfq.id)
        .correlate(Rfq)
        .scalar_subquery()
    )
    quotes = select(func.count()).where(_QUOTED).correlate(Rfq).scalar_subquery()
    rfq_rows = await db.execute(
        select(Rfq, invited, quotes)
        .where(Rfq.buyer_org_id == org_id)
        .order_by(Rfq.created_at.desc(), Rfq.id.desc())
        .limit(LIMIT)
    )
    rfq_counts = await db.execute(
        select(Rfq.status, func.count())
        .where(Rfq.buyer_org_id == org_id)
        .group_by(Rfq.status)
        .order_by(Rfq.status)
    )

    invitation_rows = await db.execute(
        select(
            RfqInvitation,
            Rfq.number,
            Rfq.title,
            Organizations.name,
            Quotation.status,
            QuotationRevision.total,
            QuotationRevision.submitted_at,
        )
        .join(Rfq, Rfq.id == RfqInvitation.rfq_id)
        .join(Organizations, Organizations.id == RfqInvitation.buyer_org_id)
        .outerjoin(Quotation, Quotation.invitation_id == RfqInvitation.id)
        .outerjoin(
            QuotationRevision, QuotationRevision.id == Quotation.current_revision_id
        )
        .where(RfqInvitation.factory_org_id == org_id)
        .order_by(RfqInvitation.created_at.desc(), RfqInvitation.id.desc())
        .limit(LIMIT)
    )
    invitation_count = await db.scalar(
        select(func.count()).where(RfqInvitation.factory_org_id == org_id)
    )

    design_count = await db.scalar(
        select(func.count()).where(PackagingDesign.organization_id == org_id)
    )
    design_rows = await db.execute(
        select(
            PackagingDesign.id,
            PackagingDesign.name,
            PackagingDesign.kind,
            PackagingDesign.updated_at,
        )
        .where(PackagingDesign.organization_id == org_id)
        .order_by(PackagingDesign.updated_at.desc())
        .limit(LIMIT)
    )
    kept = and_(Files.organization_id == org_id, Files.status == "active")
    file_count, file_bytes = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(Files.size_bytes), 0)).where(
                kept
            )
        )
    ).one()
    file_rows = await db.scalars(
        select(Files).where(kept).order_by(Files.created_at.desc()).limit(LIMIT)
    )
    return OwnerActivity(
        limit=LIMIT,
        order_count=order_count,
        order_value=order_value,
        orders=[_row(o) for o in order_rows],
        rfq_counts=[
            OwnerStatusCount(status=status, count=n) for status, n in rfq_counts
        ],
        rfqs=[
            OwnerRfq(
                id=r.id,
                number=r.number,
                title=r.title,
                status=effective_status(r, now),  # type: ignore[arg-type]
                created_at=r.created_at,
                published_at=r.published_at,
                invited=n,
                quotations=q,
            )
            for r, n, q in rfq_rows
        ],
        invitation_count=invitation_count or 0,
        invitations=[
            OwnerInvitation(
                id=i.id,
                rfq_id=i.rfq_id,
                rfq_number=number,
                rfq_title=title,
                buyer_name=buyer,
                status=i.status,
                invited_at=i.created_at,
                quotation_status=q_status,
                # Never the price of an offer that was not sent.
                total=total if submitted_at is not None else None,
            )
            for i, number, title, buyer, q_status, total, submitted_at in (
                invitation_rows
            )
        ],
        design_count=design_count or 0,
        designs=[
            OwnerDesign(id=d.id, name=d.name, kind=d.kind, updated_at=d.updated_at)
            for d in design_rows
        ],
        has_brand_kit=bool(
            await db.scalar(select(exists().where(BrandKit.organization_id == org_id)))
        ),
        file_count=file_count,
        file_bytes=file_bytes,
        files=[
            OwnerFile(
                id=f.id,
                filename=f.filename,
                purpose=f.purpose,
                size_bytes=f.size_bytes,
                created_at=f.created_at,
            )
            for f in file_rows
        ],
    )
