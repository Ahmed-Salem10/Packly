import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import ClassVar, Literal

from sqlalchemy import and_, delete, func, insert, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from packly.core.audit import AuditEvents
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    OrganizationInvitations,
    Organizations,
    OrgType,
    RefreshTokens,
    Sessions,
    Users,
)
from packly.modules.identity.utils.email import normalize_email


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_user(
        self,
        phone: str | None,
        name: str,
        email: str,
        email_verified_at: datetime | None = None,
        password_hash: str | None = None,
        google_subject: str | None = None,
    ) -> Users:
        new_user = Users(
            phone=phone,
            name=name,
            email=normalize_email(email),
            email_verified_at=email_verified_at,
            password_hash=password_hash,
            google_subject=google_subject,
        )
        self.session.add(new_user)
        await self.session.flush()
        return new_user

    async def get_user_by_phone(self, phone: str) -> Users | None:
        result = await self.session.execute(select(Users).where(Users.phone == phone))
        return result.scalar_one_or_none()

    async def get_user_by_id(self, user_id: uuid.UUID) -> Users | None:
        result = await self.session.execute(select(Users).where(Users.id == user_id))
        return result.scalar_one_or_none()

    async def get_user_by_email(self, email: str) -> Users | None:
        """Case-insensitive lookup (uses ix_users_lower_email)."""
        result = await self.session.execute(
            select(Users).where(func.lower(Users.email) == normalize_email(email))
        )
        return result.scalar_one_or_none()

    async def get_credentials(self, email: str) -> tuple[uuid.UUID, str | None] | None:
        """The account id and password hash for a sign-in attempt."""
        row = (
            await self.session.execute(
                select(Users.id, Users.password_hash).where(
                    func.lower(Users.email) == normalize_email(email)
                )
            )
        ).one_or_none()
        return None if row is None else (row.id, row.password_hash)

    async def get_user_by_google_subject(self, subject: str) -> Users | None:
        result = await self.session.execute(
            select(Users).where(Users.google_subject == subject)
        )
        return result.scalar_one_or_none()

    async def link_google(self, user_id: uuid.UUID, subject: str) -> bool:
        """Link once; False when the account already has another Google id."""
        result = await self.session.execute(
            update(Users)
            .where(Users.id == user_id, Users.google_subject.is_(None))
            .values(google_subject=subject)
            .returning(Users.id)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none() is not None

    async def update_user(
        self,
        user_id: uuid.UUID,
        **kwargs,
    ) -> Users | None:
        # Email changes go only through IdentityService.change_email, which
        # revokes every session in the same transaction (D23).
        allowed_fields = {"name", "phone"}
        invalid = set(kwargs) - allowed_fields
        if invalid:
            raise ValueError(f"Fields cannot be updated: {sorted(invalid)}")

        if kwargs:
            await self.session.execute(
                update(Users).where(Users.id == user_id).values(**kwargs)
            )
            await self.session.flush()

        return await self.get_user_by_id(user_id)

    async def set_email_unverified(self, user_id: uuid.UUID, email: str) -> None:
        """New, unproven address: the account becomes unverified (fail-closed).

        Only for ``IdentityService.change_email``, which holds the user row
        lock and revokes all sessions in the same transaction.
        """
        await self.session.execute(
            update(Users)
            .where(Users.id == user_id)
            .values(email=normalize_email(email), email_verified_at=None)
            .execution_options(synchronize_session=False)
        )

    async def delete_user(self, user_id: uuid.UUID) -> None:
        await self.session.execute(delete(Users).where(Users.id == user_id))
        await self.session.flush()


class OrganizationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_organization(
        self,
        name: str,
        org_type: OrgType,
        address: str | None,
    ) -> Organizations:
        new_org = Organizations(
            name=name,
            type=org_type,
            address=address,
        )
        self.session.add(new_org)
        await self.session.flush()
        return new_org

    async def get_organization_by_id(
        self,
        org_id: uuid.UUID,
    ) -> Organizations | None:
        result = await self.session.execute(
            select(Organizations).where(Organizations.id == org_id)
        )
        return result.scalar_one_or_none()

    async def get_organization_for_update(
        self,
        org_id: uuid.UUID,
    ) -> Organizations | None:
        """Lock the organization row until the current transaction completes."""
        result = await self.session.execute(
            select(Organizations).where(Organizations.id == org_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def get_user_organizations(
        self,
        user_id: uuid.UUID,
    ) -> list[tuple[Organizations, MembershipType]]:
        result = await self.session.execute(
            select(Organizations, Memberships.role)
            .join(
                Memberships,
                Memberships.organization_id == Organizations.id,
            )
            .where(Memberships.user_id == user_id)
        )
        return [
            (organization, MembershipType(role)) for organization, role in result.all()
        ]

    async def list_member_organizations(
        self,
        user_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[tuple[Organizations, Memberships]]:
        """Buyer and factory organizations the user belongs to (exception in
        plan 1.7: scoped by ``user_id``). Oldest membership first; keyset on
        the membership's ``(created_at, id)``. Never the staff organization."""
        query = (
            select(Organizations, Memberships)
            .join(Memberships, Memberships.organization_id == Organizations.id)
            .where(
                Memberships.user_id == user_id,
                Organizations.type != OrgType.staff,
            )
        )
        if after is not None:
            created_at, membership_id = after
            query = query.where(
                or_(
                    Memberships.created_at > created_at,
                    and_(
                        Memberships.created_at == created_at,
                        Memberships.id > membership_id,
                    ),
                )
            )
        result = await self.session.execute(
            query.order_by(Memberships.created_at, Memberships.id).limit(limit)
        )
        return [(org, membership) for org, membership in result.all()]

    async def update_organization(
        self,
        org_id: uuid.UUID,
        **kwargs,
    ) -> Organizations | None:
        allowed_fields = {"name", "address", "verified"}
        invalid = set(kwargs) - allowed_fields
        if invalid:
            raise ValueError(f"Fields cannot be updated: {sorted(invalid)}")

        if kwargs:
            await self.session.execute(
                update(Organizations).where(Organizations.id == org_id).values(**kwargs)
            )
            await self.session.flush()

        return await self.get_organization_by_id(org_id)

    async def delete_organization(self, org_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(Organizations).where(Organizations.id == org_id)
        )
        await self.session.flush()


class MembershipRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_membership(
        self,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
        role: MembershipType,
    ) -> Memberships:
        membership = Memberships(
            user_id=user_id,
            organization_id=organization_id,
            role=role,
        )
        self.session.add(membership)
        await self.session.flush()
        return membership

    async def get_membership(
        self,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> Memberships | None:
        result = await self.session.execute(
            select(Memberships).where(
                Memberships.user_id == user_id,
                Memberships.organization_id == organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_user_memberships(
        self,
        user_id: uuid.UUID,
    ) -> list[Memberships]:
        result = await self.session.execute(
            select(Memberships).where(Memberships.user_id == user_id)
        )
        return list(result.scalars().all())

    async def get_organization_memberships(
        self,
        organization_id: uuid.UUID,
    ) -> list[Memberships]:
        result = await self.session.execute(
            select(Memberships).where(Memberships.organization_id == organization_id)
        )
        return list(result.scalars().all())

    async def delete_membership(
        self,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> None:
        await self.session.execute(
            delete(Memberships).where(
                Memberships.user_id == user_id,
                Memberships.organization_id == organization_id,
            )
        )
        await self.session.flush()

    async def count_members(self, organization_id: uuid.UUID) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Memberships)
            .where(Memberships.organization_id == organization_id)
        )
        return result.scalar_one()

    async def count_owners(self, organization_id: uuid.UUID) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Memberships)
            .where(
                Memberships.organization_id == organization_id,
                Memberships.role == MembershipType.owner,
            )
        )
        return result.scalar_one()

    async def owned_types(
        self, user_id: uuid.UUID, *, except_org: uuid.UUID | None = None
    ) -> set[OrgType]:
        """Types of the organizations this user owns, other than ``except_org``."""
        query = (
            select(Organizations.type)
            .join(Memberships, Memberships.organization_id == Organizations.id)
            .where(
                Memberships.user_id == user_id,
                Memberships.role == MembershipType.owner,
            )
        )
        if except_org is not None:
            query = query.where(Organizations.id != except_org)
        return {OrgType(t) for t in await self.session.scalars(query)}

    async def user_is_platform_staff(self, user_id: uuid.UUID) -> bool:
        result = await self.session.execute(
            select(Memberships.user_id)
            .join(
                Organizations,
                Organizations.id == Memberships.organization_id,
            )
            .where(
                Memberships.user_id == user_id,
                Organizations.type == OrgType.staff,
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    _UPDATABLE_FIELDS: ClassVar[set[str]] = {"role"}

    async def list_for_me(self, user_id: uuid.UUID) -> list:
        """Memberships with their organizations, for ``/v1/me`` (design 5.10).

        Column-level rows ordered by membership creation time, then
        organization id. Staff organizations included; the caller splits them.
        """
        result = await self.session.execute(
            select(
                Organizations.id,
                Organizations.name,
                Organizations.type,
                Organizations.verified,
                Organizations.logo_file_id,
                Memberships.role,
            )
            .join(Organizations, Organizations.id == Memberships.organization_id)
            .where(Memberships.user_id == user_id)
            .order_by(Memberships.created_at, Organizations.id)
        )
        return list(result.all())

    # ───── Step 2.5: column reads and Core writes, always scoped by org_id ─────
    async def list_members_page(
        self,
        org_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list["MemberListRow"]:
        """Members of one organization with their user columns (never the
        phone), oldest membership first; keyset on ``(created_at, id)``. The
        caller passes ``limit + 1`` to learn whether more remain."""
        query = (
            select(
                Memberships.id,
                Memberships.created_at,
                Memberships.role,
                Users.id.label("user_id"),
                Users.name,
                Users.email,
            )
            .join(Users, Users.id == Memberships.user_id)
            .where(Memberships.organization_id == org_id)
        )
        if after is not None:
            created_at, membership_id = after
            query = query.where(
                or_(
                    Memberships.created_at > created_at,
                    and_(
                        Memberships.created_at == created_at,
                        Memberships.id > membership_id,
                    ),
                )
            )
        result = await self.session.execute(
            query.order_by(Memberships.created_at, Memberships.id).limit(limit)
        )
        return [_member_list_row(row) for row in result.all()]

    async def member_list_row(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> "MemberListRow | None":
        """One member with user columns (for responses after a change)."""
        result = await self.session.execute(
            select(
                Memberships.id,
                Memberships.created_at,
                Memberships.role,
                Users.id.label("user_id"),
                Users.name,
                Users.email,
            )
            .join(Users, Users.id == Memberships.user_id)
            .where(
                Memberships.organization_id == org_id,
                Memberships.user_id == user_id,
            )
        )
        row = result.one_or_none()
        return _member_list_row(row) if row is not None else None

    async def membership_row(
        self, org_id: uuid.UUID, user_id: uuid.UUID
    ) -> "MembershipRow | None":
        """Column read (never an entity, so the identity map cannot serve a
        stale role on the locked paths, design 10.5)."""
        result = await self.session.execute(
            select(
                Memberships.id,
                Memberships.user_id,
                Memberships.role,
                Memberships.created_at,
            ).where(
                Memberships.organization_id == org_id,
                Memberships.user_id == user_id,
            )
        )
        row = result.one_or_none()
        if row is None:
            return None
        return MembershipRow(
            id=row.id,
            user_id=row.user_id,
            role=MembershipType(row.role),
            created_at=row.created_at,
        )

    async def set_role(
        self, org_id: uuid.UUID, user_id: uuid.UUID, role: MembershipType
    ) -> bool:
        """Core UPDATE … RETURNING. True when exactly one row changed (the
        ``(user_id, organization_id)`` uniqueness allows at most one)."""
        result = await self.session.execute(
            update(Memberships)
            .where(
                Memberships.organization_id == org_id,
                Memberships.user_id == user_id,
            )
            .values(role=role)
            .returning(Memberships.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.all()) == 1

    async def delete_member(self, org_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Core DELETE … RETURNING. True when exactly one row was deleted."""
        result = await self.session.execute(
            delete(Memberships)
            .where(
                Memberships.organization_id == org_id,
                Memberships.user_id == user_id,
            )
            .returning(Memberships.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.all()) == 1

    async def update_membership(
        self,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
        **kwargs,
    ) -> Memberships | None:
        invalid = set(kwargs) - self._UPDATABLE_FIELDS
        if invalid:
            raise ValueError(f"Fields cannot be updated: {sorted(invalid)}")

        if kwargs:
            await self.session.execute(
                update(Memberships)
                .where(
                    Memberships.user_id == user_id,
                    Memberships.organization_id == organization_id,
                )
                .values(**kwargs)
            )
            await self.session.flush()

        return await self.get_membership(user_id, organization_id)


@dataclass(frozen=True)
class MembershipRow:
    id: uuid.UUID
    user_id: uuid.UUID
    role: MembershipType
    created_at: datetime


@dataclass(frozen=True)
class MemberListRow:
    """A member with the user columns the member list may show (no phone).

    ``id`` and ``created_at`` are the membership's, so ``encode_cursor`` can
    build the keyset cursor from the row directly."""

    id: uuid.UUID
    created_at: datetime
    role: MembershipType
    user_id: uuid.UUID
    name: str
    email: str

    @property
    def membership_id(self) -> uuid.UUID:
        return self.id


def _member_list_row(row) -> MemberListRow:
    return MemberListRow(
        id=row.id,
        created_at=row.created_at,
        role=MembershipType(row.role),
        user_id=row.user_id,
        name=row.name,
        email=row.email,
    )


@dataclass(frozen=True)
class TokenRef:
    id: uuid.UUID
    session_id: uuid.UUID


@dataclass(frozen=True)
class LockedSession:
    id: uuid.UUID
    user_id: uuid.UUID
    expires_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class LockedToken:
    used_at: datetime | None
    expires_at: datetime


@dataclass(frozen=True)
class Successor:
    id: uuid.UUID
    token_hash: str
    expires_at: datetime
    used_at: datetime | None
    recovery_ciphertext: bytes | None
    recovery_nonce: bytes | None
    recovery_expires_at: datetime | None
    recovery_version: int | None


_CLEAR_RECOVERY = {
    "recovery_ciphertext": None,
    "recovery_nonce": None,
    "recovery_expires_at": None,
    "recovery_version": None,
}


class SessionRepository:
    """Sessions and refresh tokens (design 9.2).

    Rules: column-level reads only (never ORM entities, so the identity map
    can never serve a stale row), Core writes with ``synchronize_session=False``
    and ``RETURNING`` where the row count decides an outcome. Locks are taken
    in the global order users, sessions, refresh_tokens (parent before child).
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def transaction_isolation(self) -> str:
        result = await self.session.execute(text("SHOW transaction_isolation"))
        return str(result.scalar_one())

    # ───── users (locks first in the global order) ─────
    async def lock_user(self, user_id: uuid.UUID, *, share: bool) -> datetime | None:
        """Lock the user row (FOR SHARE or FOR UPDATE).

        Returns ``email_verified_at``; raises ``LookupError`` if the user does
        not exist.
        """
        stmt = select(Users.id, Users.email_verified_at).where(Users.id == user_id)
        stmt = stmt.with_for_update(read=share)
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            raise LookupError("user not found")
        return row.email_verified_at

    async def password_hash(self, user_id: uuid.UUID) -> str | None:
        """Read under the caller's lock on the user row."""
        result = await self.session.execute(
            select(Users.password_hash).where(Users.id == user_id)
        )
        return result.scalar_one_or_none()

    async def set_password_hash(self, user_id: uuid.UUID, value: str) -> None:
        await self.session.execute(
            update(Users)
            .where(Users.id == user_id)
            .values(password_hash=value)
            .execution_options(synchronize_session=False)
        )

    async def user_verified_at(self, user_id: uuid.UUID) -> datetime | None:
        """Plain read, no lock (refresh must not wait on ``users``)."""
        result = await self.session.execute(
            select(Users.email_verified_at).where(Users.id == user_id)
        )
        return result.scalar_one_or_none()

    # ───── creation ─────
    async def create_session(
        self, user_id: uuid.UUID, expires_at: datetime, now: datetime
    ) -> uuid.UUID:
        session_id = uuid.uuid4()
        await self.session.execute(
            insert(Sessions).values(
                id=session_id,
                user_id=user_id,
                expires_at=expires_at,
                last_refreshed_at=now,
            )
        )
        return session_id

    async def create_token(
        self,
        *,
        token_id: uuid.UUID,
        session_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
        parent_id: uuid.UUID | None = None,
        recovery_ciphertext: bytes | None = None,
        recovery_nonce: bytes | None = None,
        recovery_expires_at: datetime | None = None,
        recovery_version: int | None = None,
    ) -> None:
        await self.session.execute(
            insert(RefreshTokens).values(
                id=token_id,
                session_id=session_id,
                parent_id=parent_id,
                token_hash=token_hash,
                expires_at=expires_at,
                recovery_ciphertext=recovery_ciphertext,
                recovery_nonce=recovery_nonce,
                recovery_expires_at=recovery_expires_at,
                recovery_version=recovery_version,
            )
        )

    # ───── rotation reads ─────
    async def find_token(self, token_hash: str) -> TokenRef | None:
        row = (
            await self.session.execute(
                select(RefreshTokens.id, RefreshTokens.session_id).where(
                    RefreshTokens.token_hash == token_hash
                )
            )
        ).one_or_none()
        return None if row is None else TokenRef(row.id, row.session_id)

    async def lock_session(self, session_id: uuid.UUID) -> LockedSession | None:
        row = (
            await self.session.execute(
                select(
                    Sessions.id,
                    Sessions.user_id,
                    Sessions.expires_at,
                    Sessions.revoked_at,
                )
                .where(Sessions.id == session_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            return None
        return LockedSession(row.id, row.user_id, row.expires_at, row.revoked_at)

    async def lock_token(self, token_id: uuid.UUID) -> LockedToken | None:
        row = (
            await self.session.execute(
                select(RefreshTokens.used_at, RefreshTokens.expires_at)
                .where(RefreshTokens.id == token_id)
                .with_for_update()
            )
        ).one_or_none()
        return None if row is None else LockedToken(row.used_at, row.expires_at)

    async def lock_successor(self, parent_id: uuid.UUID) -> Successor | None:
        row = (
            await self.session.execute(
                select(
                    RefreshTokens.id,
                    RefreshTokens.token_hash,
                    RefreshTokens.expires_at,
                    RefreshTokens.used_at,
                    RefreshTokens.recovery_ciphertext,
                    RefreshTokens.recovery_nonce,
                    RefreshTokens.recovery_expires_at,
                    RefreshTokens.recovery_version,
                )
                .where(RefreshTokens.parent_id == parent_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            return None
        return Successor(
            id=row.id,
            token_hash=row.token_hash,
            expires_at=row.expires_at,
            used_at=row.used_at,
            recovery_ciphertext=row.recovery_ciphertext,
            recovery_nonce=row.recovery_nonce,
            recovery_expires_at=row.recovery_expires_at,
            recovery_version=row.recovery_version,
        )

    # ───── rotation writes ─────
    async def clear_expired_recovery(
        self, session_id: uuid.UUID, now: datetime
    ) -> None:
        await self.session.execute(
            update(RefreshTokens)
            .where(
                RefreshTokens.session_id == session_id,
                RefreshTokens.recovery_expires_at <= now,
            )
            .values(**_CLEAR_RECOVERY)
            .execution_options(synchronize_session=False)
        )

    async def mark_used(self, token_id: uuid.UUID, now: datetime) -> bool:
        """``used_at`` is set only if still NULL; also ends the token's recovery."""
        result = await self.session.execute(
            update(RefreshTokens)
            .where(RefreshTokens.id == token_id, RefreshTokens.used_at.is_(None))
            .values(used_at=now, **_CLEAR_RECOVERY)
            .returning(RefreshTokens.id)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none() is not None

    async def touch_session(self, session_id: uuid.UUID, now: datetime) -> None:
        await self.session.execute(
            update(Sessions)
            .where(Sessions.id == session_id)
            .values(last_refreshed_at=now)
            .execution_options(synchronize_session=False)
        )

    # ───── revocation ─────
    async def _clear_recovery_of(self, session_filter) -> None:
        await self.session.execute(
            update(RefreshTokens)
            .where(
                RefreshTokens.session_id.in_(session_filter),
                RefreshTokens.recovery_ciphertext.is_not(None),
            )
            .values(**_CLEAR_RECOVERY)
            .execution_options(synchronize_session=False)
        )

    async def revoke_session(
        self, session_id: uuid.UUID, reason: str, now: datetime
    ) -> bool:
        """Revoke one live session and erase its recovery data. Idempotent."""
        result = await self.session.execute(
            update(Sessions)
            .where(Sessions.id == session_id, Sessions.revoked_at.is_(None))
            .values(revoked_at=now, revoke_reason=reason)
            .returning(Sessions.id)
            .execution_options(synchronize_session=False)
        )
        revoked = result.scalar_one_or_none() is not None
        await self._clear_recovery_of(
            select(Sessions.id).where(Sessions.id == session_id)
        )
        return revoked

    async def revoke_all_for_user(
        self, user_id: uuid.UUID, reason: str, now: datetime
    ) -> list[uuid.UUID]:
        """Revoke every live session of the user.

        The caller must hold the user row ``FOR UPDATE`` (design 9.2 rule 4).
        """
        result = await self.session.execute(
            update(Sessions)
            .where(Sessions.user_id == user_id, Sessions.revoked_at.is_(None))
            .values(revoked_at=now, revoke_reason=reason)
            .returning(Sessions.id)
            .execution_options(synchronize_session=False)
        )
        revoked = list(result.scalars().all())
        await self._clear_recovery_of(
            select(Sessions.id).where(Sessions.user_id == user_id)
        )
        return revoked

    # ───── maintenance (design 14.4) ─────
    async def delete_ended_sessions(self, before: datetime) -> int:
        """Delete sessions revoked or expired before ``before`` (tokens cascade)."""
        result = await self.session.execute(
            delete(Sessions)
            .where(
                (Sessions.revoked_at < before)
                | ((Sessions.revoked_at.is_(None)) & (Sessions.expires_at < before))
            )
            .returning(Sessions.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    async def clear_all_expired_recovery(self, now: datetime) -> int:
        result = await self.session.execute(
            update(RefreshTokens)
            .where(RefreshTokens.recovery_expires_at <= now)
            .values(**_CLEAR_RECOVERY)
            .returning(RefreshTokens.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.scalars().all())

    # ───── per-request check (layer 1) ─────
    async def is_session_live(
        self, session_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> bool:
        result = await self.session.execute(
            select(Sessions.id)
            .join(Users, Users.id == Sessions.user_id)
            .where(
                Sessions.id == session_id,
                Sessions.user_id == user_id,
                Sessions.revoked_at.is_(None),
                Sessions.expires_at > now,
                Users.email_verified_at.is_not(None),
            )
        )
        return result.scalar_one_or_none() is not None


# ───────────────────────── Invitations (Step 2.6) ─────────────────────────
@dataclass(frozen=True)
class InvitationRow:
    """Column read of one invitation (never an entity on the locked paths)."""

    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    role: MembershipType
    status: str
    expires_at: datetime
    created_at: datetime
    invited_by_user_id: uuid.UUID | None
    invited_by_name: str | None


@dataclass(frozen=True)
class MyInvitationRow:
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    organization_type: OrgType
    organization_verified: bool
    role: MembershipType
    expires_at: datetime
    created_at: datetime
    invited_by_name: str | None


_INVITATION_COLUMNS = (
    OrganizationInvitations.id,
    OrganizationInvitations.organization_id,
    OrganizationInvitations.email,
    OrganizationInvitations.role,
    OrganizationInvitations.status,
    OrganizationInvitations.expires_at,
    OrganizationInvitations.created_at,
    OrganizationInvitations.invited_by_user_id,
    Users.name.label("invited_by_name"),
)


def _invitation_row(row) -> InvitationRow:
    return InvitationRow(
        id=row.id,
        organization_id=row.organization_id,
        email=row.email,
        role=MembershipType(row.role),
        status=row.status,
        expires_at=row.expires_at,
        created_at=row.created_at,
        invited_by_user_id=row.invited_by_user_id,
        invited_by_name=row.invited_by_name,
    )


class InvitationRepository:
    """``organization_invitations`` (plan 1.5, 1.7).

    Every function takes the organization id as a required argument, except
    the two documented exceptions of plan 1.7, which are scoped by the
    caller's verified email instead: ``list_for_invitee`` and
    ``find_for_invitee``. Reads return columns, never entities.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    def _select(self):
        return select(*_INVITATION_COLUMNS).outerjoin(
            Users, Users.id == OrganizationInvitations.invited_by_user_id
        )

    async def create(
        self,
        org_id: uuid.UUID,
        *,
        email: str,
        role: MembershipType,
        invited_by_user_id: uuid.UUID,
        expires_at: datetime,
    ) -> uuid.UUID:
        result = await self.session.execute(
            insert(OrganizationInvitations)
            .values(
                organization_id=org_id,
                email=email,
                role=role.value,
                status="pending",
                invited_by_user_id=invited_by_user_id,
                expires_at=expires_at,
            )
            .returning(OrganizationInvitations.id)
        )
        return result.scalar_one()

    async def get(
        self, org_id: uuid.UUID, invitation_id: uuid.UUID, *, lock: bool = False
    ) -> InvitationRow | None:
        query = self._select().where(
            OrganizationInvitations.organization_id == org_id,
            OrganizationInvitations.id == invitation_id,
        )
        if lock:
            query = query.with_for_update(of=OrganizationInvitations)
        row = (await self.session.execute(query)).one_or_none()
        return _invitation_row(row) if row is not None else None

    async def pending_for_email(
        self, org_id: uuid.UUID, email: str
    ) -> InvitationRow | None:
        """The pending row for this address (at most one: partial unique index)."""
        row = (
            await self.session.execute(
                self._select().where(
                    OrganizationInvitations.organization_id == org_id,
                    OrganizationInvitations.email == email,
                    OrganizationInvitations.status == "pending",
                )
            )
        ).one_or_none()
        return _invitation_row(row) if row is not None else None

    async def count_live_pending(self, org_id: uuid.UUID, now: datetime) -> int:
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(OrganizationInvitations)
                .where(
                    OrganizationInvitations.organization_id == org_id,
                    OrganizationInvitations.status == "pending",
                    OrganizationInvitations.expires_at > now,
                )
            )
            or 0
        )

    async def list_pending_page(
        self,
        org_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[InvitationRow]:
        """Pending rows (expired ones included), newest first; keyset on
        ``(created_at, id)`` descending."""
        query = self._select().where(
            OrganizationInvitations.organization_id == org_id,
            OrganizationInvitations.status == "pending",
        )
        if after is not None:
            created_at, invitation_id = after
            query = query.where(
                or_(
                    OrganizationInvitations.created_at < created_at,
                    and_(
                        OrganizationInvitations.created_at == created_at,
                        OrganizationInvitations.id < invitation_id,
                    ),
                )
            )
        result = await self.session.execute(
            query.order_by(
                OrganizationInvitations.created_at.desc(),
                OrganizationInvitations.id.desc(),
            ).limit(limit)
        )
        return [_invitation_row(row) for row in result.all()]

    async def set_status(
        self,
        org_id: uuid.UUID,
        invitation_id: uuid.UUID,
        *,
        status: str,
        now: datetime,
        accepted_user_id: uuid.UUID | None = None,
    ) -> bool:
        """pending → ``status``; True when exactly one pending row changed."""
        result = await self.session.execute(
            update(OrganizationInvitations)
            .where(
                OrganizationInvitations.organization_id == org_id,
                OrganizationInvitations.id == invitation_id,
                OrganizationInvitations.status == "pending",
            )
            .values(
                status=status,
                responded_at=now,
                accepted_user_id=accepted_user_id,
                updated_at=now,
            )
            .returning(OrganizationInvitations.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.all()) == 1

    async def is_member_email(self, org_id: uuid.UUID, email: str) -> bool:
        """Whether a member of this organization has this address (plan 1.5).
        Users are reached only through this organization's memberships."""
        found = await self.session.scalar(
            select(Memberships.id)
            .join(Users, Users.id == Memberships.user_id)
            .where(
                Memberships.organization_id == org_id,
                func.lower(Users.email) == email,
            )
            .limit(1)
        )
        return found is not None

    # ── Plan 1.7 exceptions: scoped by the caller's verified email ──
    def _invitee_filter(self, user_id: uuid.UUID, now: datetime):
        """Pending, not expired, addressed to this user's stored email, and
        only while that email is verified."""
        invitee = aliased(Users)  # never correlated with the inviter join
        verified_email = (
            select(func.lower(invitee.email))
            .where(invitee.id == user_id, invitee.email_verified_at.is_not(None))
            .scalar_subquery()
        )
        return and_(
            OrganizationInvitations.email == verified_email,
            OrganizationInvitations.status == "pending",
            OrganizationInvitations.expires_at > now,
        )

    async def list_for_invitee(
        self, user_id: uuid.UUID, now: datetime, *, limit: int
    ) -> list[MyInvitationRow]:
        inviter = aliased(Users)
        already_member = (
            select(Memberships.id)
            .where(
                Memberships.organization_id == OrganizationInvitations.organization_id,
                Memberships.user_id == user_id,
            )
            .exists()
        )
        result = await self.session.execute(
            select(
                OrganizationInvitations.id,
                OrganizationInvitations.organization_id,
                Organizations.name.label("organization_name"),
                Organizations.type.label("organization_type"),
                Organizations.verified.label("organization_verified"),
                OrganizationInvitations.role,
                OrganizationInvitations.expires_at,
                OrganizationInvitations.created_at,
                inviter.name.label("invited_by_name"),
            )
            .join(
                Organizations,
                Organizations.id == OrganizationInvitations.organization_id,
            )
            .outerjoin(
                inviter, inviter.id == OrganizationInvitations.invited_by_user_id
            )
            .where(self._invitee_filter(user_id, now), ~already_member)
            .order_by(
                OrganizationInvitations.created_at.desc(),
                OrganizationInvitations.id.desc(),
            )
            .limit(limit)
        )
        return [
            MyInvitationRow(
                id=row.id,
                organization_id=row.organization_id,
                organization_name=row.organization_name,
                organization_type=OrgType(row.organization_type),
                organization_verified=row.organization_verified,
                role=MembershipType(row.role),
                expires_at=row.expires_at,
                created_at=row.created_at,
                invited_by_name=row.invited_by_name,
            )
            for row in result.all()
        ]

    async def find_for_invitee(
        self, invitation_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> uuid.UUID | None:
        """The organization of an invitation the caller may answer (id AND
        the caller's verified email in one query), or None."""
        return await self.session.scalar(
            select(OrganizationInvitations.organization_id).where(
                OrganizationInvitations.id == invitation_id,
                self._invitee_filter(user_id, now),
            )
        )

    async def lock_for_invitee(
        self,
        org_id: uuid.UUID,
        invitation_id: uuid.UUID,
        user_id: uuid.UUID,
        now: datetime,
    ) -> InvitationRow | None:
        """Re-check under the row lock (after the organization lock)."""
        row = (
            await self.session.execute(
                self._select()
                .where(
                    OrganizationInvitations.organization_id == org_id,
                    OrganizationInvitations.id == invitation_id,
                    self._invitee_filter(user_id, now),
                )
                .with_for_update(of=OrganizationInvitations)
            )
        ).one_or_none()
        return _invitation_row(row) if row is not None else None


# ───────── Step 2.7: platform staff reads across tenants ─────────
ControlFilter = Literal[
    "suspended",
    "rfq_blocked",
    "subscription_ending",
    "subscription_ended",
    "subscription_none",
]


def _control_condition(control: ControlFilter):
    ends = Organizations.subscription_ends_at
    if control == "suspended":
        return Organizations.suspended_at.is_not(None)
    if control == "rfq_blocked":
        return Organizations.rfq_blocked_at.is_not(None)
    if control == "subscription_ending":
        return and_(ends > func.now(), ends <= func.now() + timedelta(days=7))
    if control == "subscription_ended":
        return ends <= func.now()
    return and_(Organizations.type == OrgType.factory, ends.is_(None))


class AdminRepository:
    """Cross-tenant reads for ``/v1/admin`` only (plan 1.7: a documented
    exception to organization scoping, reached only through ``StaffAccess``).
    The staff organization is never part of the tenant directory."""

    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _member_count():
        return (
            select(func.count())
            .select_from(Memberships)
            .where(Memberships.organization_id == Organizations.id)
            .correlate(Organizations)
            .scalar_subquery()
        )

    async def list_tenants_page(
        self,
        *,
        org_type: OrgType | None,
        verified: bool | None,
        control: ControlFilter | None = None,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[tuple[Organizations, int]]:
        """Newest first; keyset on ``(created_at, id)`` descending. The caller
        passes ``limit + 1`` to learn whether more remain."""
        query = select(Organizations, self._member_count().label("members")).where(
            Organizations.type != OrgType.staff
        )
        if org_type is not None:
            query = query.where(Organizations.type == org_type)
        if verified is not None:
            query = query.where(Organizations.verified.is_(verified))
        if control is not None:
            query = query.where(_control_condition(control))
        if after is not None:
            created_at, org_id = after
            query = query.where(
                or_(
                    Organizations.created_at < created_at,
                    and_(
                        Organizations.created_at == created_at,
                        Organizations.id < org_id,
                    ),
                )
            )
        query = query.order_by(
            Organizations.created_at.desc(), Organizations.id.desc()
        ).limit(limit)
        rows = await self.session.execute(query)
        return [(row[0], int(row[1])) for row in rows.all()]

    async def get_tenant(self, org_id: uuid.UUID) -> Organizations | None:
        org = await self.session.scalar(
            select(Organizations).where(
                Organizations.id == org_id, Organizations.type != OrgType.staff
            )
        )
        return org

    async def lock_tenant(self, org_id: uuid.UUID) -> Organizations | None:
        return await self.session.scalar(
            select(Organizations)
            .where(Organizations.id == org_id, Organizations.type != OrgType.staff)
            .with_for_update()
        )

    async def list_audit_events_page(
        self,
        *,
        organization_id: uuid.UUID | None,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[AuditEvents]:
        """Newest first; keyset on ``(occurred_at, id)`` descending."""
        query = select(AuditEvents)
        if organization_id is not None:
            query = query.where(AuditEvents.organization_id == organization_id)
        if after is not None:
            occurred_at, event_id = after
            query = query.where(
                or_(
                    AuditEvents.occurred_at < occurred_at,
                    and_(
                        AuditEvents.occurred_at == occurred_at,
                        AuditEvents.id < event_id,
                    ),
                )
            )
        query = query.order_by(
            AuditEvents.occurred_at.desc(), AuditEvents.id.desc()
        ).limit(limit)
        return list((await self.session.scalars(query)).all())
