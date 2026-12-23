"""Quotations and revisions (Phase 5, Step 5.2; workflows section 4, Q1–Q5).

One quotation per invitation; revisions are immutable once submitted
(trigger, INV-08). Members prepare drafts; only the owner submits and
withdraws (PD5-53, in the router). Every write takes the RFQ shared, then
the invitation shared, then the quotation (architecture 4.1), and reads the
database clock afterwards (PD5-43): a submission that waited for a lock past
the deadline is refused even before the close is recorded, and the submit
trigger refuses it again from ``clock_timestamp()`` (INV-21).

Partial quotations (PD5-20): a revision quotes at least one RFQ item at
submission; an item without a line is "not quoted", never zero. Prices and
charges exclude VAT; VAT is the factory's declared treatment (PD5-42).
"""

import re
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.db_errors import sqlstate
from packly.core.errors import AppError, NotFound
from packly.modules.files import scanning
from packly.modules.files.models import Files
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import clock, locks, money, rfq_service
from packly.modules.sourcing import notify as notices
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.invitation_service import lock_for_factory
from packly.modules.sourcing.models import (
    Quotation,
    QuotationAttachment,
    QuotationCharge,
    QuotationItem,
    QuotationRevision,
    Rfq,
    RfqInvitation,
    RfqItem,
)
from packly.modules.sourcing.schemas import (
    ChargeRead,
    FactoryQuotationRead,
    LineRead,
    QuotationDraftWrite,
    QuotationFileRead,
    RevisionRead,
)

MAX_VALIDITY = timedelta(days=180)  # PD5-51


def _error(code: str, message: str, status: int = 409, **details) -> AppError:
    return AppError(code, message, status, details=details or None)


def version_mismatch() -> AppError:
    return _error("version_mismatch", "This quotation was changed; reload and retry.")


def quotation_not_found() -> AppError:
    return NotFound("quotation")


def _audit(
    db: AsyncSession,
    action: audit.AuditAction,
    quotation: Quotation,
    ctx: SideContext,
    **metadata: object,
) -> None:
    audit.record(
        db,
        action=action,
        target_type="quotation",
        target_id=quotation.id,
        actor_user_id=ctx.user_id,
        organization_id=ctx.org_id,
        metadata=metadata,
    )


async def _locked(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID
) -> tuple[Rfq, RfqInvitation, Quotation | None, datetime]:
    rfq, invitation = await lock_for_factory(
        db, ctx, invitation_id, shared_invitation=True
    )
    quotation = await locks.lock_quotation(db, invitation.id)
    return rfq, invitation, quotation, await clock.db_clock(db)


async def _check_buyer_active(db: AsyncSession, rfq: Rfq) -> None:
    """Nobody can read an offer to a suspended buyer, so none is taken."""
    if await db.scalar(
        select(Organizations.suspended_at).where(Organizations.id == rfq.buyer_org_id)
    ):
        raise _error("buyer_suspended", "The buyer's account is suspended.")


async def _draft_of(db: AsyncSession, quotation: Quotation) -> QuotationRevision | None:
    return await db.scalar(
        select(QuotationRevision).where(
            QuotationRevision.quotation_id == quotation.id,
            QuotationRevision.status == "draft",
        )
    )


# The submit trigger's refusal of a submission at or after the deadline
# (migration f2a6c8e4b1d7, ``quotation_revision_submit``). The trigger raises
# several check violations; only this exact message, for this RFQ, is the
# deadline. Everything else stays an internal error.
_SUBMIT_WINDOW_REFUSAL = re.compile(
    r"quotation_revisions: RFQ ([0-9a-f-]{36}) is not open for quotations"
)
_CHECK_VIOLATION = "23514"


def _is_submit_window_refusal(error: IntegrityError, rfq_id: uuid.UUID) -> bool:
    """True only for the submit trigger's deadline refusal of this RFQ.

    The service checks the deadline after its locks, but the trigger reads
    ``clock_timestamp()`` again when the revision is written, so a deadline
    that passes in between is refused by the database (INV-21). The RFQ row
    is share-locked for the whole submission, so its status cannot change:
    the refusal can only mean that the deadline passed.
    """
    if sqlstate(error) != _CHECK_VIOLATION:
        return False
    message = getattr(getattr(error.orig, "__cause__", None), "message", None)
    if not isinstance(message, str):
        return False
    match = _SUBMIT_WINDOW_REFUSAL.fullmatch(message)
    return match is not None and match.group(1) == str(rfq_id)


