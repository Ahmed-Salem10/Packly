"""``/v1/organizations/{org_id}/orders/{order_id}/messages``: the
conversation of one order, for its two parties (``orders.messages``).

Access is the order's own (``party_access``): anyone else gets 404. The
Packly owner's audited read is in ``sourcing.staff_router``.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from packly.core import user_limits
from packly.core.protection import require_quota
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.identity.models import MembershipType
from packly.modules.orders import messages, service
from packly.modules.orders.router import (
    _COMMON,
    CROSS_ORG_DOWNLOAD,
    Db,
    Party,
    Responses,
)
from packly.modules.orders.schemas import (
    OrderMessageCreate,
    OrderMessagePage,
    OrderMessagesSeen,
    OrderUnreadRead,
)

router = APIRouter(prefix="/v1/organizations/{org_id}", tags=["Orders"])

ORDER_MESSAGE = (user_limits.Window("hour", 200, 3600),)
_SEND: Responses = {
    **_COMMON,
    409: {"description": "order_state"},
    422: {"description": "validation_error"},
}


@router.get("/order-messages/unread", response_model=OrderUnreadRead, responses=_COMMON)
async def unread_messages(ctx: Party, db: Db) -> OrderUnreadRead:
    """The caller's unread messages, for the menu and the order list."""
    return await messages.unread(db, user_id=ctx.user_id, org_id=ctx.org_id)


@router.get(
    "/orders/{order_id}/messages", response_model=OrderMessagePage, responses=_COMMON
)
async def list_messages(
    order_id: uuid.UUID,
    ctx: Party,
    db: Db,
    before: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> OrderMessagePage:
    order = await service.get_for_party(db, ctx.org_id, order_id)
    return await messages.page(
        db,
        order,
        before=before,
        viewer_org_id=ctx.org_id,
        can_write=ctx.role != MembershipType.viewer,
    )


@router.post(
    "/orders/{order_id}/messages",
    response_model=OrderMessagePage,
    status_code=status.HTTP_201_CREATED,
    responses=_SEND,
)
async def send_message(
    order_id: uuid.UUID, body: OrderMessageCreate, ctx: Party, db: Db
) -> OrderMessagePage:
    """Answers with the newest messages, the new one included."""
    await require_quota("order_message", ctx.user_id, ORDER_MESSAGE)
    try:
        order = await messages.send(
            db,
            order_id,
            user_id=ctx.user_id,
            org_id=ctx.org_id,
            role=ctx.role,
            data=body,
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    await db.refresh(order)
    return await messages.page(db, order, viewer_org_id=ctx.org_id, can_write=True)


@router.post(
    "/orders/{order_id}/messages/seen",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_COMMON,
)
async def mark_messages_seen(
    order_id: uuid.UUID, body: OrderMessagesSeen, ctx: Party, db: Db
) -> None:
    """The caller has the conversation open and has read up to ``seq``."""
    try:
        order = await service.get_for_party(db, ctx.org_id, order_id)
        await messages.mark_read(
            db, order, user_id=ctx.user_id, org_id=ctx.org_id, seq=body.seq
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise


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
async def download_message_file(
    order_id: uuid.UUID, file_id: uuid.UUID, ctx: Party, db: Db
) -> StreamingResponse:
    """Audited (``order.document_viewed``) before the bytes are sent."""
    await require_quota("cross_org_download", ctx.user_id, CROSS_ORG_DOWNLOAD)
    try:
        order = await service.get_for_party(db, ctx.org_id, order_id)
        record = await messages.file_of(db, order.id, file_id)
        await files_router.ensure_downloadable(record)
        service.record_document_view(db, order, ctx.user_id, ctx.org_id)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return files_router.attachment_response(record)


if messages.refuse_sent_file_delete not in files_router.DELETE_HOOKS:
    files_router.DELETE_HOOKS.append(messages.refuse_sent_file_delete)
