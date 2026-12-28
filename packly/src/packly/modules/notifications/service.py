"""Creating and reading notifications (Phase 3, Step 3.5).

``notify`` writes the in-app row and, when the kind has an email template,
queues the email in the SAME transaction (both exist only if the business
change commits). Whether the email is actually sent is decided at send time
(current address, suppression, the user's preference for the category).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Memberships, Organizations
from packly.modules.notifications.models import NotificationPreferences, Notifications


@dataclass(frozen=True)
class Kind:
    category: str
    data_keys: frozenset[str]
    email_template: str | None


KINDS: dict[str, Kind] = {
    "invitation.received": Kind(
        "invitations", frozenset({"invitation_id"}), "invitation.received"
    ),
    "ownership.received": Kind("security", frozenset(), "ownership.received"),
    # Phase 4, Step 4.5: verification (requirements 8.3). Staff get the
    # submission in-app; the factory gets each decision in-app and by email.
    "verification.submitted": Kind("verification", frozenset({"request_id"}), None),
    "verification.re_review_opened": Kind(
        "verification", frozenset({"request_id"}), None
    ),
    "verification.approved": Kind("verification", frozenset(), "verification.updated"),
    "verification.changes_requested": Kind(
        "verification", frozenset(), "verification.updated"
    ),
    "verification.rejected": Kind("verification", frozenset(), "verification.updated"),
    "verification.revoked": Kind("verification", frozenset(), "verification.updated"),
    "verification.override_granted": Kind(
        "verification", frozenset(), "verification.updated"
    ),
    # Phase 5, Step 5.2 (architecture section 7): owners and members of the
    # organization concerned; ids only, never prices.
    "rfq.invited": Kind(
        "sourcing", frozenset({"rfq_id", "invitation_id"}), "sourcing.updated"
    ),
    "rfq.invitation_accepted": Kind(
        "sourcing", frozenset({"rfq_id", "invitation_id"}), None
    ),
    "rfq.invitation_declined": Kind(
        "sourcing", frozenset({"rfq_id", "invitation_id"}), None
    ),
    "rfq.invitation_revoked": Kind(
        "sourcing", frozenset({"invitation_id"}), "sourcing.updated"
    ),
    "rfq.quotation_submitted": Kind(
        "sourcing", frozenset({"rfq_id", "quotation_id"}), "sourcing.updated"
    ),
    "rfq.quotation_revised": Kind(
        "sourcing", frozenset({"rfq_id", "quotation_id"}), None
    ),
    "rfq.quotation_withdrawn": Kind(
        "sourcing", frozenset({"rfq_id", "quotation_id"}), None
    ),
    "rfq.deadline_extended": Kind(
        "sourcing", frozenset({"invitation_id"}), "sourcing.updated"
    ),
    "rfq.closed": Kind("sourcing", frozenset({"invitation_id"}), None),
    "rfq.cancelled": Kind("sourcing", frozenset({"invitation_id"}), "sourcing.updated"),
    # Phase 5, Step 5.3: the winning factory; orders are transactional.
    "rfq.awarded": Kind("orders", frozenset({"order_id"}), "order.updated"),
    # Phase 5, Step 5.4: order transitions to the other party; factories not
    # selected hear once, at confirmation (PD5-52; category sourcing).
    "order.confirmed": Kind("orders", frozenset({"order_id"}), "order.updated"),
    "order.declined": Kind("orders", frozenset({"order_id"}), "order.updated"),
    "order.started": Kind("orders", frozenset({"order_id"}), "order.updated"),
    "order.completed": Kind("orders", frozenset({"order_id"}), "order.updated"),
    "order.cancelled": Kind("orders", frozenset({"order_id"}), "order.updated"),
    # A message from the other party: one until it is read (orders.messages).
    "order.message": Kind("orders", frozenset({"order_id"}), "order.updated"),
    "order.completion_requested": Kind(
        "orders", frozenset({"order_id"}), "order.updated"
    ),
    "rfq.not_selected": Kind(
        "sourcing", frozenset({"invitation_id"}), "sourcing.updated"
    ),
    # Phase 5, Step 5.5: one reminder per invitation and deadline (PD5-34).
    "rfq.deadline_reminder": Kind(
        "sourcing", frozenset({"invitation_id"}), "sourcing.updated"
    ),
    # Staff account controls and subscriptions (modules/accounts).
    **{
        f"account.{event}": Kind("account", frozenset(), "account.updated")
        for event in (
            "suspended",
            "reactivated",
            "rfq_blocked",
            "rfq_unblocked",
            "subscription_activated",
            "subscription_ending",
            "subscription_ended",
        )
    },
}

# Category -> whether the user may turn its email off. Security mail cannot
# be disabled (design 9.2: transactional mail ignores preferences).
# Verification decisions are transactional too (PD-11).
CATEGORIES: dict[str, bool] = {
    "invitations": True,
    "security": False,
    "verification": False,
    "sourcing": True,  # Phase 5: email opt-out allowed, in-app always
    "orders": False,  # Phase 5, Step 5.3: transactional, like verification
    "account": False,
}
UNREAD_CAP = 100


async def notify(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: str,
    organization_id: uuid.UUID | None = None,
    data: dict[str, str] | None = None,
    email_context: dict[str, Any] | None = None,
) -> uuid.UUID:
    spec = KINDS[kind]  # KeyError: a programming error, never user input
    data = {k: str(v) for k, v in (data or {}).items()}
    if set(data) != spec.data_keys:
        raise ValueError(f"{kind} data must have exactly {sorted(spec.data_keys)}")
    for value in data.values():
        uuid.UUID(value)  # ids only
    row = Notifications(
        user_id=user_id, kind=kind, organization_id=organization_id, data=data
    )
    session.add(row)
    await session.flush()
    if spec.email_template is not None and email_context is not None:
        from packly.runtime.email.service import queue_email

        await queue_email(
            session,
            spec.email_template,
            to_user_id=user_id,
            organization_id=organization_id,
            context=email_context,
        )
    return row.id


def _visible(user_id: uuid.UUID):
    """Own notifications that name no organization, or one the user still
    belongs to (design 9.3)."""
    return and_(
        Notifications.user_id == user_id,
        or_(
            Notifications.organization_id.is_(None),
            exists().where(
                Memberships.user_id == user_id,
                Memberships.organization_id == Notifications.organization_id,
            ),
        ),
    )


@dataclass(frozen=True)
class NotificationView:
    id: uuid.UUID
    kind: str
    created_at: datetime
    read_at: datetime | None
    organization_id: uuid.UUID | None
    organization_name: str | None
    data: dict[str, str]


async def list_page(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
    unread_only: bool = False,
) -> list[NotificationView]:
    query = (
        select(Notifications, Organizations.name)
        .outerjoin(Organizations, Organizations.id == Notifications.organization_id)
        .where(_visible(user_id))
        .order_by(Notifications.created_at.desc(), Notifications.id.desc())
        .limit(limit)
    )
    if unread_only:
        query = query.where(Notifications.read_at.is_(None))
    if after is not None:
        ts, last_id = after
        query = query.where(
            or_(
                Notifications.created_at < ts,
                and_(Notifications.created_at == ts, Notifications.id < last_id),
            )
        )
    rows = (await session.execute(query)).all()
    return [
        NotificationView(
            n.id, n.kind, n.created_at, n.read_at, n.organization_id, name, dict(n.data)
        )
        for n, name in rows
    ]


async def unread_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Exact up to UNREAD_CAP (the UI shows 99+); bounded work per call."""
    capped = (
        select(Notifications.id)
        .where(_visible(user_id), Notifications.read_at.is_(None))
        .limit(UNREAD_CAP)
        .subquery()
    )
    return int(await session.scalar(select(func.count()).select_from(capped)) or 0)


