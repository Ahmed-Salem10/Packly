import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    Users,
)
from packly.modules.identity.repository import (
    MemberListRow,
    MembershipRepository,
    MembershipRow,
    OrganizationRepository,
    SessionRepository,
    UserRepository,
)
from packly.modules.identity.schemas import (
    MemberRead,
    MemberRoleUpdate,
    MemberUser,
    MeMembership,
    MeOrganization,
    MeResponse,
    MeStaff,
    MeUser,
    OrganizationCreate,
    OrganizationDetail,
    OrganizationRead,
    OrganizationUpdate,
    OwnershipTransferCreate,
    OwnershipTransferResult,
    UserCreate,
)
from packly.modules.identity.utils.email import normalize_email

# Unique constraints on users that mean "this account already exists".
# Phase 4, Step 4.4: other modules guard organization edits (the
# verification lock on a factory organization's name). Called under the
# organization lock with (session, org, actor, changed fields); a guard
# raises to refuse and may return a callback run after the write.
ORG_UPDATE_GUARDS: list[
    Callable[
        [AsyncSession, Organizations, uuid.UUID, set[str]],
        Awaitable[Callable[[], Awaitable[None]] | None],
    ]
] = []

_USER_UNIQUE_CONFLICTS = {
    "ix_users_lower_email": "Email already registered.",
    "uq_users_email": "Email already registered.",
    "uq_users_phone": "Phone number already registered.",
    "uq_users_google_subject": "Google account already registered.",
}


# ───────────────────────── Exceptions ─────────────────────────
class IdentityError(Exception):
    """Base class for all identity-module errors."""


class UserAlreadyExistsError(IdentityError):
    pass


class UserNotFoundError(IdentityError):
    pass


class OrganizationNotFoundError(IdentityError):
    pass


class MembershipNotFoundError(IdentityError):
    pass


class PermissionDeniedError(IdentityError):
    pass


class LastOwnerError(IdentityError):
    """Raised when an action would leave an organization without an owner."""


class ActorNotMemberError(PermissionDeniedError):
    """The caller is not (or no longer) a member, found under the lock.

    A ``PermissionDeniedError`` so existing callers keep working; the API
    answers 404 ``not_found`` for it (Step 2.5 design 10.4)."""


class SelfTransferError(IdentityError):
    """An ownership transfer naming the caller as the target (design 8.4)."""


class AlreadyOwnerError(IdentityError):
    """``keep_owner`` transfer to a member who is already an owner."""


class OneOrganizationOnlyError(IdentityError):
    """A brand owner has one organization: the user would own a buyer
    organization together with another one."""


@dataclass(frozen=True)
class MemberPageEntry:
    """A member list entry plus its membership keyset (``id``, ``created_at``)
    for the page cursor; only ``member`` is ever serialized."""

    id: uuid.UUID
    created_at: datetime
    member: MemberRead


def _member_read(row: MemberListRow) -> MemberRead:
    return MemberRead(
        user=MemberUser(id=row.user_id, name=row.name, email=row.email),
        role=row.role,
        joined_at=row.created_at,
    )


