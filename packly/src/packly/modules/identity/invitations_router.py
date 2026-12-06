"""Invitation endpoints (Phase 2 plan 1.3, 1.5; Step 2.6 design section 3).

Owner side under ``/v1/organizations/{org_id}/invitations`` (``OrgAccess``:
non-member or staff organization 404, not an owner 403); invitee side under
``/v1/me/invitations`` (the authenticated caller, matched by verified email;
every mismatch is the same 404). Mutations carry the per-IP flood limit as
their FIRST dependency (design 4, as Step 2.5 13.4); creation additionally
consumes the per-organization O4 budget (30 per hour) after the owner check
and before any database work.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db import get_db
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.pagination import Page, decode_cursor, encode_cursor
from packly.core.ratelimit import invitations_flood_limit
from packly.modules.identity.deps import CurrentPrincipal, OrgAccess, OrgContext
from packly.modules.identity.invitation_service import (
    AlreadyMemberError,
    InvitationNotFoundError,
    InvitationPendingError,
    InvitationService,
    PendingInvitationLimitError,
)
from packly.modules.identity.models import MembershipType
from packly.modules.identity.repository import InvitationRow, MyInvitationRow
from packly.modules.identity.schemas import (
    InvitationCreate,
    InvitationInviter,
    InvitationRead,
    MyInvitationAccepted,
    MyInvitationOrganization,
    MyInvitationRead,
)
from packly.modules.identity.service import (
    ActorNotMemberError,
    OrganizationNotFoundError,
    PermissionDeniedError,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Invitations"])


async def get_invitation_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> InvitationService:
    return InvitationService(session)


Service = Annotated[InvitationService, Depends(get_invitation_service)]
# Step 2.7 (U8): staff owners invite to the staff team here as well.
OwnerAccess = Annotated[
    OrgContext, Depends(OrgAccess(MembershipType.owner, staff_org=True))
]
FLOOD_LIMIT = [Depends(invitations_flood_limit)]

Responses = dict[int | str, dict[str, Any]]
_401: Responses = {401: {"description": "unauthorized"}}
_403: Responses = {403: {"description": "forbidden: only owners manage invitations"}}
_404_ORG: Responses = {
    404: {"description": "not_found: not a member, or no such organization"}
}
_422: Responses = {422: {"description": "validation_error (also for unknown fields)"}}
_429_IP: Responses = {
    429: {"description": "rate_limited, with Retry-After (30/minute per address)"}
}
_503: Responses = {503: {"description": "service_unavailable"}}
_NOT_FOUND_INVITATION = "invitation_not_found: unknown, answered or expired"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _mapped(exc: Exception) -> Exception:
    """Service exceptions → the codes of design 3; anything else unchanged.
    ``ActorNotMemberError`` is a ``PermissionDeniedError`` but answers 404."""
    if isinstance(exc, OrganizationNotFoundError | ActorNotMemberError):
        logger.info("invitation.denied reason=not_member")
        return NotFound("organization")
    if isinstance(exc, PermissionDeniedError):
        logger.info("invitation.denied reason=role")
        return Forbidden("Insufficient role")
    if isinstance(exc, InvitationNotFoundError):
        return AppError("invitation_not_found", "invitation not found", 404)
    if isinstance(exc, AlreadyMemberError):
        return AppError("already_member", "This address is already a member.", 409)
    if isinstance(exc, InvitationPendingError):
        return AppError(
            "invitation_pending",
            "An invitation for this address is already pending.",
            409,
        )
    if isinstance(exc, PendingInvitationLimitError):
        return AppError(
            "pending_invitation_limit",
            "This organization has too many pending invitations.",
            409,
        )
    if is_db_unavailable(exc):
        logger.warning("Invitations: database unavailable (%s)", type(exc).__name__)
        return service_unavailable()
    return exc


def _invitation_read(row: InvitationRow, now) -> InvitationRead:
    return InvitationRead(
        id=row.id,
        email=row.email,
        role=row.role,
        status="expired" if row.expires_at <= now else "pending",
        expires_at=row.expires_at,
        created_at=row.created_at,
        invited_by=(
            InvitationInviter(id=row.invited_by_user_id, name=row.invited_by_name)
            if row.invited_by_user_id is not None and row.invited_by_name is not None
            else None
        ),
    )


def _my_invitation_read(row: MyInvitationRow) -> MyInvitationRead:
    return MyInvitationRead(
        id=row.id,
        organization=MyInvitationOrganization(
            id=row.organization_id,
            name=row.organization_name,
            type=row.organization_type,
            verified=row.organization_verified,
        ),
        role=row.role,
        invited_by_name=row.invited_by_name,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


# ───────────────────────── owner side ─────────────────────────
@router.post(
    "/v1/organizations/{org_id}/invitations",
    response_model=InvitationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        **_403,
        **_404_ORG,
        409: {
            "description": (
                "already_member: the address is a member; invitation_pending: "
                "a valid invitation exists; pending_invitation_limit: 100 pending"
            )
        },
        **_422,
        429: {
            "description": (
                "rate_limited, with Retry-After: 30/minute per address, or "
                "O4: 30 invitations per hour per organization"
            )
        },
        **_503,
    },
)
async def create_invitation(
    org_id: uuid.UUID,
    data: InvitationCreate,
    response: Response,
    ctx: OwnerAccess,
    service: Service,
) -> InvitationRead:
    """Owners only. The answer is the same whether or not a Packly account
    exists for the address (plan 1.5)."""
    try:
        decision = await user_limits.consume(
            user_limits.INVITATION_CREATE_ACTION,
            ctx.org_id,
            user_limits.INVITATION_CREATE,
        )
    except RedisError:
        logger.warning("Invitations: limit store unavailable; nothing created")
        raise service_unavailable() from None
    if not decision.allowed:
        raise AppError(
            "rate_limited",
            "Too many invitations created. Try again later.",
            status=429,
            headers={"Retry-After": str(decision.retry_after)},
        )
    try:
        row = await service.create(
            ctx.user_id, ctx.org_id, email=data.email, role=MembershipType(data.role)
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return _invitation_read(row, row.created_at)


@router.get(
    "/v1/organizations/{org_id}/invitations",
    response_model=Page[InvitationRead],
    responses={
        **_401,
        **_403,
        **_404_ORG,
        400: {"description": "invalid_cursor"},
        **_503,
    },
)
async def list_invitations(
    org_id: uuid.UUID,
    response: Response,
    ctx: OwnerAccess,
    service: Service,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[InvitationRead]:
    """Owners only: pending invitations, newest first; ``status`` is
    ``expired`` once ``expires_at`` has passed."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.list_pending_page(
            ctx.org_id, after=cursor, limit=limit + 1
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    page = rows[:limit]
    now = datetime.now(UTC)
    _no_store(response)
    return Page[InvitationRead](
        items=[_invitation_read(row, now) for row in page],
        next_cursor=encode_cursor(page[-1]) if len(rows) > limit else None,
    )