def _check_open(rfq: Rfq, now: datetime) -> None:
    if not rfq_service.is_open(rfq, now):
        raise rfq_service.not_published()


def _check_accepted(invitation: RfqInvitation) -> None:
    if invitation.status != "accepted":
        raise _error("invitation_not_accepted", "Accept the invitation first.")


# ───────────────────────── Q1, Q2: save a draft ─────────────────────────


async def _validate(
    db: AsyncSession, ctx: SideContext, rfq: Rfq, data: QuotationDraftWrite
) -> tuple[dict[uuid.UUID, RfqItem], money.Totals]:
    if data.currency != rfq.currency:
        raise _error(
            "currency_mismatch",
            "The currency must be the RFQ's.",
            422,
            currency=rfq.currency,
        )
    items = {
        i.id: i
        for i in await db.scalars(select(RfqItem).where(RfqItem.rfq_id == rfq.id))
    }
    unknown = [
        str(line.rfq_item_id) for line in data.lines if line.rfq_item_id not in items
    ]
    if unknown:
        raise _error(
            "unknown_item", "A line names an item outside this RFQ.", 422, items=unknown
        )
    for line in data.lines:
        if line.moq is not None and line.offered_quantity < line.moq:
            raise _error(
                "moq_exceeds_quantity",
                "The offered quantity is below the MOQ.",
                422,
                item=str(line.rfq_item_id),
            )
        item = items[line.rfq_item_id]
        differs = line.offered_quantity != item.quantity or line.unit != item.unit
        if differs and not line.deviates:
            raise _error(
                "deviation_required",
                "Mark the line as a deviation and explain it.",
                422,
                item=str(line.rfq_item_id),
            )
    if data.delivery_method == "ex_works" and any(
        c.kind == "shipping" for c in data.charges
    ):
        raise _error("charge_not_applicable", "No shipping charge on ex works.", 422)
    totals = money.totals(
        [
            money.line_total(line.offered_quantity, line.unit_price)
            for line in data.lines
        ],
        [c.amount for c in data.charges],
        data.vat_treatment,
        data.tax_rate_percent,
    )
    file_ids = [a.file_id for a in data.attachments]
    if file_ids:
        files = {
            f.id: f
            for f in await db.scalars(
                select(Files).where(
                    Files.id.in_(file_ids),
                    Files.organization_id == ctx.org_id,
                    Files.status == "active",
                )
            )
        }
        for file_id in file_ids:
            record = files.get(file_id)
            if record is None:
                raise NotFound("file")
            if record.purpose != "quotation":
                raise _error(
                    "file_purpose", "Upload quotation files for a quotation.", 422
                )
    return items, totals


async def _next_number(db: AsyncSession, quotation_id: uuid.UUID) -> int:
    last = await db.scalar(
        select(func.max(QuotationRevision.revision_no)).where(
            QuotationRevision.quotation_id == quotation_id,
            QuotationRevision.status != "draft",
        )
    )
    return (last or 0) + 1


def _apply(
    revision: QuotationRevision, data: QuotationDraftWrite, totals: money.Totals
) -> None:
    revision.currency = data.currency
    revision.valid_until = data.valid_until
    revision.payment_terms = data.payment_terms
    revision.deposit_percent = data.deposit_percent
    revision.net_days = data.net_days
    revision.payment_note = data.payment_note
    revision.delivery_method = data.delivery_method
    revision.delivery_days = data.delivery_days
    revision.vat_treatment = data.vat_treatment
    revision.tax_rate_percent = data.tax_rate_percent
    revision.commercial_notes = data.commercial_notes
    revision.items_subtotal = totals.items_subtotal
    revision.charges_total = totals.charges_total
    revision.tax_amount = totals.tax_amount
    revision.total = totals.total


