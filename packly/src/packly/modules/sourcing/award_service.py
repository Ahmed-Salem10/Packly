"""Buyer reads of quotations, the comparison and the award (Phase 5, Step
5.3; workflows section 5, A1; product spec 6.4).

Reads (E28–E31) follow the visibility rule (``visibility``): open
quotations, no ranking or recommendation. The comparison is built from one
query set per RFQ; an RFQ item without a line is "not quoted" (no value,
never zero) and totals cover quoted lines only (PD5-20, FR-AWD-03/04).

The award (A1, owner only in the router) runs in one transaction with the
order and its snapshot (PD5-08): key (router) → buyer and factory
organizations FOR SHARE (sorted) → RFQ FOR UPDATE → invitation FOR SHARE →
quotation FOR UPDATE → database clock → R7 if due → preconditions in the
workflow's order → award, RFQ ``awarded`` with its pointer, order
(``orders.service.create_from_award``), audit ``award.created``,
notification ``rfq.awarded``.

Step 5.4: ``on_order_transition`` (registered in
``orders.transitions.TRANSITION_HOOKS``) tells the other factories they were
not selected when the order is confirmed (PD5-52) and ends the award when the
order ends before completion (R10).
"""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.modules.identity.models import Memberships, Organizations
from packly.modules.orders import service as orders
from packly.modules.orders import transitions
from packly.modules.orders.models import Order
from packly.modules.orders.snapshot import (
    AgreedCharge,
    AgreedDocument,
    AgreedItem,
    AgreedTerms,
    ExcludedItem,
)
from packly.modules.sourcing import (
    clock,
    locks,
    quotation_service,
    rfq_service,
    visibility,
)
from packly.modules.sourcing import notify as notices
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.models import (
    Quotation,
    QuotationAttachment,
    QuotationCharge,
    QuotationItem,
    QuotationRevision,
    Rfq,
    RfqAttachment,
    RfqAward,
    RfqInvitation,
    RfqItem,
)
from packly.modules.sourcing.schemas import (
    AwardWrite,
    BuyerQuotationRead,
    BuyerQuotationSummary,
    ChargeRead,
    Comparison,
    ComparisonCell,
    ComparisonColumn,
    ComparisonItem,
    ComparisonRevision,
    ComparisonRfq,
    Coverage,
    FactoryRef,
    LineRead,
    RevisionRead,
    RfqAwardRef,
)

EXPIRING_SOON = timedelta(days=3)  # FR-AWD-04


def _error(code: str, message: str, status: int = 409, **details) -> AppError:
    return AppError(code, message, status, details=details or None)


# ───────────────────────── reads ─────────────────────────


async def _factories(
    db: AsyncSession, org_ids: set[uuid.UUID]
) -> dict[uuid.UUID, Organizations]:
    if not org_ids:
        return {}
    return {
        o.id: o
        for o in await db.scalars(
            select(Organizations).where(Organizations.id.in_(org_ids))
        )
    }


def _ref(org: Organizations) -> FactoryRef:
    return FactoryRef(
        organization_id=org.id,
        name=org.name,
        verified=org.verified,
        logo_file_id=org.logo_file_id,
    )


