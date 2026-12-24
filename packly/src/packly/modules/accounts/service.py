"""Staff controls on tenant accounts, and factory subscriptions.

* **Suspend**: members can no longer open the organization (403
  ``organization_suspended``, see ``identity.deps``), and a suspended factory
  is not listed, invited or awarded. Nothing is deleted; lifting it restores
  everything.
* **Block RFQs**: the factory keeps working on what it has, but is not
  listed, matched or invited to anything new.
* **Subscriptions**: a factory whose period ended is treated like a blocked
  one until it renews. A factory that never had a period still receives
  RFQs: the rule starts with the first period staff record for it.
* **Delete**: only an organization with nothing to keep. For a test account,
  staff may also give up its uploaded files, designs and people.

Every change locks the organization, and writes its audit event and its
notices in the same transaction. Reasons and notes are never audited.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.modules.accounts import notify as notices
from packly.modules.accounts.models import PERIOD_MONTHS, Subscriptions
from packly.modules.accounts.schemas import (
    AccountControls,
    AdminSubscriptionRead,
    FactorySubscription,
    SubscriptionCreate,
    SubscriptionRead,
)
from packly.modules.catalog.models import Factory
from packly.modules.files.models import Files
from packly.modules.identity.models import (
    Memberships,
    Organizations,
    OrgType,
    Users,
)
from packly.modules.identity.repository import AdminRepository
from packly.modules.sourcing import clock
from packly.modules.sourcing.models import Rfq, RfqInvitation
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
)

ENDING_WITHIN = timedelta(days=7)


def subscription_state(ends_at: datetime | None, now: datetime) -> str:
    if ends_at is None:
        return "none"
    if ends_at <= now:
        return "ended"
    return "ending" if ends_at <= now + ENDING_WITHIN else "active"


def _factory_only(org: Organizations) -> None:
    if OrgType(org.type) != OrgType.factory:
        raise AppError("factory_required", "Only factories have this.", 409)


async def _locked(db: AsyncSession, org_id: uuid.UUID) -> Organizations:
    org = await AdminRepository(db).lock_tenant(org_id)
    if org is None:
        raise NotFound("organization")
    return org


def _audit(
    db: AsyncSession,
    action: audit.AuditAction,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    metadata: dict[str, object] | None = None,
    subscription_id: uuid.UUID | None = None,
) -> None:
    audit.record(
        db,
        action=action,
        target_type="subscription" if subscription_id else "organization",
        target_id=subscription_id or org_id,
        actor_user_id=actor_id,
        organization_id=org_id,
        metadata=metadata or {},
    )


# ───────────────────────── suspend, block ─────────────────────────


async def set_suspension(
    db: AsyncSession, actor_id: uuid.UUID, org_id: uuid.UUID, reason: str | None
) -> None:
    """``reason`` suspends (again: only the reason changes); ``None`` lifts."""
    org = await _locked(db, org_id)
    was = org.suspended_at is not None
    if reason is None:
        if not was:
            return
        org.suspended_at = org.suspension_reason = None
        _audit(db, "organization.reactivated", org_id, actor_id)
        await notices.to_members(db, org_id, "reactivated")
        return
    now = await clock.db_clock(db)
    org.suspension_reason = reason
    if not was:
        org.suspended_at = now
        _audit(db, "organization.suspended", org_id, actor_id)
        await notices.to_members(db, org_id, "suspended")


async def set_rfq_block(
    db: AsyncSession, actor_id: uuid.UUID, org_id: uuid.UUID, reason: str | None
) -> None:
    org = await _locked(db, org_id)
    _factory_only(org)
    was = org.rfq_blocked_at is not None
    if reason is None:
        if not was:
            return
        org.rfq_blocked_at = org.rfq_block_reason = None
        _audit(db, "organization.rfq_unblocked", org_id, actor_id)
        await notices.to_members(db, org_id, "rfq_unblocked")
        return
    now = await clock.db_clock(db)
    org.rfq_block_reason = reason
    if not was:
        org.rfq_blocked_at = now
        _audit(db, "organization.rfq_blocked", org_id, actor_id)
        await notices.to_members(db, org_id, "rfq_blocked")


# ───────────────────────── subscriptions ─────────────────────────


async def activate(
    db: AsyncSession, actor_id: uuid.UUID, org_id: uuid.UUID, data: SubscriptionCreate
) -> Subscriptions:
    """Add a period: after the current one when it has not ended, else now."""
    org = await _locked(db, org_id)
    _factory_only(org)
    if org.subscription_ends_at != data.current_ends_at:
        raise AppError("subscription_changed", "The subscription changed; reload.", 409)
    now = await clock.db_clock(db)
    starts = max(now, org.subscription_ends_at or now)
    # Calendar months in Cairo: a period paid on the 5th ends on a 5th.
    ends = await db.scalar(
        text(
            "SELECT ((CAST(:s AS timestamptz) AT TIME ZONE 'Africa/Cairo')"
            " + make_interval(months => :m)) AT TIME ZONE 'Africa/Cairo'"
        ),
        {"s": starts, "m": PERIOD_MONTHS[data.period]},
    )
    assert ends is not None
    row = Subscriptions(
        organization_id=org_id,
        period=data.period,
        amount_egp=data.amount_egp,
        note=data.note,
        starts_at=starts,
        ends_at=ends,
        created_by=actor_id,
    )
    db.add(row)
    org.subscription_ends_at = ends
    await db.flush()
    _audit(
        db,
        "subscription.activated",
        org_id,
        actor_id,
        {"period": data.period, "amount_egp": str(data.amount_egp)},
        row.id,
    )
    await notices.to_members(db, org_id, "subscription_activated", ends)
    return row


async def cancel(
    db: AsyncSession, actor_id: uuid.UUID, org_id: uuid.UUID, row_id: uuid.UUID
) -> None:
    """Undo a period recorded by mistake: the last one only, so the others
    keep their dates."""
    org = await _locked(db, org_id)
    rows = list(
        await db.scalars(
            select(Subscriptions)
            .where(
                Subscriptions.organization_id == org_id,
                Subscriptions.cancelled_at.is_(None),
            )
            .order_by(Subscriptions.ends_at.desc())
        )
    )
    row = next((r for r in rows if r.id == row_id), None)
    if row is None:
        raise NotFound("subscription")
    if row is not rows[0]:
        raise AppError(
            "subscription_not_last", "Only the last period can be cancelled.", 409
        )
    row.cancelled_at = await clock.db_clock(db)
    row.cancelled_by = actor_id
    org.subscription_ends_at = rows[1].ends_at if len(rows) > 1 else None
    _audit(
        db,
        "subscription.cancelled",
        org_id,
        actor_id,
        {"period": row.period, "amount_egp": str(row.amount_egp)},
        row.id,
    )


# ───────────────────────── delete ─────────────────────────


async def delete_blockers(db: AsyncSession, org_id: uuid.UUID) -> list[str]:
    """What must be kept. Files include deleted ones until the purge job has
    removed their bytes and rows."""
    checks = {
        "rfqs": exists().where(Rfq.buyer_org_id == org_id),
        "invitations": exists().where(RfqInvitation.factory_org_id == org_id),
        "files": exists().where(Files.organization_id == org_id),
        "verification": exists().where(VerificationRequest.organization_id == org_id)
        | exists().where(VerificationGrant.organization_id == org_id),
        "payments": exists().where(
            Subscriptions.organization_id == org_id, Subscriptions.amount_egp > 0
        ),
    }
    row = (
        await db.execute(select(*(c.label(name) for name, c in checks.items())))
    ).one()
    return [name for name, found in zip(checks, row, strict=True) if found]


async def delete_organization(
    db: AsyncSession,
    actor_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    test_account: bool = False,
) -> None:
    """Members keep their user accounts. Any reference this check does not
    know is refused by its foreign key.

    ``test_account`` also deletes its files, and the accounts of members who
    belong to no other organization (so never a staff member's). Requests,
    verification and payments still refuse. The files' bytes have no row any
    more: the hourly ``files.purge`` removes them as orphans.
    """
    org = await _locked(db, org_id)
    blockers = await delete_blockers(db, org_id)
    if test_account:
        blockers = [b for b in blockers if b != "files"]
    if blockers:
        raise AppError(
            "organization_in_use",
            "This organization has records that must be kept.",
            409,
            details={"blockers": blockers},
        )
    kind = OrgType(org.type).value
    people: list[uuid.UUID] = []
    if test_account:
        # Locked (after the organization, as everywhere): nobody can join
        # another organization between the check below and the delete.
        people = list(
            await db.scalars(
                select(Users.id)
                .join(Memberships, Memberships.user_id == Users.id)
                .where(Memberships.organization_id == org_id)
                .order_by(Users.id)
                .with_for_update(of=Users)
            )
        )
    await db.execute(
        delete(Subscriptions).where(Subscriptions.organization_id == org_id)
    )
    await db.execute(delete(Factory).where(Factory.org_id == org_id))
    if test_account:
        org.logo_file_id = None  # it references one of the files
        await db.flush()
        await db.execute(delete(Files).where(Files.organization_id == org_id))
    await db.execute(delete(Organizations).where(Organizations.id == org_id))
    if people:
        await db.execute(
            delete(Users)
            .where(
                Users.id.in_(people),
                ~exists().where(Memberships.user_id == Users.id),
            )
            .execution_options(synchronize_session=False)
        )
    _audit(db, "organization.deleted", org_id, actor_id, {"type": kind})


# ───────────────────────── reads ─────────────────────────


async def controls(db: AsyncSession, org_id: uuid.UUID) -> AccountControls:
    org = await AdminRepository(db).get_tenant(org_id)
    if org is None:
        raise NotFound("organization")
    now = await clock.db_clock(db)
    rows = await db.scalars(
        select(Subscriptions)
        .where(Subscriptions.organization_id == org_id)
        .order_by(Subscriptions.created_at.desc(), Subscriptions.id.desc())
        .limit(100)
    )
    return AccountControls(
        suspended_at=org.suspended_at,
        suspension_reason=org.suspension_reason,
        rfq_blocked_at=org.rfq_blocked_at,
        rfq_block_reason=org.rfq_block_reason,
        subscription_state=subscription_state(org.subscription_ends_at, now),  # type: ignore[arg-type]
        subscription_ends_at=org.subscription_ends_at,
        subscriptions=[AdminSubscriptionRead.model_validate(r) for r in rows],
        delete_blockers=await delete_blockers(db, org_id),  # type: ignore[arg-type]
    )


async def factory_view(db: AsyncSession, org_id: uuid.UUID) -> FactorySubscription:
    org = await db.get(Organizations, org_id)
    assert org is not None
    now = await clock.db_clock(db)
    state = subscription_state(org.subscription_ends_at, now)
    rows = await db.scalars(
        select(Subscriptions)
        .where(
            Subscriptions.organization_id == org_id,
            Subscriptions.cancelled_at.is_(None),
        )
        .order_by(Subscriptions.ends_at.desc())
        .limit(50)
    )
    blocked = org.rfq_blocked_at is not None
    return FactorySubscription(
        state=state,  # type: ignore[arg-type]
        ends_at=org.subscription_ends_at,
        receives_rfqs=not blocked and state != "ended",
        rfq_blocked=blocked,
        rfq_block_reason=org.rfq_block_reason,
        periods=[SubscriptionRead.model_validate(r) for r in rows],
    )