# ───────────────────────── Service ─────────────────────────
class IdentityService:
    """Business rules for users, organizations, memberships and sessions.

    The service owns commits and rollbacks. Repositories only flush.
    Every write operation rolls back the current transaction if it fails.
    """

    SELF_SERVICE_ORG_TYPES: ClassVar[set[OrgType]] = {
        OrgType.buyer,
        OrgType.factory,
    }

    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserRepository(session)
        self.orgs = OrganizationRepository(session)
        self.memberships = MembershipRepository(session)
        self.sessions = SessionRepository(session)

    # ───────── Users ─────────
    async def register_user(
        self,
        data: UserCreate,
        *,
        email_verified: bool = False,
        password_hash: str | None = None,
        google_subject: str | None = None,
        organization: OrganizationCreate | None = None,
    ) -> Users:
        """Create a user, and optionally their first organization, together.

        ``email_verified`` only after an email OTP or Google proved it.
        """
        try:
            if await self.users.get_user_by_email(data.email):
                raise UserAlreadyExistsError("Email already registered.")

            if data.phone is not None and await self.users.get_user_by_phone(
                data.phone
            ):
                raise UserAlreadyExistsError("Phone number already registered.")

            user = await self.users.create_user(
                phone=data.phone,
                name=data.name,
                email=data.email,
                email_verified_at=datetime.now(UTC) if email_verified else None,
                password_hash=password_hash,
                google_subject=google_subject,
            )
            if organization is not None:
                await self._add_organization(user.id, organization)
            await self.session.commit()
            return user

        except IntegrityError as exc:
            await self.session.rollback()
            # A concurrent registration lost the race on a unique constraint.
            # Only the known user constraints mean "already exists"; anything
            # else is a different problem and is re-raised unchanged.
            error_text = str(exc.orig)
            for constraint, message in _USER_UNIQUE_CONFLICTS.items():
                if constraint in error_text:
                    raise UserAlreadyExistsError(message) from None
            raise
        except Exception:
            await self.session.rollback()
            raise

    async def credentials(self, email: str) -> tuple[uuid.UUID, str | None] | None:
        return await self.users.get_credentials(email)

    async def user_for_google(self, subject: str, email: str) -> uuid.UUID | None:
        """The account of a proven Google identity, linked on first use.

        None when no account uses the address. An account already linked to
        another Google id, or never verified, is refused.
        """
        try:
            user = await self.users.get_user_by_google_subject(subject)
            if user is not None:
                return user.id
            user = await self.users.get_user_by_email(email)
            if user is None:
                return None
            user_id = user.id
            if user.email_verified_at is None or not await self.users.link_google(
                user_id, subject
            ):
                raise PermissionDeniedError("This account cannot be linked.")
            await self.session.commit()
            return user_id
        except Exception:
            await self.session.rollback()
            raise

    async def get_user(self, user_id: uuid.UUID) -> Users:
        return await self._require_user(user_id)

    async def get_user_by_email(self, email: str) -> Users | None:
        return await self.users.get_user_by_email(normalize_email(email))

    # ───────── Organizations ─────────
    async def create_organization(
        self,
        creator_id: uuid.UUID,
        data: OrganizationCreate,
    ) -> Organizations:
        try:
            await self._require_user(creator_id)
            await self._require_one_organization(creator_id, OrgType(data.type))
            org = await self._add_organization(creator_id, data)
            await self.session.commit()
            return org

        except IntegrityError:
            await self.session.rollback()
            # Preserve the real DB error until the actual constraint name is known.
            raise
        except Exception:
            await self.session.rollback()
            raise

    async def _add_organization(
        self, creator_id: uuid.UUID, data: OrganizationCreate
    ) -> Organizations:
        """The organization, its owner and the audit event; no commit."""
        # The schema already refuses other types; checked again here.
        if data.type not in self.SELF_SERVICE_ORG_TYPES:
            raise PermissionDeniedError(
                "This organization type cannot be created here."
            )
        org = await self.orgs.create_organization(
            name=data.name,
            org_type=data.type,
            address=data.address,
        )
        await self.memberships.create_membership(
            user_id=creator_id,
            organization_id=org.id,
            role=MembershipType.owner,
        )
        audit.record(
            self.session,
            action="organization.created",
            target_type="organization",
            target_id=org.id,
            actor_user_id=creator_id,
            organization_id=org.id,
            metadata={"type": OrgType(data.type).value},
        )
        return org

    async def get_organization(self, org_id: uuid.UUID) -> Organizations:
        return await self._require_org(org_id)

    async def organization_detail(
        self, org_id: uuid.UUID, role: MembershipType
    ) -> OrganizationDetail:
        """For a caller whose membership ``OrgAccess`` already checked."""
        org = await self._require_org(org_id)
        return OrganizationDetail(
            organization=OrganizationRead.model_validate(org),
            role=role,
            member_count=await self.memberships.count_members(org_id),
        )

    async def update_organization(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        data: OrganizationUpdate,
    ) -> OrganizationDetail:
        """Owner-only edit of name and address, audited in the same transaction.

        The organization row is locked and the actor's role re-read under the
        lock, so a concurrent demotion (Step 2.5 locks the same row) is either
        seen here or applied after this edit. Only fields whose value actually
        changes are written and named in the audit event; no change, no event.
        """
        try:
            org = await self._require_org_for_update(org_id)
            membership = await self.memberships.get_membership(actor_id, org_id)
            if membership is None or org.type == OrgType.staff:
                raise OrganizationNotFoundError("Organization not found.")
            if membership.role != MembershipType.owner:
                raise PermissionDeniedError("Only an owner can do this.")

            requested = data.model_dump(include=data.model_fields_set)
            changes = {
                field: value
                for field, value in requested.items()
                if getattr(org, field) != value
            }
            after = []
            if changes:
                for guard in ORG_UPDATE_GUARDS:
                    callback = await guard(self.session, org, actor_id, set(changes))
                    if callback is not None:
                        after.append(callback)
            if changes:
                await self.orgs.update_organization(org_id, **changes)
                for callback in after:
                    await callback()
                audit.record(
                    self.session,
                    action="organization.updated",
                    target_type="organization",
                    target_id=org_id,
                    actor_user_id=actor_id,
                    organization_id=org_id,
                    metadata={"fields": sorted(changes)},
                )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return await self.organization_detail(org_id, MembershipType.owner)

    async def list_member_organizations(
        self,
        user_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[tuple[Organizations, Memberships]]:
        return await self.orgs.list_member_organizations(
            user_id, after=after, limit=limit
        )

    async def get_user_organizations(
        self,
        user_id: uuid.UUID,
    ) -> list[tuple[Organizations, MembershipType]]:
        await self._require_user(user_id)
        return await self.orgs.get_user_organizations(user_id)

    async def change_member_role(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        target_user_id: uuid.UUID,
        data: MemberRoleUpdate,
    ) -> MemberRead:
        """Owner-only role change (design 8.2), one transaction.

        Lock the organization first, re-read the actor under the lock, then
        the target. The current role is a no-op: no write, no event (U5).
        """
        try:
            org_type = await self._lock_member_org(org_id)
            await self._require_locked_owner(actor_id, org_id)
            target = await self._require_target(org_id, target_user_id)
            new_role = MembershipType(data.role)

            if target.role != new_role:
                if new_role == MembershipType.owner:
                    await self._require_one_organization(
                        target_user_id, org_type, except_org=org_id
                    )
                if target.role == MembershipType.owner:
                    await self._ensure_not_last_owner(org_id)
                await self._set_role(org_id, target_user_id, new_role)
                audit.record(
                    self.session,
                    action="membership.role_changed",
                    target_type="user",
                    target_id=target_user_id,
                    target_user_id=target_user_id,
                    actor_user_id=actor_id,
                    organization_id=org_id,
                    metadata={
                        "from_role": target.role.value,
                        "to_role": new_role.value,
                    },
                )
            result = await self._member_read(org_id, target_user_id)
            await self.session.commit()
            return result

        except Exception:
            await self.session.rollback()
            raise

    async def remove_member(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        target_user_id: uuid.UUID,
    ) -> None:
        """Owners remove anyone; any member removes themselves (leave).

        Design 8.3: lock, re-read the actor, check the owner rule for someone
        else BEFORE looking the target up (a non-owner learns nothing about
        other ids), then the last-owner rule.
        """
        try:
            await self._lock_member_org(org_id)
            actor = await self._require_locked_actor(actor_id, org_id)
            leaving = actor_id == target_user_id

            if leaving:
                target = actor
            else:
                if actor.role != MembershipType.owner:
                    raise PermissionDeniedError("Only an owner can do this.")
                target = await self._require_target(org_id, target_user_id)

            if target.role == MembershipType.owner:
                await self._ensure_not_last_owner(org_id)

            if not await self.memberships.delete_member(org_id, target_user_id):
                raise MembershipNotFoundError(
                    "User is not a member of this organization."
                )
            audit.record(
                self.session,
                action="membership.left" if leaving else "membership.removed",
                target_type="user",
                target_id=target_user_id,
                target_user_id=target_user_id,
                actor_user_id=actor_id,
                organization_id=org_id,
                metadata={"role": target.role.value},
            )
            await self.session.commit()

        except Exception:
            await self.session.rollback()
            raise

    async def transfer_ownership(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        data: OwnershipTransferCreate,
    ) -> OwnershipTransferResult:
        """Design 8.4 (plan Part B 1.4), one transaction, one audit event.

        The target is promoted before the caller's new role is applied, so the
        last-owner rule always holds. A co-owner target with ``keep_owner`` is
        ``already_owner``; with ``member`` / ``viewer`` the caller steps down.
        The caller as target is always refused (``self_transfer``).
        """
        target_user_id = data.target_user_id
        try:
            org_type = await self._lock_member_org(org_id)
            await self._require_locked_owner(actor_id, org_id)
            if target_user_id == actor_id:
                raise SelfTransferError("You cannot transfer ownership to yourself.")
            target = await self._require_target(org_id, target_user_id)
            keep = data.previous_owner == "keep_owner"
            if target.role == MembershipType.owner and keep:
                raise AlreadyOwnerError("This member is already an owner.")

            if target.role != MembershipType.owner:
                await self._require_one_organization(
                    target_user_id, org_type, except_org=org_id
                )
                await self._set_role(org_id, target_user_id, MembershipType.owner)
            caller_role = (
                MembershipType.owner if keep else MembershipType(data.previous_owner)
            )
            if not keep:
                await self._set_role(org_id, actor_id, caller_role)
            # Unreachable by construction (the target is an owner); defensive.
            if await self.memberships.count_owners(org_id) < 1:
                raise LastOwnerError("An organization must keep at least one owner.")

            audit.record(
                self.session,
                action="ownership.transferred",
                target_type="user",
                target_id=target_user_id,
                target_user_id=target_user_id,
                actor_user_id=actor_id,
                organization_id=org_id,
                metadata={"previous_owner_role": caller_role.value},
            )
            if target.role != MembershipType.owner:  # Step 3.5: a new owner
                from packly.modules.notifications.producers import (
                    on_ownership_transferred,
                )

                await on_ownership_transferred(
                    self.session, org_id=org_id, user_id=target_user_id
                )
            result = OwnershipTransferResult(
                target=await self._member_read(org_id, target_user_id),
                previous_owner=await self._member_read(org_id, actor_id),
            )
            await self.session.commit()
            return result

        except Exception:
            await self.session.rollback()
            raise

    async def list_members_page(
        self,
        org_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[MemberPageEntry]:
        """Only after ``OrgAccess(viewer)`` checked the caller (design 8.1)."""
        rows = await self.memberships.list_members_page(
            org_id, after=after, limit=limit
        )
        return [
            MemberPageEntry(
                id=row.id, created_at=row.created_at, member=_member_read(row)
            )
            for row in rows
        ]

    async def list_members(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> list[Memberships]:
        await self._require_org(org_id)

        if await self.memberships.get_membership(actor_id, org_id) is None:
            raise PermissionDeniedError("Only members can view the member list.")

        return await self.memberships.get_organization_memberships(org_id)

    # ───────── Internal helpers ─────────
    async def _require_user(self, user_id: uuid.UUID) -> Users:
        user = await self.users.get_user_by_id(user_id)
        if user is None:
            raise UserNotFoundError("User not found.")
        return user

    async def _require_org(self, org_id: uuid.UUID) -> Organizations:
        org = await self.orgs.get_organization_by_id(org_id)
        if org is None:
            raise OrganizationNotFoundError("Organization not found.")
        return org

    async def _require_org_for_update(self, org_id: uuid.UUID) -> Organizations:
        org = await self.orgs.get_organization_for_update(org_id)
        if org is None:
            raise OrganizationNotFoundError("Organization not found.")
        return org

    async def _require_owner(
        self,
        user_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> None:
        membership = await self.memberships.get_membership(user_id, org_id)
        if membership is None or membership.role != MembershipType.owner:
            raise PermissionDeniedError("Only an owner can do this.")

    # Step 2.5 locked-path helpers: column reads only (design 10.2, 10.5).
    async def _lock_member_org(self, org_id: uuid.UUID) -> OrgType:
        """First statement of every member mutation: the organization lock.
        Since Step 2.7 (U8) this includes the staff organization: the router
        admits only its members, and the same rules apply (plan 1.3)."""
        return OrgType((await self._require_org_for_update(org_id)).type)

    async def _require_one_organization(
        self,
        user_id: uuid.UUID,
        org_type: OrgType,
        *,
        except_org: uuid.UUID | None = None,
    ) -> None:
        """Before a user becomes owner of an ``org_type`` organization: a brand
        owner has that one organization only, so nobody can run made-up ones.

        Owning several factories stays possible (each is verified by staff),
        and being invited as a member or viewer is not ownership. Users who
        already owned more before this rule keep them. The user row is locked
        so two requests at once cannot both pass; organization locks, where
        there are any, are always taken before it.
        """
        if org_type not in self.SELF_SERVICE_ORG_TYPES:
            return
        try:
            await self.sessions.lock_user(user_id, share=False)
        except LookupError:
            raise UserNotFoundError("User not found.") from None
        owned = await self.memberships.owned_types(user_id, except_org=except_org)
        owned &= self.SELF_SERVICE_ORG_TYPES
        if OrgType.buyer in owned or (org_type == OrgType.buyer and owned):
            raise OneOrganizationOnlyError("A brand owner has one organization only.")

    async def _require_locked_actor(
        self, actor_id: uuid.UUID, org_id: uuid.UUID
    ) -> MembershipRow:
        actor = await self.memberships.membership_row(org_id, actor_id)
        if actor is None:
            raise ActorNotMemberError("Not a member of this organization.")
        return actor

    async def _require_locked_owner(
        self, actor_id: uuid.UUID, org_id: uuid.UUID
    ) -> MembershipRow:
        actor = await self._require_locked_actor(actor_id, org_id)
        if actor.role != MembershipType.owner:
            raise PermissionDeniedError("Only an owner can do this.")
        return actor

    async def _require_target(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> MembershipRow:
        target = await self.memberships.membership_row(org_id, user_id)
        if target is None:
            raise MembershipNotFoundError("User is not a member of this organization.")
        return target

    async def _set_role(
        self, org_id: uuid.UUID, user_id: uuid.UUID, role: MembershipType
    ) -> None:
        if not await self.memberships.set_role(org_id, user_id, role):
            raise MembershipNotFoundError("User is not a member of this organization.")

    async def _member_read(self, org_id: uuid.UUID, user_id: uuid.UUID) -> MemberRead:
        row = await self.memberships.member_list_row(org_id, user_id)
        if row is None:
            raise MembershipNotFoundError("User is not a member of this organization.")
        return _member_read(row)

    async def _ensure_not_last_owner(self, org_id: uuid.UUID) -> None:
        if await self.memberships.count_owners(org_id) <= 1:
            raise LastOwnerError(
                "An organization must keep at least one owner. "
                "Promote another member first."
            )

    async def change_email(self, user_id: uuid.UUID, new_email: str) -> None:
        """Change the address and end every session, in one transaction.

        Lock order users then sessions (design 9.2): the user row is locked
        FOR UPDATE first, the account becomes unverified (fail-closed: it can
        no longer sign in or refresh) and all live sessions are revoked.
        """
        now = datetime.now(UTC)
        try:
            try:
                await self.sessions.lock_user(user_id, share=False)
            except LookupError:
                raise UserNotFoundError("User not found.") from None
            await self.users.set_email_unverified(user_id, new_email)
            await self.sessions.revoke_all_for_user(user_id, "email_changed", now)
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            error_text = str(exc.orig)
            if "ix_users_lower_email" in error_text or "uq_users_email" in error_text:
                raise UserAlreadyExistsError("Email already registered.") from None
            raise
        except Exception:
            await self.session.rollback()
            raise

    async def me(self, user_id: uuid.UUID) -> MeResponse:
        """``/v1/me`` built only from the database (design 5.5)."""
        user = await self._require_user(user_id)
        memberships: list[MeMembership] = []
        staff: MeStaff | None = None
        for row in await self.memberships.list_for_me(user_id):
            org_type = OrgType(row.type)
            role = MembershipType(row.role)
            if org_type == OrgType.staff:
                if staff is None:
                    staff = MeStaff(role=role, organization_id=row.id)
                continue
            memberships.append(
                MeMembership(
                    organization=MeOrganization(
                        id=row.id,
                        name=row.name,
                        type=org_type,
                        verified=row.verified,
                        logo_file_id=row.logo_file_id,
                    ),
                    role=role,
                )
            )
        return MeResponse(
            user=MeUser(id=user.id, name=user.name, email=user.email, phone=user.phone),
            memberships=memberships,
            staff=staff,
        )