async def _write_children(
    db: AsyncSession, revision: QuotationRevision, data: QuotationDraftWrite
) -> None:
    for table in (QuotationItem, QuotationCharge, QuotationAttachment):
        await db.execute(delete(table).where(table.revision_id == revision.id))
    for line in data.lines:
        db.add(
            QuotationItem(
                revision_id=revision.id,
                rfq_item_id=line.rfq_item_id,
                rfq_id=revision.rfq_id,
                offered_quantity=line.offered_quantity,
                unit=line.unit,
                unit_price=line.unit_price,
                line_total=money.line_total(line.offered_quantity, line.unit_price),
                moq=line.moq,
                lead_days=line.lead_days,
                deviates=line.deviates,
                deviation_note=line.deviation_note,
                notes=line.notes,
            )
        )
    for position, charge in enumerate(data.charges, start=1):
        db.add(
            QuotationCharge(
                revision_id=revision.id,
                position=position,
                kind=charge.kind,
                description=charge.description,
                amount=charge.amount,
            )
        )
    for position, attachment in enumerate(data.attachments, start=1):
        db.add(
            QuotationAttachment(
                revision_id=revision.id,
                file_id=attachment.file_id,
                rfq_id=revision.rfq_id,
                factory_org_id=revision.factory_org_id,
                position=position,
            )
        )
    await db.flush()


async def save_draft(
    db: AsyncSession,
    ctx: SideContext,
    invitation_id: uuid.UUID,
    data: QuotationDraftWrite,
) -> Quotation:
    rfq, invitation, quotation, now = await _locked(db, ctx, invitation_id)
    _check_accepted(invitation)
    _check_open(rfq, now)
    await _check_buyer_active(db, rfq)
    if (quotation is None) != (data.version is None) or (
        quotation is not None and data.version != quotation.version
    ):
        raise version_mismatch()
    _, totals = await _validate(db, ctx, rfq, data)
    if quotation is None:
        quotation = Quotation(
            invitation_id=invitation.id,
            rfq_id=rfq.id,
            buyer_org_id=rfq.buyer_org_id,
            factory_org_id=ctx.org_id,
            status="draft",
        )
        db.add(quotation)
        await db.flush()
    else:
        quotation.version += 1
    revision = await _draft_of(db, quotation)
    if revision is None:
        revision = QuotationRevision(
            quotation_id=quotation.id,
            rfq_id=rfq.id,
            factory_org_id=ctx.org_id,
            revision_no=await _next_number(db, quotation.id),
            status="draft",
        )
        _apply(revision, data, totals)
        db.add(revision)
    else:
        _apply(revision, data, totals)
    await db.flush()
    await _write_children(db, revision, data)
    return quotation


# ───────────────────────── revise, discard ─────────────────────────


async def from_current(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, version: int
) -> Quotation:
    """Start a draft from the current submitted revision (a copy)."""
    rfq, invitation, quotation, now = await _locked(db, ctx, invitation_id)
    if quotation is None or quotation.current_revision_id is None:
        raise _error("quotation_not_submitted", "No submitted quotation to revise.")
    if await _draft_of(db, quotation) is not None:
        raise _error("quotation_draft_exists", "A draft revision already exists.")
    _check_accepted(invitation)
    _check_open(rfq, now)
    if version != quotation.version:
        raise version_mismatch()
    current = await db.get(QuotationRevision, quotation.current_revision_id)
    assert current is not None
    copy = QuotationRevision(
        quotation_id=quotation.id,
        rfq_id=rfq.id,
        factory_org_id=ctx.org_id,
        revision_no=await _next_number(db, quotation.id),
        status="draft",
    )
    for column in (
        "currency",
        "valid_until",
        "payment_terms",
        "deposit_percent",
        "net_days",
        "payment_note",
        "delivery_method",
        "delivery_days",
        "vat_treatment",
        "tax_rate_percent",
        "items_subtotal",
        "charges_total",
        "tax_amount",
        "total",
        "commercial_notes",
    ):
        setattr(copy, column, getattr(current, column))
    db.add(copy)
    await db.flush()
    for line in await db.scalars(
        select(QuotationItem).where(QuotationItem.revision_id == current.id)
    ):
        db.add(
            QuotationItem(
                revision_id=copy.id,
                **{
                    c: getattr(line, c)
                    for c in (
                        "rfq_item_id",
                        "rfq_id",
                        "offered_quantity",
                        "unit",
                        "unit_price",
                        "line_total",
                        "moq",
                        "lead_days",
                        "deviates",
                        "deviation_note",
                        "notes",
                    )
                },
            )
        )
    for charge in await db.scalars(
        select(QuotationCharge).where(QuotationCharge.revision_id == current.id)
    ):
        db.add(
            QuotationCharge(
                revision_id=copy.id,
                position=charge.position,
                kind=charge.kind,
                description=charge.description,
                amount=charge.amount,
            )
        )
    for attachment in await db.scalars(
        select(QuotationAttachment).where(QuotationAttachment.revision_id == current.id)
    ):
        db.add(
            QuotationAttachment(
                revision_id=copy.id,
                file_id=attachment.file_id,
                rfq_id=attachment.rfq_id,
                factory_org_id=attachment.factory_org_id,
                position=attachment.position,
            )
        )
    quotation.version += 1
    await db.flush()
    return quotation


