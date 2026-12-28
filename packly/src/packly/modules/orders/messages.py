"""Messages between the buyer and the factory of one order.

Open from the factory's confirmation until the order completes or ends; what
was said stays readable to both after that. Members and owners write, viewers
read. A send locks the order, so a message's ``seq`` follows the order of
commits (a reader never skips one) and no message lands on an ended order.

Notifications are kept few: one per person for each stretch they have not
read, none while they have the conversation open, and at most one email an
hour for an order.
"""

import uuid
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.errors import AppError, Forbidden, NotFound
from packly.modules.files.models import Files
from packly.modules.identity.models import MembershipType, Users
from packly.modules.notifications.service import notify
from packly.modules.orders import service
from packly.modules.orders.models import Order, OrderMessage, OrderMessageReader
from packly.modules.orders.notify import recipients
from packly.modules.orders.schemas import (
    OrderMessageCreate,
    OrderMessageFile,
    OrderMessagePage,
    OrderMessageRead,
    OrderUnread,
    OrderUnreadRead,
)

PAGE = 50
OPEN = ("confirmed", "in_progress")
WATCHING = timedelta(seconds=30)
EMAIL_EVERY = timedelta(hours=1)
Chat = Literal["not_started", "open", "closed"]


def state_of(order: Order) -> Chat:
    if order.confirmed_at is None:
        return "not_started"
    return "open" if order.status in OPEN else "closed"


def side_of(order: Order, org_id: uuid.UUID) -> Literal["buyer", "factory"]:
    return "buyer" if org_id == order.buyer_org_id else "factory"


async def page(
    db: AsyncSession,
    order: Order,
    *,
    before: int | None = None,
    viewer_org_id: uuid.UUID | None = None,
    can_write: bool = False,
) -> OrderMessagePage:
    """The newest messages (or those before ``before``), oldest first."""
    query = (
        select(OrderMessage, Users.name, Files)
        .outerjoin(Users, Users.id == OrderMessage.sender_user_id)
        .outerjoin(Files, Files.id == OrderMessage.file_id)
        .where(OrderMessage.order_id == order.id)
        .order_by(OrderMessage.seq.desc())
        .limit(PAGE + 1)
    )
    if before is not None:
        query = query.where(OrderMessage.seq < before)
    rows = (await db.execute(query)).all()
    read_by_other = 0
    if viewer_org_id is not None:
        read_by_other = int(
            await db.scalar(
                select(func.max(OrderMessageReader.read_seq)).where(
                    OrderMessageReader.order_id == order.id,
                    OrderMessageReader.organization_id != viewer_org_id,
                )
            )
            or 0
        )
    state = state_of(order)
    return OrderMessagePage(
        state=state,
        can_send=can_write and state == "open",
        read_by_other=read_by_other,
        has_older=len(rows) > PAGE,
        items=[
            OrderMessageRead(
                seq=m.seq,
                side=side_of(order, m.sender_org_id),
                sender_name=name,
                body=m.body,
                file=None
                if f is None
                else OrderMessageFile(
                    file_id=f.id,
                    filename=f.filename,
                    content_type=f.content_type,
                    size_bytes=f.size_bytes,
                ),
                sent_at=m.sent_at,
            )
            for m, name, f in reversed(rows[:PAGE])
        ],
    )


async def send(
    db: AsyncSession,
    order_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: MembershipType,
    data: OrderMessageCreate,
) -> Order:
    await service.get_for_party(db, org_id, order_id)  # 404 first
    if role == MembershipType.viewer:
        raise Forbidden("Insufficient role")
    order = await db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert order is not None
    if state_of(order) != "open":
        raise AppError(
            "order_state",
            "Messages are open from the confirmation until the order ends.",
            409,
            details={"status": order.status},
        )
    if data.file_id is not None:
        # Locked, so a file being deleted now is not attached.
        file = await db.scalar(
            select(Files.id)
            .where(
                Files.id == data.file_id,
                Files.organization_id == org_id,
                Files.status == "active",
                Files.purpose == "general",
            )
            .with_for_update(read=True)
        )
        if file is None:
            raise NotFound("file")
    seq = 1 + int(
        await db.scalar(
            select(func.max(OrderMessage.seq)).where(OrderMessage.order_id == order.id)
        )
        or 0
    )
    db.add(
        OrderMessage(
            order_id=order.id,
            seq=seq,
            sender_org_id=org_id,
            sender_user_id=user_id,
            body=data.body or None,
            file_id=data.file_id,
        )
    )
    await db.flush()
    await _tell(db, order, org_id, seq)
    return order


