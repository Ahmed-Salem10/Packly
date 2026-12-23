"""``/v1/organizations/{org_id}/orders``: orders for both parties (Phase 5,
Step 5.3; API contracts 3.3, E34, E35, E41).

Access: a member (any role) of a buyer or factory organization; the order
must name the path organization as its buyer or factory, otherwise 404 (the
same answer as for a missing order). Staff and other organizations get 404.
Step 5.4 adds the transitions (E36–E40, E43; quota ``order_write``) and
``actions`` on E34 and E35.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db import get_db
from packly.core.errors import NotFound
from packly.core.protection import require_quota
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.identity.deps import CurrentPrincipal, require_active
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.orders import service, transitions
from packly.modules.orders.schemas import (
    OrderAction,
    OrderPage,
    OrderRead,
    OrderStatus,
    OrderTransition,
)

Db = Annotated[AsyncSession, Depends(get_db)]

router = APIRouter(prefix="/v1/organizations/{org_id}/orders", tags=["Orders"])

# Architecture section 9 (starting values, not measured).
CROSS_ORG_DOWNLOAD = (user_limits.Window("hour", 200, 3600),)

Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden"},
    404: {"description": "not_found"},
    429: {"description": "quota_exceeded"},
}


@dataclass(frozen=True)
class PartyContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: MembershipType


async def party_access(
    org_id: uuid.UUID, principal: CurrentPrincipal, db: Db
) -> PartyContext:
    """A member of the path organization, which must be a buyer or factory
    (staff and non-members: 404). The order itself is checked per route."""
    row = (
        await db.execute(
            select(
                Memberships.role,
                Organizations.type,
                Organizations.suspended_at,
                Organizations.suspension_reason,
            )
            .join(Organizations, Organizations.id == Memberships.organization_id)
            .where(
                Memberships.user_id == principal.user_id,
                Memberships.organization_id == org_id,
            )
        )
    ).one_or_none()
    if row is None or OrgType(row.type) not in (OrgType.buyer, OrgType.factory):
        raise NotFound("organization")
    require_active(row.suspended_at, row.suspension_reason)
    return PartyContext(principal.user_id, org_id, MembershipType(row.role))


Party = Annotated[PartyContext, Depends(party_access)]


@router.get("", response_model=OrderPage, responses=_COMMON)
async def list_orders(
    ctx: Party,
    db: Db,
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OrderPage:
    """E34: the organization's orders as buyer or factory, newest first."""
    items, cursor = await service.list_page(
        db,
        ctx.org_id,
        status=status_filter,
        after=after,
        limit=limit,
        member_role=ctx.role,
    )
    return OrderPage(items=items, next_cursor=cursor)


@router.get("/{order_id}", response_model=OrderRead, responses=_COMMON)
async def get_order(order_id: uuid.UUID, ctx: Party, db: Db) -> OrderRead:
    """E35: the order and its snapshot; both parties read the same values."""
    order = await service.get_for_party(db, ctx.org_id, order_id)
    return await service.read(db, order, ctx.org_id, ctx.role)