async def discard(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, version: int
) -> None:
    """Q3: a private draft; a thread with nothing submitted goes with it."""
    _, _, quotation, _ = await _locked(db, ctx, invitation_id)
    if quotation is None:
        raise quotation_not_found()
    draft = await _draft_of(db, quotation)
    if draft is None:
        raise _error("quotation_no_draft", "There is no draft revision.")
    if version != quotation.version:
        raise version_mismatch()
    if quotation.status == "draft":
        await db.delete(quotation)  # cascades to the draft and its children
    else:
        await db.delete(draft)
        quotation.version += 1
    await db.flush()


# ───────────────────────── Q4: submit ─────────────────────────


async def submit(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, version: int
) -> Quotation:
    rfq, invitation, quotation, now = await _locked(db, ctx, invitation_id)
    if rfq.status != "published":
        raise rfq_service.not_published()
    assert rfq.quote_deadline is not None
    if now >= rfq.quote_deadline:
        raise _error("deadline_passed", "The quotation deadline has passed.")
    _check_accepted(invitation)
    await _check_buyer_active(db, rfq)
    draft = await _draft_of(db, quotation) if quotation is not None else None
    if quotation is None or draft is None:
        raise _error("quotation_no_draft", "There is no draft revision to submit.")
    if version != quotation.version:
        raise version_mismatch()
    lines = list(
        await db.scalars(
            select(QuotationItem).where(QuotationItem.revision_id == draft.id)
        )
    )
    if not lines:
        raise _error("quotation_empty", "Quote at least one item.")
    today = await clock.cairo_date(db, now)
    earliest = await clock.cairo_date(db, rfq.quote_deadline)
    if not earliest <= draft.valid_until <= today + MAX_VALIDITY:
        raise _error(
            "validity_invalid",
            "The validity date is outside the allowed range.",
            earliest=earliest.isoformat(),
            latest=(today + MAX_VALIDITY).isoformat(),
        )
    if scanning.scanner_required():
        unscanned = await db.scalar(
            select(func.count())
            .select_from(QuotationAttachment)
            .join(Files, Files.id == QuotationAttachment.file_id)
            .where(
                QuotationAttachment.revision_id == draft.id, Files.scanned_at.is_(None)
            )
        )
        if unscanned:
            raise rfq_service.file_not_scanned()
    items = {
        i.id: i
        for i in await db.scalars(select(RfqItem).where(RfqItem.rfq_id == rfq.id))
    }
    for line in lines:
        item = items[line.rfq_item_id]
        if (
            line.offered_quantity != item.quantity or line.unit != item.unit
        ) and not line.deviates:
            raise _error(
                "deviation_required",
                "Mark the line as a deviation and explain it.",
                422,
                item=str(line.rfq_item_id),
            )

    if quotation.current_revision_id is not None:
        previous = await db.get(QuotationRevision, quotation.current_revision_id)
        if previous is not None and previous.status == "submitted":
            previous.status = "superseded"
            previous.superseded_at = now
            await db.flush()  # one submitted revision at a time (INV-07)
    rfq_id = rfq.id  # a failed flush expires every loaded instance
    draft.status = "submitted"
    draft.submitted_by = ctx.user_id
    try:
        await db.flush()  # the trigger sets submitted_at from the database clock
    except IntegrityError as exc:
        # The deadline passed after the check above (the router rolls back).
        if _is_submit_window_refusal(exc, rfq_id):
            raise _error(
                "deadline_passed", "The quotation deadline has passed."
            ) from exc
        raise
    quotation.status = "submitted"
    quotation.current_revision_id = draft.id
    quotation.withdrawn_at = None
    quotation.withdrawn_by = None
    quotation.withdraw_reason = None
    quotation.withdraw_note = None
    quotation.version += 1
    await db.flush()
    _audit(
        db, "quotation.submitted", quotation, ctx, revision_no=str(draft.revision_no)
    )
    kind = (
        "rfq.quotation_submitted" if draft.revision_no == 1 else "rfq.quotation_revised"
    )
    await notices.quotation_event(db, kind, rfq, quotation)
    return quotation