@router.delete(
    "/v1/organizations/{org_id}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        **_403,
        404: {
            "description": (
                "not_found: not a member, or no such organization; "
                + _NOT_FOUND_INVITATION
            )
        },
        **_422,
        **_429_IP,
        **_503,
    },
)
async def cancel_invitation(
    org_id: uuid.UUID,
    invitation_id: uuid.UUID,
    ctx: OwnerAccess,
    service: Service,
) -> Response:
    """Owners only: a pending invitation of this organization becomes revoked."""
    try:
        await service.revoke(ctx.user_id, ctx.org_id, invitation_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    return Response(
        status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"}
    )


# ───────────────────────── invitee side ─────────────────────────
@router.get(
    "/v1/me/invitations",
    response_model=list[MyInvitationRead],
    responses={**_401, **_503},
)
async def my_invitations(
    response: Response, principal: CurrentPrincipal, service: Service
) -> list[MyInvitationRead]:
    """Pending, unexpired invitations to the caller's verified email, from
    organizations the caller does not already belong to."""
    try:
        rows = await service.list_mine(principal.user_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return [_my_invitation_read(row) for row in rows]


@router.post(
    "/v1/me/invitations/{invitation_id}/accept",
    response_model=MyInvitationAccepted,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        404: {"description": _NOT_FOUND_INVITATION},
        409: {"description": "already_member: you already belong to it"},
        **_422,
        **_429_IP,
        **_503,
    },
)
async def accept_invitation(
    invitation_id: uuid.UUID,
    response: Response,
    principal: CurrentPrincipal,
    service: Service,
) -> MyInvitationAccepted:
    try:
        accepted = await service.accept(principal.user_id, invitation_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return MyInvitationAccepted(
        organization_id=accepted.organization_id, role=accepted.role
    )


@router.post(
    "/v1/me/invitations/{invitation_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        404: {"description": _NOT_FOUND_INVITATION},
        **_422,
        **_429_IP,
        **_503,
    },
)
async def decline_invitation(
    invitation_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: Service,
) -> Response:
    try:
        await service.decline(principal.user_id, invitation_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    return Response(
        status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"}
    )
