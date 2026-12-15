"""Invitations (Phase 5, Step 5.2; workflows section 3, I1–I5).

Locks follow the global order (architecture 4.1): invite takes the
organization rows FOR SHARE (buyer and factories, sorted) and then the RFQ
exclusively (see invite()); responses and revocations take the RFQ shared and then the
invitation. The database clock is read after the locks (PD5-43).

Visibility (PD5-01): a factory sees an invitation that is pending, accepted
or declined, never a revoked one (404, as if it never existed). The buyer
sees every invitation of its RFQs with the factory's name and the quotation's
state, never its prices or drafts.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.core.pagination import decode_cursor, encode_cursor
from packly.modules.catalog.models import Factory
from packly.modules.files.models import Files
from packly.modules.identity.models import Memberships, Organizations, OrgType
from packly.modules.sourcing import clock, locks, rfq_service
from packly.modules.sourcing import notify as notices
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.models import (
    Quotation,
    QuotationRevision,
    Rfq,
    RfqAttachment,
    RfqInvitation,
)
from packly.modules.sourcing.schemas import (
    BuyerInvitationRead,
    FactoryInvitationRead,
    FactoryRef,
    InvitationPage,
    InvitationSummary,
    QuotationSummary,
)

MAX_ACTIVE = 30  # per RFQ (FR-INV-02)
ACTIVE = ("pending", "accepted")


def invitation_not_found() -> AppError:
    return NotFound("invitation")


def _state(code: str, message: str) -> AppError:
    return AppError(code, message, 409)


def version_mismatch() -> AppError:
    return AppError(
        "version_mismatch", "This invitation was changed; reload and retry.", 409
    )


def _audit(
    db: AsyncSession,
    action: audit.AuditAction,
    invitation: RfqInvitation,
    actor_id: uuid.UUID | None,
    org_id: uuid.UUID,
    **metadata: object,
) -> None:
    audit.record(
        db,
        action=action,
        target_type="rfq_invitation",
        target_id=invitation.id,
        actor_user_id=actor_id,
        organization_id=org_id,
        metadata=metadata,
    )


def effective(invitation: RfqInvitation, rfq: Rfq, now: datetime) -> str:
    """Derived ``expired``: pending while the RFQ no longer accepts quotes."""
    if invitation.status == "pending" and not rfq_service.is_open(rfq, now):
        return "expired"
    return invitation.status


# ───────────────────────── I1: invite ─────────────────────────


@dataclass(frozen=True)
class _Candidate:
    org: Organizations | None
    factory: Factory | None


async def invite(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, factory_ids: list[uuid.UUID]
) -> tuple[Rfq, list[RfqInvitation]]:
    await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)  # 404 first
    orgs = await locks.share_organizations(db, [ctx.org_id, *factory_ids])
    # Exclusive, not shared as in the architecture's table 4.2: two invites
    # under share locks both pass the duplicate check (the partial unique
    # index then fails one with a 500) and can together exceed the cap of
    # 30, which no constraint enforces. Found by C-04; the order is still
    # organizations (share) → RFQ, so no new deadlock path.
    rfq = await locks.lock_rfq(db, rfq_id, ctx.org_id)
    if rfq is None:
        raise rfq_service.rfq_not_found()
    now = await clock.db_clock(db)
    if not rfq_service.is_open(rfq, now):
        raise rfq_service.not_published()

    profiles = {
        f.org_id: f
        for f in await db.scalars(
            select(Factory).where(Factory.org_id.in_(factory_ids))
        )
    }
    refused: dict[str, str] = {}
    for fid in factory_ids:
        org, factory = orgs.get(fid), profiles.get(fid)
        if org is None or OrgType(org.type) != OrgType.factory or factory is None:
            refused[str(fid)] = "unknown"
        elif not org.verified:
            refused[str(fid)] = "not_verified"
        elif not factory.rfq_listing or not factory.active:
            refused[str(fid)] = "not_listed"
    if refused:
        raise AppError(
            "factory_not_eligible",
            "Some factories cannot be invited.",
            409,
            details={"factories": refused},
        )

    # PD5-35: a current member shared with the buyer organization.
    buyer_members = select(Memberships.user_id).where(
        Memberships.organization_id == ctx.org_id
    )
    conflicted = sorted(
        str(org_id)
        for org_id in await db.scalars(
            select(Memberships.organization_id)
            .where(
                Memberships.organization_id.in_(factory_ids),
                Memberships.user_id.in_(buyer_members),
            )
            .distinct()
        )
    )
    if conflicted:
        raise AppError(
            "conflict_of_interest",
            "A factory shares a member with your organization.",
            409,
            details={"organization_ids": conflicted},
        )

    existing = sorted(
        str(org_id)
        for org_id in await db.scalars(
            select(RfqInvitation.factory_org_id).where(
                RfqInvitation.rfq_id == rfq.id,
                RfqInvitation.factory_org_id.in_(factory_ids),
                RfqInvitation.status.in_(ACTIVE),
            )
        )
    )
    if existing:
        raise AppError(
            "invitation_exists",
            "Some factories already have an active invitation.",
            409,
            details={"organization_ids": existing},
        )
    active = await db.scalar(
        select(func.count())
        .select_from(RfqInvitation)
        .where(RfqInvitation.rfq_id == rfq.id, RfqInvitation.status.in_(ACTIVE))
    )
    if (active or 0) + len(factory_ids) > MAX_ACTIVE:
        raise AppError(
            "invitation_limit",
            f"An RFQ can have at most {MAX_ACTIVE} active invitations.",
            409,
            details={"limit": MAX_ACTIVE, "active": active or 0},
        )

    created: list[RfqInvitation] = []
    for fid in factory_ids:
        invitation = RfqInvitation(
            rfq_id=rfq.id,
            buyer_org_id=ctx.org_id,
            factory_org_id=fid,
            status="pending",
            invited_by=ctx.user_id,
            invited_at=now,
        )
        db.add(invitation)
        created.append(invitation)
    await db.flush()
    for invitation in created:
        _audit(db, "rfq.invitation_created", invitation, ctx.user_id, ctx.org_id)
        await notices.invitation_event(db, "rfq.invited", rfq, invitation)
    return rfq, created


# ───────────────────────── I5: revoke (buyer) ─────────────────────────


async def revoke(
    db: AsyncSession,
    ctx: SideContext,
    rfq_id: uuid.UUID,
    invitation_id: uuid.UUID,
    version: int,
    reason: str,
    note: str | None,
) -> tuple[Rfq, RfqInvitation]:
    if reason == "other" and not note:
        raise rfq_service.reason_required()
    await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)
    rfq = await locks.lock_rfq(db, rfq_id, ctx.org_id, shared=True)
    if rfq is None:
        raise rfq_service.rfq_not_found()
    invitation = await locks.lock_invitation(db, invitation_id)
    if invitation is None or invitation.rfq_id != rfq.id:
        raise invitation_not_found()
    quotation = await locks.lock_quotation(db, invitation.id)
    now = await clock.db_clock(db)
    if quotation is not None and quotation.status in ("submitted", "withdrawn"):
        raise _state(
            "invitation_has_quotation",
            "The factory already submitted a quotation.",
        )
    if invitation.status not in ACTIVE:
        raise _state("invitation_not_active", "This invitation is not active.")
    if not rfq_service.is_open(rfq, now):
        raise rfq_service.not_published()
    if version != invitation.version:
        raise version_mismatch()
    if quotation is not None:  # a draft only: deleted with the invitation
        await db.delete(quotation)
    invitation.status = "revoked"
    invitation.revoked_at = now
    invitation.revoked_by = ctx.user_id
    invitation.revoke_reason = reason
    invitation.revoke_note = note or None
    invitation.version += 1
    await db.flush()
    _audit(
        db, "rfq.invitation_revoked", invitation, ctx.user_id, ctx.org_id, reason=reason
    )
    await notices.invitation_event(db, "rfq.invitation_revoked", rfq, invitation)
    return rfq, invitation


# ───────────────────────── I3, I4: respond (factory) ─────────────────────────


async def _factory_invitation(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID
) -> RfqInvitation:
    invitation = await db.scalar(
        select(RfqInvitation).where(
            RfqInvitation.id == invitation_id,
            RfqInvitation.factory_org_id == ctx.org_id,
            RfqInvitation.status != "revoked",
        )
    )
    if invitation is None:
        raise invitation_not_found()
    return invitation


async def lock_for_factory(
    db: AsyncSession,
    ctx: SideContext,
    invitation_id: uuid.UUID,
    *,
    shared_invitation: bool = False,
) -> tuple[Rfq, RfqInvitation]:
    """RFQ (shared) → invitation, re-checked under the locks."""
    first = await _factory_invitation(db, ctx, invitation_id)
    rfq = await locks.lock_rfq(db, first.rfq_id, shared=True)
    invitation = await locks.lock_invitation(
        db, invitation_id, shared=shared_invitation
    )
    if (
        rfq is None
        or invitation is None
        or invitation.factory_org_id != ctx.org_id
        or invitation.status == "revoked"
    ):
        raise invitation_not_found()
    return rfq, invitation


async def respond(
    db: AsyncSession,
    ctx: SideContext,
    invitation_id: uuid.UUID,
    version: int,
    *,
    accept: bool,
    reason: str | None = None,
    note: str | None = None,
) -> tuple[Rfq, RfqInvitation]:
    if not accept and reason == "other" and not note:
        raise rfq_service.reason_required()
    rfq, invitation = await lock_for_factory(db, ctx, invitation_id)
    now = await clock.db_clock(db)
    if invitation.status != "pending":
        raise _state("invitation_not_pending", "This invitation was answered.")
    if not rfq_service.is_open(rfq, now):
        raise rfq_service.not_published()
    if version != invitation.version:
        raise version_mismatch()
    invitation.status = "accepted" if accept else "declined"
    invitation.responded_at = now
    invitation.responded_by = ctx.user_id
    if not accept:
        invitation.decline_reason = reason
        invitation.decline_note = note or None
    invitation.version += 1
    await db.flush()
    if accept:
        _audit(db, "rfq.invitation_accepted", invitation, ctx.user_id, ctx.org_id)
        await notices.invitation_event(db, "rfq.invitation_accepted", rfq, invitation)
    else:
        _audit(
            db,
            "rfq.invitation_declined",
            invitation,
            ctx.user_id,
            ctx.org_id,
            reason=reason,
        )
        await notices.invitation_event(db, "rfq.invitation_declined", rfq, invitation)
    return rfq, invitation


# ───────────────────────── reads ─────────────────────────


async def _summaries(
    db: AsyncSession, invitation_ids: list[uuid.UUID]
) -> dict[uuid.UUID, QuotationSummary]:
    """Submitted or withdrawn quotations only (drafts are private)."""
    if not invitation_ids:
        return {}
    rows = (
        await db.execute(
            select(
                Quotation, QuotationRevision.revision_no, QuotationRevision.submitted_at
            )
            .outerjoin(
                QuotationRevision, QuotationRevision.id == Quotation.current_revision_id
            )
            .where(Quotation.invitation_id.in_(invitation_ids))
        )
    ).all()
    out: dict[uuid.UUID, QuotationSummary] = {}
    for quotation, revision_no, submitted_at in rows:
        out[quotation.invitation_id] = QuotationSummary(
            id=quotation.id,
            status=quotation.status,
            current_revision_no=revision_no,
            submitted_at=submitted_at,
        )
    return out


async def buyer_list(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID
) -> list[BuyerInvitationRead]:
    rfq = await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)
    return await of_rfq(db, rfq)


async def of_rfq(db: AsyncSession, rfq: Rfq) -> list[BuyerInvitationRead]:
    """Every invitation of the RFQ as its buyer sees it (E14; staff E45)."""
    now = await clock.db_clock(db)
    rows = (
        await db.execute(
            select(RfqInvitation, Organizations.name, Organizations.verified)
            .join(Organizations, Organizations.id == RfqInvitation.factory_org_id)
            .where(RfqInvitation.rfq_id == rfq.id)
            .order_by(RfqInvitation.invited_at, RfqInvitation.id)
        )
    ).all()
    quotations = await _summaries(db, [r[0].id for r in rows])
    out = []
    for invitation, name, verified in rows:
        summary = quotations.get(invitation.id)
        out.append(
            buyer_read(
                invitation,
                rfq,
                now,
                name,
                verified,
                summary if summary and summary.status != "draft" else None,
            )
        )
    return out


def buyer_read(
    invitation: RfqInvitation,
    rfq: Rfq,
    now: datetime,
    name: str,
    verified: bool,
    quotation: QuotationSummary | None,
) -> BuyerInvitationRead:
    return BuyerInvitationRead(
        id=invitation.id,
        factory=FactoryRef(
            organization_id=invitation.factory_org_id, name=name, verified=verified
        ),
        status=invitation.status,  # type: ignore[arg-type]
        effective_status=effective(invitation, rfq, now),  # type: ignore[arg-type]
        invited_at=invitation.invited_at,
        viewed_at=invitation.viewed_at,
        responded_at=invitation.responded_at,
        decline_reason=invitation.decline_reason,  # type: ignore[arg-type]
        decline_note=invitation.decline_note,
        revoke_reason=invitation.revoke_reason,  # type: ignore[arg-type]
        revoke_note=invitation.revoke_note,
        version=invitation.version,
        quotation=quotation,
    )


async def buyer_read_one(
    db: AsyncSession, rfq: Rfq, invitation: RfqInvitation
) -> BuyerInvitationRead:
    now = await clock.db_clock(db)
    org = await db.get(Organizations, invitation.factory_org_id)
    assert org is not None
    summary = (await _summaries(db, [invitation.id])).get(invitation.id)
    return buyer_read(
        invitation,
        rfq,
        now,
        org.name,
        org.verified,
        summary if summary and summary.status != "draft" else None,
    )


def _invitation_filter(status: str, now: datetime):
    open_rfq = and_(Rfq.status == "published", Rfq.quote_deadline > now)
    if status == "pending":
        return and_(RfqInvitation.status == "pending", open_rfq)
    if status == "expired":
        return and_(RfqInvitation.status == "pending", ~open_rfq)
    return RfqInvitation.status == status


async def factory_list(
    db: AsyncSession,
    ctx: SideContext,
    *,
    status: str | None,
    after: str | None,
    limit: int,
) -> InvitationPage:
    now = await clock.db_clock(db)
    query = (
        select(RfqInvitation, Rfq, Organizations.name)
        .join(Rfq, Rfq.id == RfqInvitation.rfq_id)
        .join(Organizations, Organizations.id == RfqInvitation.buyer_org_id)
        .where(
            RfqInvitation.factory_org_id == ctx.org_id,
            RfqInvitation.status != "revoked",
        )
    )
    if status:
        query = query.where(_invitation_filter(status, now))
    if after:
        at, last_id = decode_cursor(after)
        query = query.where(
            or_(
                RfqInvitation.invited_at < at,
                and_(RfqInvitation.invited_at == at, RfqInvitation.id < last_id),
            )
        )
    rows = (
        await db.execute(
            query.order_by(
                RfqInvitation.invited_at.desc(), RfqInvitation.id.desc()
            ).limit(limit + 1)
        )
    ).all()
    page = rows[:limit]
    quotations = await _summaries(db, [r[0].id for r in page])
    cairo = await clock.cairo_wall_times(db, [r[1].quote_deadline for r in page])
    items = [
        InvitationSummary(
            id=invitation.id,
            status=invitation.status,  # type: ignore[arg-type]
            effective_status=effective(invitation, rfq, now),  # type: ignore[arg-type]
            rfq_id=rfq.id,
            rfq_number=rfq.number,
            rfq_title=rfq.title,
            buyer_name=buyer_name,
            quote_deadline=rfq.quote_deadline,
            quote_deadline_cairo=cairo[i],
            rfq_effective_status=rfq_service.effective_status(rfq, now),  # type: ignore[arg-type]
            invited_at=invitation.invited_at,
            quotation_status=q.status if (q := quotations.get(invitation.id)) else None,
        )
        for i, (invitation, rfq, buyer_name) in enumerate(page)
    ]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1][0]
        next_cursor = encode_cursor(
            SimpleNamespace(created_at=last.invited_at, id=last.id)
        )
    return InvitationPage(items=items, next_cursor=next_cursor, server_time=now)


async def factory_read(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, *, mark_viewed: bool
) -> FactoryInvitationRead:
    """E17. The first open sets ``viewed_at`` (guarded; no version change and
    no audit, I2)."""
    invitation = await _factory_invitation(db, ctx, invitation_id)
    if mark_viewed and invitation.viewed_at is None:
        await db.execute(
            update(RfqInvitation)
            .where(RfqInvitation.id == invitation.id, RfqInvitation.viewed_at.is_(None))
            .values(viewed_at=func.clock_timestamp())
            .execution_options(synchronize_session=False)
        )
    return await factory_view(db, invitation)


async def factory_view(
    db: AsyncSession, invitation: RfqInvitation
) -> FactoryInvitationRead:
    await db.refresh(invitation)
    rfq = await db.get(Rfq, invitation.rfq_id)
    assert rfq is not None
    now = await clock.db_clock(db)
    buyer = await db.get(Organizations, invitation.buyer_org_id)
    summary = (await _summaries(db, [invitation.id])).get(invitation.id)
    return FactoryInvitationRead(
        id=invitation.id,
        status=invitation.status,  # type: ignore[arg-type]
        effective_status=effective(invitation, rfq, now),  # type: ignore[arg-type]
        version=invitation.version,
        buyer_name=buyer.name if buyer else "",
        invited_at=invitation.invited_at,
        responded_at=invitation.responded_at,
        decline_reason=invitation.decline_reason,  # type: ignore[arg-type]
        decline_note=invitation.decline_note,
        rfq=await rfq_service.read(db, rfq, now),
        quotation=summary,
    )


async def factory_attachment(
    db: AsyncSession, ctx: SideContext, invitation_id: uuid.UUID, file_id: uuid.UUID
) -> tuple[RfqInvitation, Files]:
    """E20: a buyer file of the invitation's RFQ, for a pending, accepted or
    declined invitation of the path organization (one query)."""
    row = (
        await db.execute(
            select(RfqInvitation, Files)
            .join(RfqAttachment, RfqAttachment.rfq_id == RfqInvitation.rfq_id)
            .join(
                Files,
                and_(
                    Files.id == RfqAttachment.file_id,
                    Files.organization_id == RfqInvitation.buyer_org_id,
                ),
            )
            .where(
                RfqInvitation.id == invitation_id,
                RfqInvitation.factory_org_id == ctx.org_id,
                RfqInvitation.status != "revoked",
                RfqAttachment.file_id == file_id,
                Files.status == "active",
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound("file")
    invitation, record = row
    return invitation, record


def record_attachment_view(
    db: AsyncSession, ctx: SideContext, invitation: RfqInvitation
) -> None:
    _audit(db, "rfq.attachment_viewed", invitation, ctx.user_id, ctx.org_id)