@router.get(
    "/{order_id}/documents/{file_id}/content",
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
async def download_document(
    order_id: uuid.UUID, file_id: uuid.UUID, ctx: Party, db: Db
) -> StreamingResponse:
    """E41: audited (``order.document_viewed``) before the bytes are sent."""
    await require_quota("cross_org_download", ctx.user_id, CROSS_ORG_DOWNLOAD)
    try:
        order, record = await service.document_file(db, ctx.org_id, order_id, file_id)
        await files_router.ensure_downloadable(record)
        service.record_document_view(db, order, ctx.user_id, ctx.org_id)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return files_router.attachment_response(record)


# ───────────────────────── transitions (Step 5.4) ─────────────────────────

ORDER_WRITE = (user_limits.Window("hour", 30, 3600),)
_WRITE: Responses = {
    **_COMMON,
    409: {
        "description": "order_state / version_mismatch / completion_already_requested"
    },
    422: {"description": "validation_error / reason_required"},
}


def SideParty(org_type: OrgType):
    """The path organization must be of the side that has the action; the
    other side gets 404, as from a typed access dependency (workflows
    section 7: "—")."""

    async def check(ctx: Party, db: Db) -> PartyContext:
        found = await db.scalar(
            select(Organizations.type).where(Organizations.id == ctx.org_id)
        )
        if found is None or OrgType(found) != org_type:
            raise NotFound("organization")
        return ctx

    return check


FactoryParty = Annotated[PartyContext, Depends(SideParty(OrgType.factory))]
BuyerParty = Annotated[PartyContext, Depends(SideParty(OrgType.buyer))]


async def _transition(
    ctx: PartyContext,
    db: AsyncSession,
    order_id: uuid.UUID,
    action: OrderAction,
    body: OrderTransition,
) -> OrderRead:
    await require_quota("order_write", ctx.user_id, ORDER_WRITE)
    try:
        actor = transitions.Actor(ctx.user_id, ctx.org_id, ctx.role)
        order = await transitions.transition(db, actor, order_id, action, body)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return await service.read(db, order, ctx.org_id, ctx.role)


@router.post("/{order_id}/confirm", response_model=OrderRead, responses=_WRITE)
async def confirm_order(
    order_id: uuid.UUID, body: OrderTransition, ctx: FactoryParty, db: Db
) -> OrderRead:
    """E36 (O2, factory owner): confirm; the other factories with a submitted
    quotation are told they were not selected, once (PD5-52)."""
    return await _transition(ctx, db, order_id, "confirm", body)


@router.post("/{order_id}/decline", response_model=OrderRead, responses=_WRITE)
async def decline_order(
    order_id: uuid.UUID, body: OrderTransition, ctx: FactoryParty, db: Db
) -> OrderRead:
    """E37 (O3, factory owner): decline with a reason (a note for other);
    the award ends and the RFQ returns to closed (R10)."""
    return await _transition(ctx, db, order_id, "decline", body)


@router.post("/{order_id}/start", response_model=OrderRead, responses=_WRITE)
async def start_order(
    order_id: uuid.UUID, body: OrderTransition, ctx: FactoryParty, db: Db
) -> OrderRead:
    """E38 (O5, factory member or owner): confirmed → in progress."""
    return await _transition(ctx, db, order_id, "start", body)


@router.post("/{order_id}/complete", response_model=OrderRead, responses=_WRITE)
async def complete_order(
    order_id: uuid.UUID, body: OrderTransition, ctx: BuyerParty, db: Db
) -> OrderRead:
    """E39 (O6, buyer owner): from confirmed or in progress."""
    return await _transition(ctx, db, order_id, "complete", body)


@router.post("/{order_id}/cancel", response_model=OrderRead, responses=_WRITE)
async def cancel_order(
    order_id: uuid.UUID, body: OrderTransition, ctx: Party, db: Db
) -> OrderRead:
    """E40 (O4 buyer owner before confirmation; O7, O8 either owner after):
    a reason, and a note after confirmation or for other; the award ends and
    the RFQ returns to closed (R10)."""
    return await _transition(ctx, db, order_id, "cancel", body)


@router.post(
    "/{order_id}/request-completion", response_model=OrderRead, responses=_WRITE
)
async def request_completion(
    order_id: uuid.UUID, body: OrderTransition, ctx: FactoryParty, db: Db
) -> OrderRead:
    """E43 (O10, factory member or owner): once, while confirmed or in
    progress; the status does not change and nothing completes on its own."""
    return await _transition(ctx, db, order_id, "request_completion", body)


if service.refuse_attached_file_delete not in files_router.DELETE_HOOKS:
    files_router.DELETE_HOOKS.append(service.refuse_attached_file_delete)
