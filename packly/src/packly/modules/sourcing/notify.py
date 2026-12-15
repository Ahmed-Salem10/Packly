"""Sourcing notifications (Phase 5, Step 5.2; architecture section 7).

Written in the business transaction, after the audit record: the
notification (and its queued email) exists only if the change commits, and
each change commits once. Recipients are the current owners and members of
the organization concerned (PD5-37), never viewers. Data keys are ids only
and no kind carries prices; ``rfq.quotation_*`` say only that a quotation
arrived. Emails carry an event code and the RFQ number, nothing else.
"""

import uuid

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.notifications.service import notify
from packly.modules.sourcing import rfq_service
from packly.modules.sourcing.models import Quotation, Rfq, RfqInvitation

EMAIL_EVENT: dict[str, str] = {
    "rfq.invited": "invited",
    "rfq.invitation_revoked": "invitation_revoked",
    "rfq.quotation_submitted": "quotation_submitted",
    "rfq.deadline_extended": "deadline_extended",
    "rfq.cancelled": "cancelled",
    "rfq.not_selected": "not_selected",  # Step 5.4, once per invitation (PD5-52)
    "rfq.deadline_reminder": "deadline_reminder",  # Step 5.5 (PD5-34)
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


async def to_org(
    db: AsyncSession,
    org_id: uuid.UUID,
    kind: str,
    rfq: Rfq,
    data: dict[str, uuid.UUID],
) -> None:
    event = EMAIL_EVENT.get(kind)
    context = {"event": event, "rfq_number": str(rfq.number)} if event else None
    for user_id in await recipients(db, org_id):
        await notify(
            db,
            user_id=user_id,
            kind=kind,
            organization_id=org_id,
            data={k: str(v) for k, v in data.items()},
            email_context=context,
        )


async def invitation_event(
    db: AsyncSession, kind: str, rfq: Rfq, invitation: RfqInvitation
) -> None:
    """Buyer- or factory-side kinds about one invitation."""
    if kind in ("rfq.invitation_accepted", "rfq.invitation_declined"):
        await to_org(
            db,
            invitation.buyer_org_id,
            kind,
            rfq,
            {"rfq_id": rfq.id, "invitation_id": invitation.id},
        )
    elif kind == "rfq.invited":
        await to_org(
            db,
            invitation.factory_org_id,
            kind,
            rfq,
            {"rfq_id": rfq.id, "invitation_id": invitation.id},
        )
    else:
        await to_org(
            db, invitation.factory_org_id, kind, rfq, {"invitation_id": invitation.id}
        )


async def quotation_event(
    db: AsyncSession, kind: str, rfq: Rfq, quotation: Quotation
) -> None:
    await to_org(
        db,
        rfq.buyer_org_id,
        kind,
        rfq,
        {"rfq_id": rfq.id, "quotation_id": quotation.id},
    )


async def _invitees(
    db: AsyncSession, rfq: Rfq, *, with_quotation: bool
) -> list[RfqInvitation]:
    """Pending and accepted invitations; for a cancellation also those with a
    submitted or withdrawn quotation (architecture section 7)."""
    active = RfqInvitation.status.in_(("pending", "accepted"))
    condition: ColumnElement[bool] = active
    if with_quotation:
        sent = RfqInvitation.id.in_(
            select(Quotation.invitation_id).where(
                Quotation.rfq_id == rfq.id,
                Quotation.status.in_(("submitted", "withdrawn")),
            )
        )
        condition = or_(active, sent)
    rows = await db.scalars(
        select(RfqInvitation)
        .where(RfqInvitation.rfq_id == rfq.id, condition)
        .order_by(RfqInvitation.invited_at, RfqInvitation.id)
    )
    return list(rows)


async def _to_invitees(
    db: AsyncSession, rfq: Rfq, kind: str, *, with_quotation: bool = False
) -> None:
    for invitation in await _invitees(db, rfq, with_quotation=with_quotation):
        await to_org(
            db, invitation.factory_org_id, kind, rfq, {"invitation_id": invitation.id}
        )


async def on_closed(db: AsyncSession, rfq: Rfq) -> None:
    await _to_invitees(db, rfq, "rfq.closed")


async def on_cancelled(db: AsyncSession, rfq: Rfq) -> None:
    await _to_invitees(db, rfq, "rfq.cancelled", with_quotation=True)


async def on_extended(db: AsyncSession, rfq: Rfq) -> None:
    await _to_invitees(db, rfq, "rfq.deadline_extended")


async def awarded(
    db: AsyncSession, factory_org_id: uuid.UUID, order_id: uuid.UUID, number: int
) -> None:
    """Step 5.3: ``rfq.awarded`` to the winning factory (category orders,
    transactional email). Losing factories hear at confirmation (5.4)."""
    for user_id in await recipients(db, factory_org_id):
        await notify(
            db,
            user_id=user_id,
            kind="rfq.awarded",
            organization_id=factory_org_id,
            data={"order_id": str(order_id)},
            email_context={"event": "awarded", "order_number": str(number)},
        )


def register() -> None:
    """Install the RFQ lifecycle producers once (Step 5.1 hook lists)."""
    for hooks, hook in (
        (rfq_service.CLOSE_HOOKS, on_closed),
        (rfq_service.CANCEL_HOOKS, on_cancelled),
        (rfq_service.EXTEND_HOOKS, on_extended),
    ):
        if hook not in hooks:
            hooks.append(hook)


register()