async def _conflicted(
    db: AsyncSession, buyer_org_id: uuid.UUID, factory_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    """PD5-35: factories sharing a current member with the buyer."""
    if not factory_ids:
        return set()
    buyer_members = select(Memberships.user_id).where(
        Memberships.organization_id == buyer_org_id
    )
    return set(
        await db.scalars(
            select(Memberships.organization_id)
            .where(
                Memberships.organization_id.in_(factory_ids),
                Memberships.user_id.in_(buyer_members),
            )
            .distinct()
        )
    )


async def _awarded_quotations(db: AsyncSession, rfq_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        await db.scalars(select(RfqAward.quotation_id).where(RfqAward.rfq_id == rfq_id))
    )


def _rfq_refusal(rfq: Rfq, now: datetime) -> str | None:
    """Why no quotation of this RFQ can be awarded now (workflow step 2)."""
    effective = rfq_service.effective_status(rfq, now)
    if effective == "closed":
        return None
    if effective == "awarded":
        return "award_exists"
    if effective == "cancelled":
        return "rfq_not_awardable"
    return "rfq_not_closed"


async def _visible_quotations(
    db: AsyncSession, rfq: Rfq, statuses: tuple[str, ...]
) -> list[tuple[Quotation, RfqInvitation]]:
    result = await db.execute(
        select(Quotation, RfqInvitation)
        .join(RfqInvitation, RfqInvitation.id == Quotation.invitation_id)
        .where(Quotation.rfq_id == rfq.id, Quotation.status.in_(statuses))
        .order_by(RfqInvitation.invited_at, RfqInvitation.id)
    )
    return [(q, i) for q, i in result]


async def buyer_list(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID
) -> list[BuyerQuotationSummary]:
    """E28: submitted and withdrawn quotations in invitation order."""
    rfq = await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)
    now = await clock.db_clock(db)
    today = await clock.cairo_date(db, now)
    rows = await _visible_quotations(db, rfq, visibility.VISIBLE_QUOTATION)
    factories = await _factories(db, {q.factory_org_id for q, _ in rows})
    current_ids = [q.current_revision_id for q, _ in rows if q.status == "submitted"]
    revisions = {
        r.id: r
        for r in (
            await db.scalars(
                select(QuotationRevision).where(QuotationRevision.id.in_(current_ids))
            )
            if current_ids
            else []
        )
    }
    item_count = len(
        list(await db.scalars(select(RfqItem.id).where(RfqItem.rfq_id == rfq.id)))
    )
    quoted: dict[uuid.UUID, int] = {}
    if revisions:
        quoted = {
            rid: int(n)
            for rid, n in (
                await db.execute(
                    select(QuotationItem.revision_id, func.count())
                    .where(QuotationItem.revision_id.in_(list(revisions)))
                    .group_by(QuotationItem.revision_id)
                )
            )
        }
    refusals = await _refusals(db, rfq, now, today, rows, revisions)
    out = []
    for quotation, _ in rows:
        revision = (
            revisions.get(quotation.current_revision_id)
            if quotation.status == "submitted" and quotation.current_revision_id
            else None
        )
        out.append(
            BuyerQuotationSummary(
                id=quotation.id,
                invitation_id=quotation.invitation_id,
                status=quotation.status,  # type: ignore[arg-type]
                factory=_ref(factories[quotation.factory_org_id]),
                current_revision_no=revision.revision_no if revision else None,
                submitted_at=revision.submitted_at if revision else None,
                coverage=Coverage(
                    quoted_items=quoted.get(revision.id, 0), rfq_items=item_count
                )
                if revision
                else None,
                total=revision.total if revision else None,
                total_excluding_vat=revision.items_subtotal + revision.charges_total
                if revision
                else None,
                valid_until=revision.valid_until if revision else None,
                expired=bool(revision and revision.valid_until < today),
                withdraw_reason=quotation.withdraw_reason,  # type: ignore[arg-type]
                awardable=refusals.get(quotation.id) is None,
            )
        )
    return out


async def _refusals(
    db: AsyncSession,
    rfq: Rfq,
    now: datetime,
    today: date,
    rows: list[tuple[Quotation, RfqInvitation]],
    revisions: dict[uuid.UUID, QuotationRevision],
) -> dict[uuid.UUID, str | None]:
    """The award precondition each quotation would fail now (None: eligible).
    The award itself re-checks everything under its locks."""
    rfq_reason = _rfq_refusal(rfq, now)
    factories = await _factories(db, {q.factory_org_id for q, _ in rows})
    conflicted = await _conflicted(db, rfq.buyer_org_id, set(factories))
    awarded = await _awarded_quotations(db, rfq.id)
    out: dict[uuid.UUID, str | None] = {}
    for quotation, invitation in rows:
        revision = revisions.get(quotation.current_revision_id or uuid.UUID(int=0))
        reason: str | None
        if rfq_reason is not None:
            reason = rfq_reason
        elif quotation.status != "submitted" or revision is None:
            reason = "quotation_not_submitted"
        elif revision.valid_until < today:
            reason = "quotation_expired"
        elif invitation.status != "accepted":
            reason = "invitation_not_accepted"
        elif not factories[quotation.factory_org_id].verified:
            reason = "factory_not_verified"
        elif factories[quotation.factory_org_id].suspended_at is not None:
            reason = "factory_suspended"
        elif quotation.factory_org_id in conflicted:
            reason = "conflict_of_interest"
        elif quotation.id in awarded:
            reason = "quotation_already_awarded"
        else:
            reason = None
        out[quotation.id] = reason
    return out