# ───────────────────────── Q5: withdraw ─────────────────────────


async def withdraw(
    db: AsyncSession,
    ctx: SideContext,
    invitation_id: uuid.UUID,
    version: int,
    reason: str,
    note: str | None,
) -> Quotation:
    if reason == "other" and not note:
        raise rfq_service.reason_required()
    rfq, _, quotation, now = await _locked(db, ctx, invitation_id)
    if quotation is None or quotation.status != "submitted":
        raise _error("quotation_not_submitted", "There is no submitted quotation.")
    if rfq.status != "published":
        raise rfq_service.not_published()
    assert rfq.quote_deadline is not None
    if now >= rfq.quote_deadline:
        raise _error("deadline_passed", "The quotation deadline has passed.")
    if version != quotation.version:
        raise version_mismatch()
    quotation.status = "withdrawn"
    quotation.withdrawn_at = now
    quotation.withdrawn_by = ctx.user_id
    quotation.withdraw_reason = reason
    quotation.withdraw_note = note or None
    quotation.version += 1
    await db.flush()
    _audit(db, "quotation.withdrawn", quotation, ctx, reason=reason)
    await notices.quotation_event(db, "rfq.quotation_withdrawn", rfq, quotation)
    return quotation


# ───────────────────────── reads ─────────────────────────


def offer_state(revision: QuotationRevision, quotation: Quotation) -> str:
    if revision.status == "draft":
        return "draft"
    if quotation.status == "withdrawn":
        return "withdrawn"
    return "current" if revision.status == "submitted" else "superseded"


async def revision_read(
    db: AsyncSession,
    revision: QuotationRevision,
    quotation: Quotation,
    today: date,
) -> RevisionRead:
    rows = (
        await db.execute(
            select(QuotationItem, RfqItem)
            .join(RfqItem, RfqItem.id == QuotationItem.rfq_item_id)
            .where(QuotationItem.revision_id == revision.id)
            .order_by(RfqItem.position)
        )
    ).all()
    quoted = {line.rfq_item_id for line, _ in rows}
    all_items = list(
        await db.scalars(
            select(RfqItem)
            .where(RfqItem.rfq_id == revision.rfq_id)
            .order_by(RfqItem.position)
        )
    )
    charges = list(
        await db.scalars(
            select(QuotationCharge)
            .where(QuotationCharge.revision_id == revision.id)
            .order_by(QuotationCharge.position)
        )
    )
    files = (
        await db.execute(
            select(QuotationAttachment, Files)
            .join(Files, Files.id == QuotationAttachment.file_id)
            .where(QuotationAttachment.revision_id == revision.id)
            .order_by(QuotationAttachment.position)
        )
    ).all()
    return RevisionRead(
        id=revision.id,
        revision_no=revision.revision_no,
        status=revision.status,  # type: ignore[arg-type]
        is_current=quotation.status == "submitted"
        and quotation.current_revision_id == revision.id,
        offer_state=offer_state(revision, quotation),  # type: ignore[arg-type]
        submitted_at=revision.submitted_at,
        superseded_at=revision.superseded_at,
        valid_until=revision.valid_until,
        expired=revision.valid_until < today,
        currency=revision.currency,
        payment_terms=revision.payment_terms,  # type: ignore[arg-type]
        deposit_percent=revision.deposit_percent,
        net_days=revision.net_days,
        payment_note=revision.payment_note,
        delivery_method=revision.delivery_method,  # type: ignore[arg-type]
        delivery_days=revision.delivery_days,
        commercial_notes=revision.commercial_notes,
        lines=[
            LineRead(
                rfq_item_id=line.rfq_item_id,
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
                quantity_differs=line.offered_quantity != item.quantity,
                unit_differs=line.unit != item.unit,
            )
            for line, item in rows
        ],
        not_quoted=[i.id for i in all_items if i.id not in quoted],
        charges=[
            ChargeRead(
                position=c.position,
                kind=c.kind,
                description=c.description,
                amount=c.amount,  # type: ignore[arg-type]
            )
            for c in charges
        ],
        items_subtotal=revision.items_subtotal,
        charges_total=revision.charges_total,
        total_excluding_vat=revision.items_subtotal + revision.charges_total,
        vat_treatment=revision.vat_treatment,  # type: ignore[arg-type]
        tax_rate_percent=revision.tax_rate_percent,
        tax_amount=revision.tax_amount,
        total=revision.total,
        attachments=[
            QuotationFileRead(
                file_id=f.id,
                filename=f.filename,
                content_type=f.content_type,
                size_bytes=f.size_bytes,
                position=a.position,
            )
            for a, f in files
        ],
    )