async def _tell(
    db: AsyncSession, order: Order, sender_org_id: uuid.UUID, seq: int
) -> None:
    other = (
        order.factory_org_id
        if sender_org_id == order.buyer_org_id
        else order.buyer_org_id
    )
    now = await service.db_clock(db)
    for user_id in await recipients(db, other):
        await db.execute(
            insert(OrderMessageReader)
            .values(order_id=order.id, user_id=user_id, organization_id=other)
            .on_conflict_do_nothing()
        )
        reader = await db.scalar(
            select(OrderMessageReader)
            .where(
                OrderMessageReader.order_id == order.id,
                OrderMessageReader.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert reader is not None
        told = reader.notified_seq > reader.read_seq
        watching = reader.seen_at is not None and now - reader.seen_at < WATCHING
        if told or watching:
            continue
        email = reader.emailed_at is None or now - reader.emailed_at >= EMAIL_EVERY
        reader.notified_seq = seq
        if email:
            reader.emailed_at = now
        await notify(
            db,
            user_id=user_id,
            kind="order.message",
            organization_id=other,
            data={"order_id": str(order.id)},
            email_context={"event": "message", "order_number": str(order.number)}
            if email
            else None,
        )


async def mark_read(
    db: AsyncSession,
    order: Order,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    seq: int,
) -> None:
    """Up to ``seq`` (never past the last message, never backwards)."""
    last = int(
        await db.scalar(
            select(func.max(OrderMessage.seq)).where(OrderMessage.order_id == order.id)
        )
        or 0
    )
    now: datetime = await service.db_clock(db)
    row = insert(OrderMessageReader).values(
        order_id=order.id,
        user_id=user_id,
        organization_id=org_id,
        read_seq=min(seq, last),
        seen_at=now,
    )
    await db.execute(
        row.on_conflict_do_update(
            index_elements=["order_id", "user_id"],
            set_={
                "read_seq": func.greatest(
                    OrderMessageReader.read_seq, row.excluded.read_seq
                ),
                "seen_at": row.excluded.seen_at,
                "organization_id": row.excluded.organization_id,
            },
        )
    )


async def unread(
    db: AsyncSession, *, user_id: uuid.UUID, org_id: uuid.UUID
) -> OrderUnreadRead:
    """The other side's messages this person has not read, by order."""
    rows = await db.execute(
        select(OrderMessage.order_id, func.count())
        .join(Order, Order.id == OrderMessage.order_id)
        .outerjoin(
            OrderMessageReader,
            and_(
                OrderMessageReader.order_id == OrderMessage.order_id,
                OrderMessageReader.user_id == user_id,
            ),
        )
        .where(
            or_(Order.buyer_org_id == org_id, Order.factory_org_id == org_id),
            OrderMessage.sender_org_id != org_id,
            OrderMessage.seq > func.coalesce(OrderMessageReader.read_seq, 0),
        )
        .group_by(OrderMessage.order_id)
    )
    orders = [OrderUnread(order_id=order_id, count=n) for order_id, n in rows]
    return OrderUnreadRead(total=sum(o.count for o in orders), orders=orders)


async def file_of(db: AsyncSession, order_id: uuid.UUID, file_id: uuid.UUID) -> Files:
    """An active file sent in this order's messages."""
    record = await db.scalar(
        select(Files)
        .join(
            OrderMessage,
            and_(
                OrderMessage.file_id == Files.id,
                OrderMessage.sender_org_id == Files.organization_id,
            ),
        )
        .where(
            OrderMessage.order_id == order_id,
            Files.id == file_id,
            Files.status == "active",
        )
        .limit(1)
    )
    if record is None:
        raise NotFound("file")
    return record


async def refuse_sent_file_delete(db: AsyncSession, file_id: uuid.UUID) -> None:
    sent = await db.scalar(
        select(OrderMessage.id).where(OrderMessage.file_id == file_id).limit(1)
    )
    if sent is not None:
        raise AppError("file_in_use", "This file was sent in an order message.", 409)
