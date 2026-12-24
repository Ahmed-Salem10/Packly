"""Organization endpoints (Phase 2 plan 1.3, Step 2.4).

Authorization comes only from the database: ``CurrentPrincipal`` proves who
is calling, ``OrgAccess`` loads the caller's membership in the organization
named in the PATH (non-member or staff organization: 404; role too low: 403).
Nothing is read from token claims, the request body or client state.

Organization creation has two limits: a per-IP flood limit (slowapi) and the
per-user product limit of O4 (5 per hour, 20 per day), checked atomically in
Redis before any database work.
"""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from redis.exceptions import RedisError

from packly.core import user_limits
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.pagination import Page, decode_cursor, encode_cursor
from packly.core.ratelimit import limiter
from packly.modules.identity.deps import (
    CurrentPrincipal,
    OrgAccess,
    OrgContext,
    get_identity_service,
)
from packly.modules.identity.models import MembershipType
from packly.modules.identity.schemas import (
    OrganizationCreate,
    OrganizationDetail,
    OrganizationRead,
    OrganizationUpdate,
    UserOrganizationRead,
)
from packly.modules.identity.service import (
    IdentityService,
    OneOrganizationOnlyError,
    OrganizationNotFoundError,
    PermissionDeniedError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/organizations", tags=["Organizations"])

Service = Annotated[IdentityService, Depends(get_identity_service)]
# Reading is allowed on the staff organization for its members (Step 2.7,
# S4: the team screens load it); editing it is not (OwnerAccess below).
ViewerAccess = Annotated[
    OrgContext, Depends(OrgAccess(MembershipType.viewer, staff_org=True))
]
OwnerAccess = Annotated[OrgContext, Depends(OrgAccess(MembershipType.owner))]

Responses = dict[int | str, dict[str, Any]]
ERRORS_404: Responses = {
    404: {"description": "not_found: not a member, or no such organization"}
}
ERRORS_403: Responses = {
    403: {"description": "forbidden: your role does not allow this"}
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _db_unavailable(exc: BaseException) -> bool:
    if is_db_unavailable(exc):
        logger.warning("Organizations: database unavailable (%s)", type(exc).__name__)
        return True
    return False


@router.post(
    "",
    response_model=OrganizationDetail,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {
            "description": "one_organization_only: a brand owner has one organization"
        },
        422: {
            "description": "validation_error (also for unknown fields and type staff)"
        },
        429: {"description": "rate_limited, with Retry-After (O4: 5/hour, 20/day)"},
    },
)
@limiter.limit("10/minute")
async def create_organization(
    request: Request,
    response: Response,
    data: OrganizationCreate,
    principal: CurrentPrincipal,
    service: Service,
) -> OrganizationDetail:
    """Create a buyer or factory organization; the caller becomes its owner."""
    try:
        decision = await user_limits.consume(
            user_limits.ORGANIZATION_CREATE_ACTION,
            principal.user_id,
            user_limits.ORGANIZATION_CREATE,
        )
    except RedisError:
        logger.warning("Organizations: limit store unavailable; nothing created")
        raise service_unavailable() from None
    if not decision.allowed:
        raise AppError(
            "rate_limited",
            "Too many organizations created. Try again later.",
            status=429,
            headers={"Retry-After": str(decision.retry_after)},
        )
    try:
        org = await service.create_organization(principal.user_id, data)
        detail = await service.organization_detail(org.id, MembershipType.owner)
    except OneOrganizationOnlyError:
        raise AppError(
            "one_organization_only",
            "A brand owner has one organization only.",
            status=409,
        ) from None
    except PermissionDeniedError:
        raise Forbidden("This organization type cannot be created here.") from None
    except Exception as exc:
        if _db_unavailable(exc):
            raise service_unavailable() from None
        raise
    _no_store(response)
    return detail


@router.get("", response_model=Page[UserOrganizationRead])
async def list_my_organizations(
    response: Response,
    principal: CurrentPrincipal,
    service: Service,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[UserOrganizationRead]:
    """The caller's buyer and factory organizations with their role, oldest
    membership first. ``next_cursor`` is set when more remain."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.list_member_organizations(
            principal.user_id, after=cursor, limit=limit + 1
        )
    except Exception as exc:
        if _db_unavailable(exc):
            raise service_unavailable() from None
        raise
    page = rows[:limit]
    _no_store(response)
    return Page[UserOrganizationRead](
        items=[
            UserOrganizationRead(
                organization=OrganizationRead.model_validate(org),
                role=MembershipType(membership.role),
            )
            for org, membership in page
        ],
        next_cursor=encode_cursor(page[-1][1]) if len(rows) > limit else None,
    )


@router.get("/{org_id}", response_model=OrganizationDetail, responses=ERRORS_404)
async def get_organization(
    org_id: uuid.UUID,
    response: Response,
    ctx: ViewerAccess,
    service: Service,
) -> OrganizationDetail:
    """Any member (viewer and above). Includes the caller's role."""
    try:
        detail = await service.organization_detail(ctx.org_id, ctx.role)
    except OrganizationNotFoundError:
        raise NotFound("organization") from None
    except Exception as exc:
        if _db_unavailable(exc):
            raise service_unavailable() from None
        raise
    _no_store(response)
    return detail


@router.patch(
    "/{org_id}",
    response_model=OrganizationDetail,
    responses={**ERRORS_403, **ERRORS_404},
)
async def update_organization(
    org_id: uuid.UUID,
    data: OrganizationUpdate,
    response: Response,
    ctx: OwnerAccess,
    service: Service,
) -> OrganizationDetail:
    """Owners only: name and/or address. Type and verification cannot change."""
    try:
        detail = await service.update_organization(ctx.user_id, ctx.org_id, data)
    except OrganizationNotFoundError:
        raise NotFound("organization") from None
    except PermissionDeniedError:
        raise Forbidden("Insufficient role") from None
    except Exception as exc:
        if _db_unavailable(exc):
            raise service_unavailable() from None
        raise
    _no_store(response)
    return detail