async def _own_quotation(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID
) -> tuple[RfqInvitation, Quotation]:
    row = (
        await db.execute(
            select(RfqInvitation, Quotation)
            .join(Quotation, Quotation.invitation_id == RfqInvitation.id)
            .where(
                RfqInvitation.id == invitation_id,
                RfqInvitation.factory_org_id == ctx.org_id,
                RfqInvitation.status != "revoked",
            )
        )
    ).one_or_none()
    if row is None:
        raise quotation_not_found()
    return row[0], row[1]


async def factory_read(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID
) -> FactoryQuotationRead:
    invitation, quotation = await _own_quotation(db, ctx, invitation_id)
    await db.refresh(quotation)
    now = await clock.db_clock(db)
    today = await clock.cairo_date(db, now)
    revisions = list(
        await db.scalars(
            select(QuotationRevision)
            .where(QuotationRevision.quotation_id == quotation.id)
            .order_by(QuotationRevision.revision_no.desc())
        )
    )
    current = draft = None
    history = []
    for revision in revisions:
        read = await revision_read(db, revision, quotation, today)
        if revision.status == "draft":
            draft = read
        elif revision.id == quotation.current_revision_id:
            current = read
        else:
            history.append(read)
    rfq = await db.get(Rfq, invitation.rfq_id)
    assert rfq is not None and rfq.quote_deadline is not None
    before = False
    if current is not None:
        before = current.valid_until < await clock.cairo_date(db, rfq.quote_deadline)
    return FactoryQuotationRead(
        id=quotation.id,
        status=quotation.status,  # type: ignore[arg-type]
        version=quotation.version,
        withdraw_reason=quotation.withdraw_reason,  # type: ignore[arg-type]
        withdraw_note=quotation.withdraw_note,
        current_revision=current,
        draft=draft,
        history=history,
        validity_before_deadline=before,
        server_time=now,
    )


async def factory_revision(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, revision_id: uuid.UUID
) -> RevisionRead:
    _, quotation = await _own_quotation(db, ctx, invitation_id)
    revision = await db.scalar(
        select(QuotationRevision).where(
            QuotationRevision.id == revision_id,
            QuotationRevision.quotation_id == quotation.id,
        )
    )
    if revision is None:
        raise NotFound("revision")
    return await revision_read(db, revision, quotation, await clock.cairo_today(db))


async def refuse_attached_file_delete(db: AsyncSession, file_id: uuid.UUID) -> None:
    """INV-18: a file attached to a quotation cannot be deleted."""
    attached = await db.scalar(
        select(QuotationAttachment.file_id)
        .where(QuotationAttachment.file_id == file_id)
        .limit(1)
    )
    if attached is not None:
        raise AppError("file_in_use", "This file is attached to a quotation.", 409)