async def buyer_read(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, quotation_id: uuid.UUID
) -> BuyerQuotationRead:
    """E29: current revision (submitted only) and labelled history."""
    return await quotation_view(db, ctx.org_id, rfq_id, quotation_id)


async def quotation_view(
    db: AsyncSession,
    buyer_org_id: uuid.UUID,
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
) -> BuyerQuotationRead:
    """The buyer's view of a quotation (E29; staff E46 passes the RFQ's
    buyer): never a draft (404)."""
    _, quotation = await visibility.buyer_quotation(
        db, buyer_org_id, rfq_id, quotation_id
    )
    today = await clock.cairo_today(db)
    revisions = list(
        await db.scalars(
            select(QuotationRevision)
            .where(
                QuotationRevision.quotation_id == quotation.id,
                QuotationRevision.status.in_(visibility.VISIBLE_REVISION),
            )
            .order_by(QuotationRevision.revision_no.desc())
        )
    )
    current: RevisionRead | None = None
    history: list[RevisionRead] = []
    for revision in revisions:
        read = await quotation_service.revision_read(db, revision, quotation, today)
        if (
            quotation.status == "submitted"
            and revision.id == quotation.current_revision_id
        ):
            current = read
        else:
            history.append(read)
    factory = await db.get(Organizations, quotation.factory_org_id)
    assert factory is not None
    return BuyerQuotationRead(
        id=quotation.id,
        status=quotation.status,  # type: ignore[arg-type]
        withdraw_reason=quotation.withdraw_reason,  # type: ignore[arg-type]
        factory=_ref(factory),
        current_revision=current,
        history=history,
    )


