"""Request layers (Step 2.1 design 5.2 to 5.4).

1. ``authenticated_session``: the bearer token's signature and claims, then the
   live session and verified user in the database. Never reads the refresh
   cookie, never reads organization or role from the token.
2. ``StaffAccess(min_role)``: membership in the staff organization, from the
   database, on staff routes only.
3. ``OrgAccess(min_role)``: membership in the organization named in the URL
   path, from the database, on organization routes only. Non-members get 404.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.security import TokenError, decode_token
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.service import IdentityService
from packly.modules.identity.sessions import SessionService

log = structlog.get_logger("auth")

bearer = HTTPBearer(auto_error=False)

ROLE_RANK = {
    MembershipType.viewer: 0,
    MembershipType.member: 1,
    MembershipType.owner: 2,
}


@dataclass(frozen=True)
class Principal:
    """Who is calling. Nothing else: no organization, no role."""

    user_id: uuid.UUID
    session_id: uuid.UUID


@dataclass(frozen=True)
class OrgContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: MembershipType


@dataclass(frozen=True)
class StaffContext:
    user_id: uuid.UUID
    role: MembershipType


def unauthorized() -> HTTPException:
    # One generic answer for every layer-1 failure (D16).
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def authenticated_session(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Principal:
    if credentials is None:
        raise unauthorized()
    try:
        claims = decode_token(credentials.credentials)
    except TokenError:
        raise unauthorized() from None
    try:
        live = await SessionService(db).is_live(claims.session_id, claims.user_id)
    except Exception as exc:
        if is_db_unavailable(exc):
            log.warning("auth.unavailable", error=type(exc).__name__)
            raise service_unavailable() from None
        raise
    if not live:
        raise unauthorized()
    return Principal(user_id=claims.user_id, session_id=claims.session_id)


CurrentPrincipal = Annotated[Principal, Depends(authenticated_session)]


def StaffAccess(
    min_role: MembershipType = MembershipType.viewer,
) -> Callable[..., Awaitable[StaffContext]]:
    """Layer 2. Not staff (or below ``min_role``): 403."""

    async def check(
        principal: CurrentPrincipal,
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> StaffContext:
        role = await db.scalar(
            select(Memberships.role)
            .join(Organizations, Organizations.id == Memberships.organization_id)
            .where(
                Memberships.user_id == principal.user_id,
                Organizations.type == OrgType.staff,
            )
            .order_by(Memberships.created_at)
            .limit(1)
        )
        if role is None:
            raise Forbidden("Staff access required")
        role = MembershipType(role)
        if ROLE_RANK[role] < ROLE_RANK[min_role]:
            raise Forbidden("Insufficient staff role")
        return StaffContext(user_id=principal.user_id, role=role)

    return check


def require_active(suspended_at: datetime | None, reason: str | None) -> None:
    """Every membership check on an organization ends here: members of a
    suspended one are told so, with the reason staff wrote for them."""
    if suspended_at is not None:
        raise AppError(
            "organization_suspended",
            "This organization is suspended.",
            403,
            details={"reason": reason},
        )


def OrgAccess(
    min_role: MembershipType = MembershipType.viewer,
    *,
    staff_org: bool = False,
) -> Callable[..., Awaitable[OrgContext]]:
    """Layer 3 for routes with an ``{org_id}`` path parameter.

    Not a member: 404 (Q3). Below ``min_role``: 403. The staff organization
    answers 404 unless the route opts in with ``staff_org=True`` (Step 2.7,
    U8): then the caller's membership in it IS their staff role, so the same
    member and invitation rules apply with "owner" meaning staff owner
    (plan 1.3). Tenant roles never reach it: only its members pass.
    """

    async def check(
        org_id: uuid.UUID,
        principal: CurrentPrincipal,
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> OrgContext:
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
        if row is None or (OrgType(row.type) == OrgType.staff and not staff_org):
            raise NotFound("organization")
        require_active(row.suspended_at, row.suspension_reason)
        role = MembershipType(row.role)
        if ROLE_RANK[role] < ROLE_RANK[min_role]:
            raise Forbidden("Insufficient role")
        return OrgContext(user_id=principal.user_id, org_id=org_id, role=role)

    return check


async def get_identity_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> IdentityService:
    return IdentityService(session)


async def get_session_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> SessionService:
    return SessionService(session)