async def mark_read(
    session: AsyncSession, user_id: uuid.UUID, notification_id: uuid.UUID
) -> bool:
    """False when the id is not one of the caller's visible notifications
    (unknown and foreign ids are indistinguishable)."""
    result = await session.execute(
        update(Notifications)
        .where(Notifications.id == notification_id, _visible(user_id))
        .values(read_at=func.coalesce(Notifications.read_at, func.now()))
        .returning(Notifications.id)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none() is not None


async def mark_all_read(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(
        update(Notifications)
        .where(Notifications.user_id == user_id, Notifications.read_at.is_(None))
        .values(read_at=func.now())
        .returning(Notifications.id)
        .execution_options(synchronize_session=False)
    )
    return len(result.scalars().all())


async def preferences(session: AsyncSession, user_id: uuid.UUID) -> dict[str, bool]:
    stored = dict(
        (
            await session.execute(
                select(
                    NotificationPreferences.category,
                    NotificationPreferences.email_enabled,
                ).where(NotificationPreferences.user_id == user_id)
            )
        ).all()
    )
    return {
        category: (stored.get(category, True) if editable else True)
        for category, editable in CATEGORIES.items()
    }


async def set_preference(
    session: AsyncSession, user_id: uuid.UUID, category: str, email_enabled: bool
) -> None:
    if not CATEGORIES.get(category, False):
        raise ValueError("category not editable")
    await session.execute(
        insert(NotificationPreferences)
        .values(user_id=user_id, category=category, email_enabled=email_enabled)
        .on_conflict_do_update(
            index_elements=["user_id", "category"],
            set_={"email_enabled": email_enabled, "updated_at": func.now()},
        )
    )


async def email_enabled(
    session: AsyncSession, user_id: uuid.UUID, category: str
) -> bool:
    if not CATEGORIES.get(category, False):
        return True  # non-editable categories always send
    value = await session.scalar(
        select(NotificationPreferences.email_enabled).where(
            NotificationPreferences.user_id == user_id,
            NotificationPreferences.category == category,
        )
    )
    return True if value is None else bool(value)
