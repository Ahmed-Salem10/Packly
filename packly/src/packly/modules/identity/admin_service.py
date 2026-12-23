"""Step 2.7: platform staff work on tenant organizations (design 4).

Staff read tenants only here, never through the tenant routes (plan 1.7,
4.1). Reading one organization or its members is audited (O6): the event is
committed before any data is returned, so a read that cannot be recorded
returns nothing (plan 1.9, design S2). The directory is not audited.
"""

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.core.errors import AppError
from packly.modules.identity.models import Organizations, OrgType
from packly.modules.identity.repository import (
    AdminRepository,
    ControlFilter,
    MembershipRepository,
)
from packly.modules.identity.schemas import (
    AdminOrganizationDetail,
    AdminOrganizationRead,
    OrganizationRead,
)
from packly.modules.identity.service import (
    MemberPageEntry,
    OrganizationNotFoundError,
    _member_read,
)


def _directory_item(org: Organizations, member_count: int) -> AdminOrganizationRead:
    return AdminOrganizationRead(
        **OrganizationRead.model_validate(org).model_dump(),
        member_count=member_count,
        suspended_at=org.suspended_at,
        rfq_blocked_at=org.rfq_blocked_at,
        subscription_ends_at=org.subscription_ends_at,
    )


class AdminService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.admin = AdminRepository(session)
        self.memberships = MembershipRepository(session)

    async def list_tenants_page(
        self,
        *,
        org_type: OrgType | None,
        verified: bool | None,
        control: ControlFilter | None = None,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[tuple[Organizations, int]]:
        return await self.admin.list_tenants_page(
            org_type=org_type,
            verified=verified,
            control=control,
            after=after,
            limit=limit,
        )

    @staticmethod
    def directory_item(org: Organizations, member_count: int) -> AdminOrganizationRead:
        return _directory_item(org, member_count)

    async def organization_detail(
        self, actor_id: uuid.UUID, org_id: uuid.UUID
    ) -> AdminOrganizationDetail:
        try:
            org = await self.admin.get_tenant(org_id)
            if org is None:
                raise OrganizationNotFoundError("Organization not found.")
            detail = AdminOrganizationDetail(
                organization=OrganizationRead.model_validate(org),
                member_count=await self.memberships.count_members(org_id),
                owner_count=await self.memberships.count_owners(org_id),
            )
            self._record_read("admin.organization.viewed", actor_id, org_id)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return detail

    async def organization_members_page(
        self,
        actor_id: uuid.UUID,
        org_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[MemberPageEntry]:
        try:
            if await self.admin.get_tenant(org_id) is None:
                raise OrganizationNotFoundError("Organization not found.")
            rows = [
                MemberPageEntry(
                    id=row.id, created_at=row.created_at, member=_member_read(row)
                )
                for row in await self.memberships.list_members_page(
                    org_id, after=after, limit=limit
                )
            ]
            self._record_read("admin.organization.members_viewed", actor_id, org_id)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return rows

    async def set_verification(
        self, actor_id: uuid.UUID, org_id: uuid.UUID, verified: bool
    ) -> AdminOrganizationRead:
        """Staff member and above (the router checks). Locks the organization;
        a change writes one event in the same transaction, the same value
        writes none (S6)."""
        try:
            org = await self.admin.lock_tenant(org_id)
            if org is None:
                raise OrganizationNotFoundError("Organization not found.")
            if org.type == OrgType.factory:
                # Phase 4 (R-LEGACY): factory verification is grant-backed and
                # changes only through the workflow (T1-T11).
                raise AppError(
                    "verification_workflow_required",
                    "Factory verification changes only through the workflow.",
                    409,
                )
            if org.verified != verified:
                org.verified = verified
                audit.record(
                    self.session,
                    action="organization.verification_changed",
                    target_type="organization",
                    target_id=org_id,
                    actor_user_id=actor_id,
                    organization_id=org_id,
                    metadata={"verified": verified},
                )
            await self.session.flush()
            item = _directory_item(org, await self.memberships.count_members(org_id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return item

    async def list_audit_events_page(
        self,
        *,
        organization_id: uuid.UUID | None,
        after: tuple[datetime, uuid.UUID] | None,
        limit: int,
    ) -> list[AuditEvents]:
        return await self.admin.list_audit_events_page(
            organization_id=organization_id, after=after, limit=limit
        )

    def _record_read(
        self, action: audit.AuditAction, actor_id: uuid.UUID, org_id: uuid.UUID
    ) -> None:
        audit.record(
            self.session,
            action=action,
            target_type="organization",
            target_id=org_id,
            actor_user_id=actor_id,
            organization_id=org_id,
            metadata={},
        )