async def buyer_revision(
    db: AsyncSession,
    ctx: SideContext,
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> RevisionRead:
    """E30: any submitted or superseded revision; never a draft (404)."""
    _, quotation, revision = await visibility.buyer_revision(
        db, ctx.org_id, rfq_id, quotation_id, revision_id
    )
    return await quotation_service.revision_read(
        db, revision, quotation, await clock.cairo_today(db)
    )


def record_attachment_view(
    db: AsyncSession, ctx: SideContext, quotation: Quotation
) -> None:
    audit.record(
        db,
        action="quotation.attachment_viewed",
        target_type="quotation",
        target_id=quotation.id,
        actor_user_id=ctx.user_id,
        organization_id=ctx.org_id,
    )


async def comparison(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID
) -> Comparison:
    """E31: submitted quotations only, current revisions, invitation order."""
    rfq = await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)
    now = await clock.db_clock(db)
    today = await clock.cairo_date(db, now)
    items = list(
        await db.scalars(
            select(RfqItem).where(RfqItem.rfq_id == rfq.id).order_by(RfqItem.position)
        )
    )
    rows = [
        (q, i)
        for q, i in await _visible_quotations(db, rfq, ("submitted",))
        if q.current_revision_id is not None
    ]
    revision_ids = [q.current_revision_id for q, _ in rows]
    revisions = {
        r.id: r
        for r in (
            await db.scalars(
                select(QuotationRevision).where(QuotationRevision.id.in_(revision_ids))
            )
            if revision_ids
            else []
        )
    }
    lines: dict[uuid.UUID, dict[uuid.UUID, QuotationItem]] = {
        rid: {} for rid in revisions
    }
    charges: dict[uuid.UUID, list[QuotationCharge]] = {rid: [] for rid in revisions}
    if revisions:
        for row in await db.scalars(
            select(QuotationItem).where(QuotationItem.revision_id.in_(list(revisions)))
        ):
            lines[row.revision_id][row.rfq_item_id] = row
        for charge in await db.scalars(
            select(QuotationCharge)
            .where(QuotationCharge.revision_id.in_(list(revisions)))
            .order_by(QuotationCharge.revision_id, QuotationCharge.position)
        ):
            charges[charge.revision_id].append(charge)
    factories = await _factories(db, {q.factory_org_id for q, _ in rows})
    refusals = await _refusals(db, rfq, now, today, rows, revisions)
    columns = []
    for quotation, _ in rows:
        assert quotation.current_revision_id is not None
        revision = revisions[quotation.current_revision_id]
        own = lines[revision.id]
        cells = []
        differs = False
        for item in items:
            line = own.get(item.id)
            if line is None:
                cells.append(
                    ComparisonCell(rfq_item_id=item.id, not_quoted=True, line=None)
                )
                continue
            q_diff = line.offered_quantity != item.quantity
            u_diff = line.unit != item.unit
            differs = differs or q_diff or u_diff
            cells.append(
                ComparisonCell(
                    rfq_item_id=item.id,
                    not_quoted=False,
                    line=LineRead(
                        rfq_item_id=item.id,
                        position=item.position,
                        name=item.name,
                        requested_quantity=item.quantity,
                        requested_unit=item.unit,
                        offered_quantity=line.offered_quantity,
                        unit=line.unit,
                        unit_price=line.unit_price,
                        line_total=line.line_total,
                        moq=line.moq,
                        lead_days=line.lead_days,
                        deviates=line.deviates,
                        deviation_note=line.deviation_note,
                        notes=line.notes,
                        quantity_differs=q_diff,
                        unit_differs=u_diff,
                    ),
                )
            )
        quoted = len(own)
        reason = refusals[quotation.id]
        columns.append(
            ComparisonColumn(
                quotation_id=quotation.id,
                status="submitted",
                factory=_ref(factories[quotation.factory_org_id]),
                revision=ComparisonRevision(
                    id=revision.id,
                    revision_no=revision.revision_no,
                    submitted_at=revision.submitted_at,
                    charges=[
                        ChargeRead(
                            position=c.position,
                            kind=c.kind,  # type: ignore[arg-type]
                            description=c.description,
                            amount=c.amount,
                        )
                        for c in charges[revision.id]
                    ],
                    items_subtotal=revision.items_subtotal,
                    charges_total=revision.charges_total,
                    total_excluding_vat=revision.items_subtotal
                    + revision.charges_total,
                    vat_treatment=revision.vat_treatment,  # type: ignore[arg-type]
                    tax_rate_percent=revision.tax_rate_percent,
                    tax_amount=revision.tax_amount,
                    total=revision.total,
                    payment_terms=revision.payment_terms,  # type: ignore[arg-type]
                    deposit_percent=revision.deposit_percent,
                    net_days=revision.net_days,
                    payment_note=revision.payment_note,
                    delivery_method=revision.delivery_method,  # type: ignore[arg-type]
                    delivery_days=revision.delivery_days,
                    valid_until=revision.valid_until,
                    expired=revision.valid_until < today,
                    expiring_soon=today
                    <= revision.valid_until
                    <= today + EXPIRING_SOON,
                    # Labelled as an estimate (FR-AWD-04).
                    estimated_days=max((li.lead_days for li in own.values()), default=0)
                    + revision.delivery_days,
                    like_for_like=quoted == len(items) and not differs,
                    zero_price=any(li.unit_price == 0 for li in own.values()),
                ),
                coverage=Coverage(quoted_items=quoted, rfq_items=len(items)),
                cells=cells,
                awardable=reason is None,
                not_awardable_reason=reason,
            )
        )
    return Comparison(
        rfq=ComparisonRfq(
            id=rfq.id,
            number=rfq.number,
            title=rfq.title,
            currency=rfq.currency,
            status=rfq.status,  # type: ignore[arg-type]
            effective_status=rfq_service.effective_status(rfq, now),  # type: ignore[arg-type]
            version=rfq.version,
            items=[
                ComparisonItem(
                    id=i.id,
                    position=i.position,
                    name=i.name,
                    quantity=i.quantity,
                    unit=i.unit,
                )
                for i in items
            ],
        ),
        columns=columns,
        server_time=now,
    )


