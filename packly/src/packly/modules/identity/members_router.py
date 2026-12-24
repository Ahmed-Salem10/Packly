"""Member endpoints (Phase 2 plan 1.3, 1.4; Step 2.5 design sections 8, 13).

Authorization comes only from the database. ``OrgAccess`` is the first filter
(non-member or staff organization: 404; role too low: 403); the service then
locks the organization row, re-reads the caller and decides under the lock,
which is the authority (design 10).

The three mutations carry the shared per-IP flood limit as their FIRST route
dependency, so a refused request reaches neither authentication nor the
database (design 13.1, 13.4). Error codes and their precedence: design 13.2,
13.3.
"""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status

from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.pagination import Page, decode_cursor, encode_cursor
from packly.core.ratelimit import members_flood_limit
from packly.modules.identity.deps import OrgAccess, OrgContext, get_identity_service
from packly.modules.identity.models import MembershipType
from packly.modules.identity.schemas import (
    MemberRead,
    MemberRoleUpdate,
    OwnershipTransferCreate,
    OwnershipTransferResult,
)
from packly.modules.identity.service import (
    ActorNotMemberError,
    AlreadyOwnerError,
    IdentityService,
    LastOwnerError,
    MembershipNotFoundError,
    OneOrganizationOnlyError,
    OrganizationNotFoundError,
    PermissionDeniedError,
    SelfTransferError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/organizations", tags=["Organizations"])

Service = Annotated[IdentityService, Depends(get_identity_service)]
# Step 2.7 (U8): the staff team is managed through these same routes; on
# the staff organization "owner" means staff owner (plan 1.3).
ViewerAccess = Annotated[
    OrgContext, Depends(OrgAccess(MembershipType.viewer, staff_org=True))
]
OwnerAccess = Annotated[
    OrgContext, Depends(OrgAccess(MembershipType.owner, staff_org=True))
]
FLOOD_LIMIT = [Depends(members_flood_limit)]

Responses = dict[int | str, dict[str, Any]]
_401: Responses = {401: {"description": "unauthorized"}}
_403: Responses = {403: {"description": "forbidden: your role does not allow this"}}
_404: Responses = {
    404: {
        "description": (
            "not_found: not a member, or no such organization; "
            "member_not_found: the user is not a member of this organization"
        )
    }
}
_404_ORG: Responses = {
    404: {"description": "not_found: not a member, or no such organization"}
}
_422: Responses = {422: {"description": "validation_error (also for unknown fields)"}}
_429: Responses = {
    429: {"description": "rate_limited, with Retry-After (30/minute per address)"}
}
_503: Responses = {503: {"description": "service_unavailable"}}


def _conflict(description: str) -> Responses:
    return {409: {"description": description}}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _mapped(exc: Exception) -> Exception:
    """Service exceptions → the codes of design 13.2; anything else is
    returned unchanged (and re-raised by the caller). Order matters:
    ``ActorNotMemberError`` is a ``PermissionDeniedError`` but answers 404."""
    if isinstance(exc, OrganizationNotFoundError | ActorNotMemberError):
        logger.info("membership.denied reason=not_member")
        return NotFound("organization")
    if isinstance(exc, PermissionDeniedError):
        logger.info("membership.denied reason=role")
        return Forbidden("Insufficient role")
    if isinstance(exc, MembershipNotFoundError):
        return AppError("member_not_found", "member not found", 404)
    if isinstance(exc, SelfTransferError):
        return AppError(
            "self_transfer", "You cannot transfer ownership to yourself.", 409
        )
    if isinstance(exc, AlreadyOwnerError):
        return AppError("already_owner", "This member is already an owner.", 409)
    if isinstance(exc, OneOrganizationOnlyError):
        return AppError(
            "member_owns_organization",
            "This member already owns another organization.",
            409,
        )
    if isinstance(exc, LastOwnerError):
        return AppError(
            "last_owner", "An organization must keep at least one owner.", 409
        )
    if is_db_unavailable(exc):
        logger.warning("Members: database unavailable (%s)", type(exc).__name__)
        return service_unavailable()
    return exc


@router.get(
    "/{org_id}/members",
    response_model=Page[MemberRead],
    responses={**_401, **_404_ORG, 400: {"description": "invalid_cursor"}, **_503},
)
async def list_members(
    org_id: uuid.UUID,
    response: Response,
    ctx: ViewerAccess,
    service: Service,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[MemberRead]:
    """Any member (viewer and above): the organization's members, oldest
    membership first, with name and email (never the phone)."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.list_members_page(
            ctx.org_id, after=cursor, limit=limit + 1
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    page = rows[:limit]
    _no_store(response)
    return Page[MemberRead](
        items=[row.member for row in page],
        next_cursor=encode_cursor(page[-1]) if len(rows) > limit else None,
    )


@router.patch(
    "/{org_id}/members/{user_id}",
    response_model=MemberRead,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        **_403,
        **_404,
        **_conflict(
            "last_owner: the organization would have no owner; "
            "member_owns_organization: the target owns another organization"
        ),
        **_422,
        **_429,
        **_503,
    },
)
async def change_member_role(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberRoleUpdate,
    response: Response,
    ctx: OwnerAccess,
    service: Service,
) -> MemberRead:
    """Owners only. Setting the current role changes nothing (no event)."""
    try:
        result = await service.change_member_role(
            ctx.user_id, ctx.org_id, user_id, data
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return result


@router.delete(
    "/{org_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        **_403,
        **_404,
        **_conflict("last_owner: the organization would have no owner"),
        **_422,
        **_429,
        **_503,
    },
)
async def remove_member(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    ctx: ViewerAccess,
    service: Service,
) -> Response:
    """Owners remove anyone; any member removes themselves (leave). Sessions
    are not revoked: the next request to this organization gets 404."""
    try:
        await service.remove_member(ctx.user_id, ctx.org_id, user_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    return Response(
        status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"}
    )


@router.post(
    "/{org_id}/ownership-transfers",
    response_model=OwnershipTransferResult,
    dependencies=FLOOD_LIMIT,
    responses={
        **_401,
        **_403,
        **_404,
        **_conflict(
            "self_transfer: the target is the caller; "
            "already_owner: keep_owner to an existing owner; "
            "member_owns_organization: the target owns another organization"
        ),
        **_422,
        **_429,
        **_503,
    },
)
async def transfer_ownership(
    org_id: uuid.UUID,
    data: OwnershipTransferCreate,
    response: Response,
    ctx: OwnerAccess,
    service: Service,
) -> OwnershipTransferResult:
    """Owners only. The target becomes owner first, then the caller takes the
    chosen role (``keep_owner`` keeps them owner). One audit event."""
    try:
        result = await service.transfer_ownership(ctx.user_id, ctx.org_id, data)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return result
