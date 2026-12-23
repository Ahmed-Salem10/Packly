"""Access dependencies for sourcing routes (API contracts section 1.1).

``BuyerOrgAccess`` mirrors the Phase 4 ``FactoryOrgAccess``: membership of
the organization in the path, read from the database on every request, and
``type = buyer``. A non-member, a factory organization or the staff
organization all answer the same 404; a member below the required role gets
403. Owner-only actions (PD5-53) depend on ``Member`` and call
``require_owner`` so a member gets the specific ``owner_required`` code.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.errors import AppError, Forbidden, NotFound
from packly.modules.identity.deps import (
    ROLE_RANK,
    CurrentPrincipal,
    require_active,
)
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)

Db = Annotated[AsyncSession, Depends(get_db)]


@dataclass(frozen=True)
class SideContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: MembershipType
    org_type: OrgType


def SideAccess(
    org_type: OrgType, min_role: MembershipType = MembershipType.viewer
) -> Callable[..., Awaitable[SideContext]]:
    async def check(
        org_id: uuid.UUID, principal: CurrentPrincipal, db: Db
    ) -> SideContext:
        row = (
            await db.execute(
                select(
                    Memberships.role,
                    Organizations.type,
                    Organizations.suspended_at,
                    Organizations.suspension_reason,
                )
                .join(Organizations, Organizations.id == Memberships.organization_id)
                .where(
                    Memberships.user_id == principal.user_id,
                    Memberships.organization_id == org_id,
                )
            )
        ).one_or_none()
        if row is None or OrgType(row.type) != org_type:
            raise NotFound("organization")
        require_active(row.suspended_at, row.suspension_reason)
        role = MembershipType(row.role)
        if ROLE_RANK[role] < ROLE_RANK[min_role]:
            raise Forbidden("Insufficient role")
        return SideContext(principal.user_id, org_id, role, org_type)

    return check


def BuyerOrgAccess(
    min_role: MembershipType = MembershipType.viewer,
) -> Callable[..., Awaitable[SideContext]]:
    return SideAccess(OrgType.buyer, min_role)


BuyerViewer = Annotated[SideContext, Depends(BuyerOrgAccess(MembershipType.viewer))]
BuyerMember = Annotated[SideContext, Depends(BuyerOrgAccess(MembershipType.member))]


def owner_required() -> AppError:
    return AppError("owner_required", "Only an owner can do this.", 403)


def require_owner(ctx: SideContext) -> None:
    """Owner-only actions (PD5-53): members get 403 ``owner_required``."""
    if ctx.role != MembershipType.owner:
        raise owner_required()


# Step 5.2: the factory side (the same rule for factory organizations; the
# Phase 4 ``FactoryOrgAccess`` gives the same answers).
def FactoryAccess(
    min_role: MembershipType = MembershipType.viewer,
) -> Callable[..., Awaitable[SideContext]]:
    return SideAccess(OrgType.factory, min_role)


FactoryViewer = Annotated[SideContext, Depends(FactoryAccess(MembershipType.viewer))]
FactoryMember = Annotated[SideContext, Depends(FactoryAccess(MembershipType.member))]
