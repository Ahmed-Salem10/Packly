"""``/v1/staff/sourcing``: audited, read-only staff support (Phase 5, Step 5.5;
PD5-14, PD5-56; API contracts 3.5, E44–E48).

Every staff role (owner, member, viewer) may read; non-staff get 403. No
write route exists here: any other method on these paths is 405. Every
request names its purpose in ``X-Support-Reason`` (``customer_request``,
``incident``, ``abuse_review``, ``other``; otherwise 422
``support_reason_required``).

Each read is audited (``staff.sourcing_viewed`` with ``view`` and
``reason``, or ``staff.sourcing_file_downloaded`` with ``reason``): the
response is built first, then the audit event is written and committed,
and only then is anything returned. If the audit write fails the request
fails and returns no data (fails closed). Audit metadata holds identifiers
and enums only: never the searched number, amounts, names or notes.
Customers are not notified of individual reads.

Drafts are never shown: a draft RFQ and a never-submitted quotation are
404, exactly as for the buyer.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit, user_limits
from packly.core.db import get_db
from packly.core.errors import AppError, NotFound
from packly.core.protection import require_quota
from packly.core.ratelimit import admin_flood_limit
from packly.modules.catalog.deps import StaffReader
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.files.models import Files
from packly.modules.identity.deps import StaffContext
from packly.modules.identity.models import MembershipType, Organizations
from packly.modules.orders import service as orders
from packly.modules.orders.models import Order, OrderDocument
from packly.modules.orders.schemas import OrderStatus, StaffOrderRead
from packly.modules.sourcing import award_service, invitation_service, rfq_service
from packly.modules.sourcing.models import (
    Quotation,
    QuotationAttachment,
    QuotationRevision,
    Rfq,
    RfqAttachment,
)
from packly.modules.sourcing.schemas import (
    BuyerInvitationRead,
    BuyerQuotationRead,
    RfqRead,
)

router = APIRouter(
    prefix="/v1/staff/sourcing",
    tags=["Staff - Sourcing support"],
    dependencies=[Depends(admin_flood_limit)],
)
Db = Annotated[AsyncSession, Depends(get_db)]

# Architecture section 9 (starting value, not measured).
STAFF_SUPPORT_READ = (user_limits.Window("hour", 300, 3600),)

SupportReasonCode = Literal["customer_request", "incident", "abuse_review", "other"]
SUPPORT_REASONS: tuple[str, ...] = (
    "customer_request",
    "incident",
    "abuse_review",
    "other",
)

Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden (not staff)"},
    404: {"description": "not_found"},
    422: {"description": "support_reason_required or validation_error"},
    429: {"description": "quota_exceeded"},
}


def support_reason_required() -> AppError:
    return AppError(
        "support_reason_required",
        "X-Support-Reason is required: customer_request, incident, "
        "abuse_review or other",
        422,
    )


@dataclass(frozen=True)
class Support:
    staff: StaffContext
    reason: str


async def support(
    staff: StaffReader,
    x_support_reason: Annotated[
        str | None,
        Header(
            description="Why this read is needed: customer_request, incident, "
            "abuse_review or other (PD5-56)."
        ),
    ] = None,
) -> Support:
    """Staff first (non-staff: 403 whatever the header), then the reason,
    then the per-user quota."""
    if x_support_reason not in SUPPORT_REASONS:
        raise support_reason_required()
    await require_quota("staff_support_read", staff.user_id, STAFF_SUPPORT_READ)
    return Support(staff=staff, reason=x_support_reason)


SupportCtx = Annotated[Support, Depends(support)]


async def _audited(
    db: AsyncSession,
    ctx: Support,
    *,
    target_type: str,
    target_id: uuid.UUID,
    organization_id: uuid.UUID | None,
    view: str | None,
) -> None:
    """Write and commit the audit event before any data leaves (fails
    closed: an exception here means the caller returns nothing)."""
    try:
        if view is None:
            audit.record(
                db,
                action="staff.sourcing_file_downloaded",
                target_type=target_type,
                target_id=target_id,
                actor_user_id=ctx.staff.user_id,
                organization_id=organization_id,
                metadata={"reason": ctx.reason},
            )
        else:
            audit.record(
                db,
                action="staff.sourcing_viewed",
                target_type=target_type,
                target_id=target_id,
                actor_user_id=ctx.staff.user_id,
                organization_id=organization_id,
                metadata={"view": view, "reason": ctx.reason},
            )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


# ───────────────────────── read models ─────────────────────────


class StaffSearchResult(BaseModel):
    """E44: the match for an exact number, or nulls (drafts never match)."""

    rfq_id: uuid.UUID | None
    order_id: uuid.UUID | None


class StaffOrgRef(BaseModel):
    organization_id: uuid.UUID
    name: str


class StaffOrderRef(BaseModel):
    id: uuid.UUID
    number: int
    status: OrderStatus


class StaffRfqRead(RfqRead):
    """E45: the RFQ as its buyer sees it, the buyer, every invitation with
    its quotation status (never a draft), and the orders it led to."""

    buyer: StaffOrgRef
    invitations: list[BuyerInvitationRead]
    orders: list[StaffOrderRef]


class StaffQuotationRead(BuyerQuotationRead):
    """E46: the quotation as the buyer sees it: every submitted, superseded
    and withdrawn revision with its contents; never a draft."""

    rfq_id: uuid.UUID


# ───────────────────────── helpers ─────────────────────────


async def _visible_rfq(db: AsyncSession, rfq_id: uuid.UUID) -> Rfq:
    rfq = await db.scalar(select(Rfq).where(Rfq.id == rfq_id, Rfq.status != "draft"))
    if rfq is None:
        raise rfq_service.rfq_not_found()
    return rfq


# ───────────────────────── E44–E48 ─────────────────────────


@router.get("/search", response_model=StaffSearchResult, responses=_COMMON)
async def search(
    ctx: SupportCtx,
    db: Db,
    response: Response,
    rfq_number: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    order_number: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> StaffSearchResult:
    """E44: exact RFQ or order number (one of the two). One audit event;
    its target is the match, or the searching staff user when nothing
    matches. The number itself is never audited."""
    if (rfq_number is None) == (order_number is None):
        raise AppError(
            "validation_error", "Give exactly one of rfq_number or order_number", 422
        )
    _no_store(response)
    result = StaffSearchResult(rfq_id=None, order_id=None)
    organization_id: uuid.UUID | None = None
    if rfq_number is not None:
        rfq = await db.scalar(
            select(Rfq).where(Rfq.number == rfq_number, Rfq.status != "draft")
        )
        if rfq is not None:
            result.rfq_id = rfq.id
            organization_id = rfq.buyer_org_id
    else:
        order = await db.scalar(select(Order).where(Order.number == order_number))
        if order is not None:
            result.order_id = order.id
            organization_id = order.buyer_org_id
    if result.rfq_id is not None:
        target_type, target_id = "rfq", result.rfq_id
    elif result.order_id is not None:
        target_type, target_id = "order", result.order_id
    else:
        target_type, target_id = "user", ctx.staff.user_id
    await _audited(
        db,
        ctx,
        target_type=target_type,
        target_id=target_id,
        organization_id=organization_id,
        view="search",
    )
    return result


@router.get("/rfqs/{rfq_id}", response_model=StaffRfqRead, responses=_COMMON)
async def get_rfq(
    rfq_id: uuid.UUID, ctx: SupportCtx, db: Db, response: Response
) -> StaffRfqRead:
    """E45: a published, closed or cancelled RFQ (drafts: 404)."""
    _no_store(response)
    rfq = await _visible_rfq(db, rfq_id)
    base = await rfq_service.read(db, rfq)
    buyer = await db.get(Organizations, rfq.buyer_org_id)
    assert buyer is not None
    rows = await db.scalars(
        select(Order).where(Order.rfq_id == rfq.id).order_by(Order.created_at)
    )
    read = StaffRfqRead(
        **base.model_dump(),
        buyer=StaffOrgRef(organization_id=buyer.id, name=buyer.name),
        invitations=await invitation_service.of_rfq(db, rfq),
        orders=[
            StaffOrderRef(id=o.id, number=o.number, status=o.status)  # type: ignore[arg-type]
            for o in rows
        ],
    )
    await _audited(
        db,
        ctx,
        target_type="rfq",
        target_id=rfq.id,
        organization_id=rfq.buyer_org_id,
        view="rfq",
    )
    return read


@router.get(
    "/rfqs/{rfq_id}/quotations/{quotation_id}",
    response_model=StaffQuotationRead,
    responses=_COMMON,
)
async def get_quotation(
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    ctx: SupportCtx,
    db: Db,
    response: Response,
) -> StaffQuotationRead:
    """E46: a submitted or withdrawn quotation with all its non-draft
    revisions (a never-submitted quotation: 404)."""
    _no_store(response)
    rfq = await _visible_rfq(db, rfq_id)
    view = await award_service.quotation_view(
        db, rfq.buyer_org_id, rfq.id, quotation_id
    )
    read = StaffQuotationRead(**view.model_dump(), rfq_id=rfq.id)
    await _audited(
        db,
        ctx,
        target_type="quotation",
        target_id=view.id,
        organization_id=view.factory.organization_id,
        view="quotation",
    )
    return read


# Fields of the party's own order view that staff support does not get.
_PARTY_ONLY = {
    "role",
    "actions",
    "factory_org_id",
    "factory_logo_file_id",
    "buyer_contact",
}


@router.get("/orders/{order_id}", response_model=StaffOrderRead, responses=_COMMON)
async def get_order(
    order_id: uuid.UUID, ctx: SupportCtx, db: Db, response: Response
) -> StaffOrderRead:
    """E47: the order with its events and snapshot; no side, no actions."""
    _no_store(response)
    order = await db.get(Order, order_id)
    if order is None:
        raise orders.order_not_found()
    # The buyer's view carries rfq_id; what only a party uses is dropped.
    full = await orders.read(db, order, order.buyer_org_id, MembershipType.viewer)
    read = StaffOrderRead(**full.model_dump(exclude=_PARTY_ONLY))
    await _audited(
        db,
        ctx,
        target_type="order",
        target_id=order.id,
        organization_id=order.buyer_org_id,
        view="order",
    )
    return read


async def _rfq_file(db: AsyncSession, rfq: Rfq, file_id: uuid.UUID) -> Files | None:
    """A file of the RFQ, of a non-draft revision of its quotations, or of
    the orders it led to (each in its owner organization; active only)."""
    candidates = (
        select(Files)
        .join(
            RfqAttachment,
            and_(
                RfqAttachment.file_id == Files.id,
                RfqAttachment.buyer_org_id == Files.organization_id,
            ),
        )
        .where(RfqAttachment.rfq_id == rfq.id),
        select(Files)
        .join(
            QuotationAttachment,
            and_(
                QuotationAttachment.file_id == Files.id,
                QuotationAttachment.factory_org_id == Files.organization_id,
            ),
        )
        .join(
            QuotationRevision, QuotationRevision.id == QuotationAttachment.revision_id
        )
        .join(Quotation, Quotation.id == QuotationRevision.quotation_id)
        .where(
            QuotationAttachment.rfq_id == rfq.id,
            QuotationRevision.status != "draft",
            Quotation.status != "draft",
        ),
        select(Files)
        .join(
            OrderDocument,
            and_(
                OrderDocument.file_id == Files.id,
                OrderDocument.owner_org_id == Files.organization_id,
            ),
        )
        .join(Order, Order.id == OrderDocument.order_id)
        .where(Order.rfq_id == rfq.id),
    )
    for query in candidates:
        record = await db.scalar(
            query.where(Files.id == file_id, Files.status == "active").limit(1)
        )
        if record is not None:
            return record
    return None


@router.get(
    "/rfqs/{rfq_id}/files/{file_id}/content",
    responses={
        **_COMMON,
        409: {"description": "file_not_scanned"},
        200: {
            "description": "The file, as an attachment.",
            "content": {t: {} for t in validation.TYPES},
        },
    },
    response_class=Response,
)
async def download_file(
    rfq_id: uuid.UUID, file_id: uuid.UUID, ctx: SupportCtx, db: Db
) -> StreamingResponse:
    """E48: audited (``staff.sourcing_file_downloaded``) before the bytes
    are sent."""
    rfq = await _visible_rfq(db, rfq_id)
    record = await _rfq_file(db, rfq, file_id)
    if record is None:
        raise NotFound("file")
    await files_router.ensure_downloadable(record)
    await _audited(
        db,
        ctx,
        target_type="rfq",
        target_id=rfq.id,
        organization_id=record.organization_id,
        view=None,
    )
    return files_router.attachment_response(record)
