"""Invitations (Phase 2 plan 1.5; Step 2.6 design).

No email and no secret link: the invitee proves the address by signing in
with an email OTP. Every mutation is one transaction that locks the
organization row FIRST and then, where it touches one, the invitation row:
the lock order of the member mutations (Step 2.5 design 10), so invitation
and member mutations serialize per organization and never deadlock.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.modules.identity.models import MembershipType
from packly.modules.identity.repository import (
    InvitationRepository,
    InvitationRow,
    MembershipRepository,
    MyInvitationRow,
    OrganizationRepository,
)
from packly.modules.identity.service import (
    ActorNotMemberError,
    IdentityError,
    OrganizationNotFoundError,
    PermissionDeniedError,
)

INVITATION_TTL = timedelta(days=7)  # O3
MAX_LIVE_PENDING = 100  # O4, per organization
MY_INVITATIONS_LIMIT = 100

_ONE_PENDING_INDEX = "uq_organization_invitations_one_pending"


class AlreadyMemberError(IdentityError):
    """The address (or the caller) is already a member of the organization."""


class InvitationPendingError(IdentityError):
    """A pending, unexpired invitation for this address already exists."""


class PendingInvitationLimitError(IdentityError):
    """The organization already has the maximum of live pending invitations."""


class InvitationNotFoundError(IdentityError):
    """Unknown, foreign, answered, revoked or expired: always the same."""


@dataclass(frozen=True)
class AcceptedInvitation:
    organization_id: uuid.UUID
    role: MembershipType


def _now() -> datetime:
    return datetime.now(UTC)


class InvitationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.invitations = InvitationRepository(session)
        self.orgs = OrganizationRepository(session)
        self.memberships = MembershipRepository(session)

    # ───────── owner side ─────────
    async def create(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        *,
        email: str,
        role: MembershipType,
    ) -> InvitationRow:
        """Design 3.1, in order, under the organization lock. ``email`` is
        already normalized by the schema."""
        now = _now()
        try:
            await self._lock_org(org_id)
            await self._require_locked_owner(actor_id, org_id)
            if await self.invitations.is_member_email(org_id, email):
                raise AlreadyMemberError("This address is already a member.")
            pending = await self.invitations.pending_for_email(org_id, email)
            if pending is not None:
                if pending.expires_at > now:
                    raise InvitationPendingError("An invitation is already pending.")
                await self.invitations.set_status(
                    org_id, pending.id, status="expired", now=now
                )
            if await self.invitations.count_live_pending(org_id, now) >= (
                MAX_LIVE_PENDING
            ):
                raise PendingInvitationLimitError("Too many pending invitations.")
            invitation_id = await self.invitations.create(
                org_id,
                email=email,
                role=role,
                invited_by_user_id=actor_id,
                expires_at=now + INVITATION_TTL,
            )
            audit.record(
                self.session,
                action="invitation.created",
                target_type="invitation",
                target_id=invitation_id,
                actor_user_id=actor_id,
                organization_id=org_id,
                metadata={"invitation_id": str(invitation_id), "role": role.value},
            )
            # Phase 3, Step 3.5: same transaction as the invitation.
            from packly.modules.notifications.producers import on_invitation_created

            await on_invitation_created(
                self.session,
                org_id=org_id,
                invitation_id=invitation_id,
                email=email,
                role=role.value,
            )
            row = await self.invitations.get(org_id, invitation_id)
            if row is None:  # just inserted in this transaction
                raise RuntimeError("created invitation not readable")
            await self.session.commit()
            return row
        except IntegrityError as exc:
            await self.session.rollback()
            # Backstop only: the organization lock already serializes creations.
            if _ONE_PENDING_INDEX in str(exc.orig):
                raise InvitationPendingError(
                    "An invitation is already pending."
                ) from None
            raise
        except Exception:
            await self.session.rollback()
            raise

    async def list_pending_page(
        self,
        org_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[InvitationRow]:
        """Only after ``OrgAccess(owner)`` checked the caller."""
        return await self.invitations.list_pending_page(
            org_id, after=after, limit=limit
        )

    async def revoke(
        self, actor_id: uuid.UUID, org_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> None:
        now = _now()
        try:
            await self._lock_org(org_id)
            await self._require_locked_owner(actor_id, org_id)
            row = await self.invitations.get(org_id, invitation_id, lock=True)
            if row is None or row.status != "pending":
                raise InvitationNotFoundError("Invitation not found.")
            await self.invitations.set_status(
                org_id, invitation_id, status="revoked", now=now
            )
            audit.record(
                self.session,
                action="invitation.revoked",
                target_type="invitation",
                target_id=invitation_id,
                actor_user_id=actor_id,
                organization_id=org_id,
                metadata={"invitation_id": str(invitation_id), "role": row.role.value},
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    # ───────── invitee side ─────────
    async def list_mine(self, user_id: uuid.UUID) -> list[MyInvitationRow]:
        return await self.invitations.list_for_invitee(
            user_id, _now(), limit=MY_INVITATIONS_LIMIT
        )

    async def accept(
        self, user_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> AcceptedInvitation:
        now = _now()
        try:
            row = await self._lock_for_invitee(user_id, invitation_id, now)
            org_id = row.organization_id
            if await self.memberships.membership_row(org_id, user_id) is not None:
                raise AlreadyMemberError("You are already a member.")
            await self.memberships.create_membership(
                user_id=user_id, organization_id=org_id, role=row.role
            )
            if not await self.invitations.set_status(
                org_id,
                invitation_id,
                status="accepted",
                now=now,
                accepted_user_id=user_id,
            ):
                raise InvitationNotFoundError("Invitation not found.")
            audit.record(
                self.session,
                action="invitation.accepted",
                target_type="invitation",
                target_id=invitation_id,
                target_user_id=user_id,
                actor_user_id=user_id,
                organization_id=org_id,
                metadata={"invitation_id": str(invitation_id), "role": row.role.value},
            )
            await self.session.commit()
            return AcceptedInvitation(organization_id=org_id, role=row.role)
        except Exception:
            await self.session.rollback()
            raise

    async def decline(self, user_id: uuid.UUID, invitation_id: uuid.UUID) -> None:
        now = _now()
        try:
            row = await self._lock_for_invitee(user_id, invitation_id, now)
            org_id = row.organization_id
            if not await self.invitations.set_status(
                org_id, invitation_id, status="declined", now=now
            ):
                raise InvitationNotFoundError("Invitation not found.")
            audit.record(
                self.session,
                action="invitation.declined",
                target_type="invitation",
                target_id=invitation_id,
                target_user_id=user_id,
                actor_user_id=user_id,
                organization_id=org_id,
                metadata={"invitation_id": str(invitation_id), "role": row.role.value},
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    # ───────── helpers ─────────
    async def _lock_org(self, org_id: uuid.UUID) -> None:
        """First statement of every mutation. Includes the staff organization
        since Step 2.7 (U8): a staff owner invites to the staff team."""
        org = await self.orgs.get_organization_for_update(org_id)
        if org is None:
            raise OrganizationNotFoundError("Organization not found.")

    async def _require_locked_owner(
        self, actor_id: uuid.UUID, org_id: uuid.UUID
    ) -> None:
        actor = await self.memberships.membership_row(org_id, actor_id)
        if actor is None:
            raise ActorNotMemberError("Not a member of this organization.")
        if actor.role != MembershipType.owner:
            raise PermissionDeniedError("Only an owner can do this.")

    async def _lock_for_invitee(
        self, user_id: uuid.UUID, invitation_id: uuid.UUID, now: datetime
    ) -> InvitationRow:
        """Find (no lock) → lock the organization → lock and re-check the
        invitation. Any mismatch is the same ``InvitationNotFoundError``."""
        org_id = await self.invitations.find_for_invitee(invitation_id, user_id, now)
        if org_id is None:
            raise InvitationNotFoundError("Invitation not found.")
        org = await self.orgs.get_organization_for_update(org_id)
        if org is None:
            raise InvitationNotFoundError("Invitation not found.")
        row = await self.invitations.lock_for_invitee(
            org_id, invitation_id, user_id, now
        )
        if row is None:
            raise InvitationNotFoundError("Invitation not found.")
        return row
