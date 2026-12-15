"""Order notifications (Phase 5, Step 5.4; architecture section 7).

Each transition notifies the other party's current owners and members
(PD5-37), in the transaction that makes the change. Category ``orders``:
transactional, no email opt-out. Data is the order ID only; the email names
the order number and nothing else (no prices, reasons or notes).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.notifications.service import notify
from packly.modules.orders.models import Order

# Audit action → (notification kind, email event).
EVENTS: dict[str, str] = {
    "order.confirmed": "confirmed",
    "order.declined": "declined",
    "order.started": "started",
    "order.completed": "completed",
    "order.cancelled": "cancelled",
    "order.completion_requested": "completion_requested",
}


async def recipients(db: AsyncSession, org_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await db.scalars(
        select(Memberships.user_id)
        .where(
            Memberships.organization_id == org_id,
            Memberships.role.in_([MembershipType.owner, MembershipType.member]),
        )
        .order_by(Memberships.user_id)
    )
    return list(rows)


async def transition(db: AsyncSession, order: Order, kind: str, side: str) -> None:
    """``kind`` (an ``order.*`` kind) to the party that did not act."""
    other = order.factory_org_id if side == "buyer" else order.buyer_org_id
    context = {"event": EVENTS[kind], "order_number": str(order.number)}
    for user_id in await recipients(db, other):
        await notify(
            db,
            user_id=user_id,
            kind=kind,
            organization_id=other,
            data={"order_id": str(order.id)},
            email_context=context,
        )
