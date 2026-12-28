"""``/v1/admin/activity``: the Packly owner follows the work on the platform.

Staff owners only (other staff roles and everyone else: 403), read-only.
Every read is audited before anything is returned (``staff.sourcing_viewed``
with reason ``oversight``; ``staff.sourcing_file_downloaded`` for a file),
as in ``staff_router``: the parties of an order are told in the conversation
and in the privacy policy that Packly's management can review it.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.protection import require_quota
from packly.core.ratelimit import admin_flood_limit
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.identity.deps import StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType
from packly.modules.orders import messages
from packly.modules.orders import service as orders
from packly.modules.orders.models import Order
from packly.modules.orders.schemas import (
    OrderMessagePage,
    OrderStatus,
    StaffOrderRead,
)
from packly.modules.sourcing import owner_service
from packly.modules.sourcing.owner_schemas import (
    OwnerActivity,
    OwnerOrderPage,
    OwnerOrderRead,
    OwnerOverview,
    OwnerPeriod,
)
from packly.modules.sourcing.staff_router import (
    _PARTY_ONLY,
    STAFF_SUPPORT_READ,
    Responses,
    Support,
    _audited,
)

Db = Annotated[AsyncSession, Depends(get_db)]

_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden (not a staff owner)"},
    404: {"description": "not_found"},
    429: {"description": "quota_exceeded"},
}


async def oversight(
    staff: Annotated[StaffContext, Depends(StaffAccess(MembershipType.owner))],
    response: Response,
) -> Support:
    await require_quota("staff_support_read", staff.user_id, STAFF_SUPPORT_READ)
    response.headers["Cache-Control"] = "no-store"
    return Support(staff=staff, reason="oversight")


Owner = Annotated[Support, Depends(oversight)]

router = APIRouter(
    prefix="/v1/admin/activity",
    tags=["Admin - Activity"],
    dependencies=[Depends(admin_flood_limit)],
)


async def _order(db: AsyncSession, order_id: uuid.UUID) -> Order:
    order = await db.get(Order, order_id)
    if order is None:
        raise orders.order_not_found()
    return order


async def _audit_order(db: AsyncSession, ctx: Support, order: Order, view: str) -> None:
    await _audited(
        db,
        ctx,
        target_type="order",
        target_id=order.id,
        organization_id=order.buyer_org_id,
        view=view,
    )


@router.get("", response_model=OwnerOverview, responses=_COMMON)
async def get_overview(
    ctx: Owner, db: Db, period: OwnerPeriod = "month"
) -> OwnerOverview:
    read = await owner_service.overview(db, period)
    await _audited(
        db,
        ctx,
        target_type="user",
        target_id=ctx.staff.user_id,
        organization_id=None,
        view="overview",
    )
    return read


@router.get("/orders", response_model=OwnerOrderPage, responses=_COMMON)
async def list_all_orders(
    ctx: Owner,
    db: Db,
    period: OwnerPeriod = "all",
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OwnerOrderPage:
    """Every order on the platform, newest first."""
    page = await owner_service.order_page(
        db, period=period, status=status_filter, after=after, limit=limit
    )
    await _audited(
        db,
        ctx,
        target_type="user",
        target_id=ctx.staff.user_id,
        organization_id=None,
        view="orders",
    )
    return page


@router.get("/orders/{order_id}", response_model=OwnerOrderRead, responses=_COMMON)
async def get_order_path(order_id: uuid.UUID, ctx: Owner, db: Db) -> OwnerOrderRead:
    """One order and the steps that led to it."""
    order = await _order(db, order_id)
    full = await orders.read(db, order, order.buyer_org_id, MembershipType.viewer)
    read = OwnerOrderRead(
        order=StaffOrderRead(**full.model_dump(exclude=_PARTY_ONLY)),
        buyer_org_id=order.buyer_org_id,
        factory_org_id=order.factory_org_id,
        path=await owner_service.order_path(db, order),
    )
    await _audit_order(db, ctx, order, "order")
    return read


@router.get(
    "/orders/{order_id}/messages", response_model=OrderMessagePage, responses=_COMMON
)
async def read_order_messages(
    order_id: uuid.UUID,
    ctx: Owner,
    db: Db,
    before: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> OrderMessagePage:
    """The conversation, to look into a problem. Nothing is marked as read."""
    order = await _order(db, order_id)
    page = await messages.page(db, order, before=before)
    await _audit_order(db, ctx, order, "messages")
    return page


@router.get(
    "/orders/{order_id}/messages/files/{file_id}/content",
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
async def download_order_message_file(
    order_id: uuid.UUID, file_id: uuid.UUID, ctx: Owner, db: Db
) -> StreamingResponse:
    order = await _order(db, order_id)
    record = await messages.file_of(db, order.id, file_id)
    await files_router.ensure_downloadable(record)
    await _audited(
        db,
        ctx,
        target_type="order",
        target_id=order.id,
        organization_id=record.organization_id,
        view=None,
    )
    return files_router.attachment_response(record)


@router.get("/organizations/{org_id}", response_model=OwnerActivity, responses=_COMMON)
async def get_organization_activity(
    org_id: uuid.UUID, ctx: Owner, db: Db
) -> OwnerActivity:
    """Everything one organization did: requests (drafts by title only),
    quotations, orders, designs and files."""
    read = await owner_service.activity(db, org_id)
    await _audited(
        db,
        ctx,
        target_type="organization",
        target_id=org_id,
        organization_id=org_id,
        view="activity",
    )
    return read