async def award_ref(db: AsyncSession, rfq: Rfq) -> RfqAwardRef | None:
    """The active award for the buyer's RFQ view (never sent to factories)."""
    if rfq.active_award_id is None:
        return None
    row = (
        await db.execute(
            select(Order.id, Order.number, Order.factory_name).where(
                Order.award_id == rfq.active_award_id
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return RfqAwardRef(order_id=row[0], order_number=row[1], factory_name=row[2])


# ───────────────────────── A1: award ─────────────────────────


async def _terms(
    db: AsyncSession,
    rfq: Rfq,
    revision: QuotationRevision,
    buyer: Organizations,
    factory: Organizations,
) -> AgreedTerms:
    """The snapshot (PD5-18): vocabulary labels resolved now; RFQ items
    without a line become excluded items (PD5-54)."""
    items = await rfq_service.items_of(db, rfq.id)
    lines = {
        line.rfq_item_id: line
        for line in await db.scalars(
            select(QuotationItem).where(QuotationItem.revision_id == revision.id)
        )
    }
    charges = list(
        await db.scalars(
            select(QuotationCharge)
            .where(QuotationCharge.revision_id == revision.id)
            .order_by(QuotationCharge.position)
        )
    )
    rfq_files = list(
        await db.scalars(
            select(RfqAttachment)
            .where(RfqAttachment.rfq_id == rfq.id)
            .order_by(RfqAttachment.position)
        )
    )
    quotation_files = list(
        await db.scalars(
            select(QuotationAttachment)
            .where(QuotationAttachment.revision_id == revision.id)
            .order_by(QuotationAttachment.position)
        )
    )
    governorate = await rfq_service.label_of(db, rfq.delivery_governorate_id)
    assert rfq.target_delivery_date is not None
    agreed: list[AgreedItem] = []
    excluded: list[ExcludedItem] = []
    for item in items:
        line = lines.get(item.id)
        if line is None:
            excluded.append(
                ExcludedItem(
                    rfq_item_id=item.id,
                    position=item.position,
                    name=item.name,
                    quantity=item.quantity,
                    unit=item.unit,
                )
            )
            continue
        agreed.append(
            AgreedItem(
                position=item.position,
                rfq_item_id=item.id,
                name=item.name,
                packaging_type_label=item.packaging_type.label_ar,
                product_type_label=item.product_type.label_ar
                if item.product_type
                else None,
                material_label=item.material.label_ar,
                printing_method_label=item.printing_method.label_ar
                if item.printing_method
                else None,
                finish_labels=tuple(f.label_ar for f in item.finishes),
                length_mm=item.length_mm,
                width_mm=item.width_mm,
                height_mm=item.height_mm,
                colors_count=item.colors_count,
                quality_requirements=item.quality_requirements,
                item_notes=item.notes,
                attributes=tuple((a.name, a.value) for a in item.attributes),
                requested_quantity=item.quantity,
                requested_unit=item.unit,
                offered_quantity=line.offered_quantity,
                offered_unit=line.unit,
                unit_price=line.unit_price,
                line_total=line.line_total,
                moq=line.moq,
                lead_days=line.lead_days,
                deviates=line.deviates,
                deviation_note=line.deviation_note,
                line_notes=line.notes,
            )
        )
    documents = [
        AgreedDocument(
            position=n,
            file_id=a.file_id,
            owner_org_id=rfq.buyer_org_id,
            source="rfq",
        )
        for n, a in enumerate(rfq_files, start=1)
    ]
    documents += [
        AgreedDocument(
            position=len(rfq_files) + n,
            file_id=a.file_id,
            owner_org_id=revision.factory_org_id,
            source="quotation",
        )
        for n, a in enumerate(quotation_files, start=1)
    ]
    return AgreedTerms(
        rfq_number=rfq.number,
        rfq_title=rfq.title,
        buyer_name=buyer.name,
        factory_name=factory.name,
        currency=revision.currency,
        items_subtotal=revision.items_subtotal,
        charges_total=revision.charges_total,
        vat_treatment=revision.vat_treatment,
        tax_rate_percent=revision.tax_rate_percent,
        tax_amount=revision.tax_amount,
        total=revision.total,
        payment_terms=revision.payment_terms,
        deposit_percent=revision.deposit_percent,
        net_days=revision.net_days,
        payment_note=revision.payment_note,
        delivery_method=revision.delivery_method,
        delivery_days=revision.delivery_days,
        delivery_governorate_label=governorate,
        delivery_address=rfq.delivery_address,
        target_delivery_date=rfq.target_delivery_date,
        valid_until=revision.valid_until,
        commercial_notes=revision.commercial_notes,
        rfq_item_count=len(items),
        items=tuple(agreed),
        charges=tuple(
            AgreedCharge(
                position=c.position,
                kind=c.kind,
                description=c.description,
                amount=c.amount,
            )
            for c in charges
        ),
        documents=tuple(documents),
        excluded_items=tuple(excluded),
    )


async def award(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, data: AwardWrite
) -> tuple[RfqAward, Order, Rfq]:
    """A1. The router has checked the owner role and begun the key."""
    await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)  # 404 first
    # Unlocked read for the factory ID; re-read under the locks below. A
    # quotation that was never submitted does not exist for the buyer (404).
    found = await db.scalar(
        select(Quotation).where(
            Quotation.id == data.quotation_id,
            Quotation.rfq_id == rfq_id,
            Quotation.buyer_org_id == ctx.org_id,
            Quotation.status.in_(visibility.VISIBLE_QUOTATION),
        )
    )
    if found is None:
        raise NotFound("quotation")
    orgs = await locks.share_organizations(db, [ctx.org_id, found.factory_org_id])
    rfq = await locks.lock_rfq(db, rfq_id, ctx.org_id)
    if rfq is None:
        raise rfq_service.rfq_not_found()
    invitation = await locks.lock_invitation(db, found.invitation_id, shared=True)
    quotation = await locks.lock_quotation(db, found.invitation_id)
    assert invitation is not None and quotation is not None
    now = await clock.db_clock(db)

    before = rfq.version
    due_closed = await rfq_service.record_due_close(db, rfq, now)
    # 2. state
    if rfq.status != "closed":
        reason = _rfq_refusal(rfq, now)
        messages = {
            "award_exists": "This RFQ already has an active award.",
            "rfq_not_awardable": "A cancelled RFQ cannot be awarded.",
            "rfq_not_closed": "Close the RFQ before awarding it.",
        }
        code = reason or "rfq_not_closed"
        raise _error(code, messages[code])
    # 3. version (a close recorded just now is not a client conflict)
    if data.version not in ((before, rfq.version) if due_closed else (rfq.version,)):
        raise rfq_service.version_mismatch()
    # 4. quotation state
    if quotation.status != "submitted":
        raise _error(
            "quotation_not_submitted", "This quotation is not an active offer."
        )
    # 5. the stale-award guard
    if quotation.current_revision_id != data.revision_id:
        raise _error(
            "revision_superseded",
            "This revision is no longer the current offer; reload.",
            current_revision_id=str(quotation.current_revision_id),
        )
    revision = await db.get(QuotationRevision, data.revision_id)
    assert revision is not None and revision.status == "submitted"
    # 6. validity (an order never expires once created, PD5-51, PD5-58)
    if revision.valid_until < await clock.cairo_date(db, now):
        raise _error("quotation_expired", "This quotation's validity has ended.")
    # 7. invitation
    if invitation.status != "accepted":
        raise _error(
            "invitation_not_accepted", "The factory's invitation is not active."
        )
    # 8. verification
    factory = orgs.get(quotation.factory_org_id)
    buyer = orgs.get(ctx.org_id)
    assert buyer is not None
    if factory is None or not factory.verified:
        raise _error("factory_not_verified", "The factory is no longer verified.")
    if factory.suspended_at is not None:
        raise _error("factory_suspended", "The factory's account is suspended.")
    # 9. conflict of interest (PD5-35)
    if await _conflicted(db, ctx.org_id, {quotation.factory_org_id}):
        raise _error(
            "conflict_of_interest",
            "The factory shares a member with your organization.",
            organization_ids=[str(quotation.factory_org_id)],
        )
    # 10. never awarded before (UNIQUE (quotation_id) is the backstop)
    if await db.scalar(
        select(RfqAward.id).where(RfqAward.quotation_id == quotation.id)
    ):
        raise _error("quotation_already_awarded", "This quotation was awarded before.")

    terms = await _terms(db, rfq, revision, buyer, factory)
    record = RfqAward(
        rfq_id=rfq.id,
        buyer_org_id=rfq.buyer_org_id,
        quotation_id=quotation.id,
        revision_id=revision.id,
        factory_org_id=quotation.factory_org_id,
        status="active",
        awarded_by=ctx.user_id,
        awarded_at=now,
        note=data.note,
    )
    db.add(record)
    await db.flush()
    rfq.status = "awarded"
    rfq.active_award_id = record.id
    rfq.awarded_at = now
    rfq.version += 1
    await db.flush()
    order = await orders.create_from_award(
        db,
        award_id=record.id,
        rfq_id=rfq.id,
        buyer_org_id=rfq.buyer_org_id,
        factory_org_id=quotation.factory_org_id,
        revision_id=revision.id,
        actor_user_id=ctx.user_id,
        terms=terms,
    )
    audit.record(
        db,
        action="award.created",
        target_type="rfq",
        target_id=rfq.id,
        actor_user_id=ctx.user_id,
        organization_id=ctx.org_id,
        metadata={
            "quotation_id": str(quotation.id),
            "revision_id": str(revision.id),
            "order_id": str(order.id),
        },
    )
    await notices.awarded(db, order.factory_org_id, order.id, order.number)
    return record, order, rfq


# ───────────────────────── Step 5.4: order transitions ─────────────────────────


async def _not_selected(db: AsyncSession, order: Order, now: datetime) -> None:
    """PD5-52: at confirmation (O2), every other factory with a submitted
    quotation whose invitation was never told is told now, once. The RFQ is
    locked exclusively, so no factory-side write interleaves."""
    rows = await db.scalars(
        select(RfqInvitation)
        .join(Quotation, Quotation.invitation_id == RfqInvitation.id)
        .where(
            RfqInvitation.rfq_id == order.rfq_id,
            RfqInvitation.factory_org_id != order.factory_org_id,
            RfqInvitation.not_selected_at.is_(None),
            Quotation.status == "submitted",
        )
        .order_by(RfqInvitation.invited_at, RfqInvitation.id)
        .execution_options(populate_existing=True)
    )
    invitations = list(rows)
    if not invitations:
        return
    rfq = await db.get(Rfq, order.rfq_id)
    assert rfq is not None
    for invitation in invitations:
        invitation.not_selected_at = now
        await notices.to_org(
            db,
            invitation.factory_org_id,
            "rfq.not_selected",
            rfq,
            {"invitation_id": invitation.id},
        )
    await db.flush()


async def _end_award(db: AsyncSession, change: transitions.Change) -> None:
    """R10: the active award ended before completion (O3, O4, O7, O8). The
    RFQ's pointer is cleared first (the foreign key needs the award active
    while pointed to), then the award's status is set: ``declined`` (O3),
    ``withdrawn`` (O4, the buyer before confirmation) or ``cancelled`` (O7,
    O8). The RFQ returns to ``closed`` and is not reopened (PD5-39);
    ``awarded_at`` stays until the next award. Audit ``rfq.closed`` with
    reason ``award_ended`` (actor: system); no notification to other
    factories (the order transition notifies)."""
    order = change.order
    rfq = await db.scalar(
        select(Rfq)
        .where(Rfq.id == order.rfq_id)
        .execution_options(populate_existing=True)
    )
    record = await db.scalar(
        select(RfqAward)
        .where(RfqAward.id == order.award_id)
        .execution_options(populate_existing=True)
    )
    assert rfq is not None and record is not None
    assert rfq.status == "awarded" and rfq.active_award_id == record.id
    assert record.status == "active"
    rfq.status = "closed"
    rfq.active_award_id = None
    rfq.version += 1
    await db.flush()
    if change.action == "decline":
        record.status = "declined"
    elif change.ended_from == "pending_confirmation":
        record.status = "withdrawn"
    else:
        record.status = "cancelled"
    record.ended_at = change.now
    await db.flush()
    audit.record(
        db,
        action="rfq.closed",
        target_type="rfq",
        target_id=rfq.id,
        actor_user_id=None,
        organization_id=rfq.buyer_org_id,
        metadata={"reason": "award_ended"},
    )


async def on_order_transition(db: AsyncSession, change: transitions.Change) -> None:
    """The sourcing side of an order transition, in its transaction (the RFQ
    and the award are already locked by ``orders.transitions``)."""
    if change.action == "confirm":
        await _not_selected(db, change.order, change.now)
    elif change.ended_from is not None:
        await _end_award(db, change)


if on_order_transition not in transitions.TRANSITION_HOOKS:
    transitions.TRANSITION_HOOKS.append(on_order_transition)
