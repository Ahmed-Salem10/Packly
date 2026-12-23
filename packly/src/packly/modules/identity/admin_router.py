"""Platform staff endpoints on tenant organizations (Step 2.7 design 3, 4).

``StaffAccess`` is the only door: membership in the staff organization, read
from the database on every request; not staff → 403 (plan 4.1). Staff rights
never apply to the tenant routes, and tenant roles give nothing here.
Single-organization reads are audited before data is returned (O6).
"""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import NotFound
from packly.core.pagination import Page, decode_cursor, encode_cursor
from packly.core.ratelimit import admin_flood_limit
from packly.modules.identity.admin_service import AdminService
from packly.modules.identity.deps import StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType, OrgType
from packly.modules.identity.repository import ControlFilter
from packly.modules.identity.schemas import (
    AdminOrganizationDetail,
    AdminOrganizationRead,
    AuditEventRead,
    MemberRead,
    VerificationUpdate,
)
from packly.modules.identity.service import OrganizationNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/admin", tags=["Admin - Organizations"])

StaffReader = Annotated[StaffContext, Depends(StaffAccess(MembershipType.viewer))]
StaffMember = Annotated[StaffContext, Depends(StaffAccess(MembershipType.member))]


async def get_admin_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AdminService:
    return AdminService(session)


Service = Annotated[AdminService, Depends(get_admin_service)]

Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden: not staff, or staff role too low"},
    503: {"description": "service_unavailable"},
}
_404: Responses = {404: {"description": "not_found: no such tenant organization"}}
_400: Responses = {400: {"description": "invalid_cursor"}}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _mapped(exc: Exception) -> Exception:
    if isinstance(exc, OrganizationNotFoundError):
        return NotFound("organization")
    if is_db_unavailable(exc):
        logger.warning("Admin: database unavailable (%s)", type(exc).__name__)
        return service_unavailable()
    return exc


class _Cursor:
    """Adapter for ``encode_cursor``, which reads ``created_at`` and ``id``."""

    def __init__(self, created_at, id_):
        self.created_at, self.id = created_at, id_


@router.get(
    "/organizations",
    response_model=Page[AdminOrganizationRead],
    responses={**_COMMON, **_400},
)
async def list_organizations(
    response: Response,
    staff: StaffReader,
    service: Service,
    type: OrgType | None = None,
    verified: bool | None = None,
    control: ControlFilter | None = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[AdminOrganizationRead]:
    """Tenant directory (buyer and factory organizations), newest first. Not
    audited (O6). ``type=staff`` lists nothing: the staff organization is
    not a tenant. ``control`` keeps the accounts that need attention:
    suspended, blocked, or by the state of their subscription."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.list_tenants_page(
            org_type=type,
            verified=verified,
            control=control,
            after=cursor,
            limit=limit + 1,
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    page = rows[:limit]
    _no_store(response)
    return Page[AdminOrganizationRead](
        items=[service.directory_item(org, count) for org, count in page],
        next_cursor=encode_cursor(page[-1][0]) if len(rows) > limit else None,
    )


@router.get(
    "/organizations/{org_id}",
    response_model=AdminOrganizationDetail,
    responses={**_COMMON, **_404},
)
async def get_organization(
    org_id: uuid.UUID, response: Response, staff: StaffReader, service: Service
) -> AdminOrganizationDetail:
    """One tenant organization. Audited (``admin.organization.viewed``); the
    event is committed before the data is returned."""
    try:
        detail = await service.organization_detail(staff.user_id, org_id)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return detail


@router.get(
    "/organizations/{org_id}/members",
    response_model=Page[MemberRead],
    responses={**_COMMON, **_404, **_400},
)
async def list_organization_members(
    org_id: uuid.UUID,
    response: Response,
    staff: StaffReader,
    service: Service,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[MemberRead]:
    """A tenant's members (name, email, role; never the phone). Audited
    (``admin.organization.members_viewed``), one event per request."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.organization_members_page(
            staff.user_id, org_id, after=cursor, limit=limit + 1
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


@router.put(
    "/organizations/{org_id}/verification",
    response_model=AdminOrganizationRead,
    deprecated=True,  # Phase 4: buyer orgs only; factories use the workflow
    dependencies=[Depends(admin_flood_limit)],
    responses={
        **_COMMON,
        **_404,
        422: {"description": "validation_error (also for unknown fields)"},
        429: {"description": "rate_limited, with Retry-After (30/minute per address)"},
    },
)
async def set_verification(
    org_id: uuid.UUID,
    data: VerificationUpdate,
    response: Response,
    staff: StaffMember,
    service: Service,
) -> AdminOrganizationRead:
    """Staff member and above. Recorded as
    ``organization.verification_changed``; the same value changes nothing.

    Deprecated (Phase 4): buyer organizations only. A factory organization
    answers 409 ``verification_workflow_required``."""
    try:
        item = await service.set_verification(staff.user_id, org_id, data.verified)
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    _no_store(response)
    return item


@router.get(
    "/audit-events",
    response_model=Page[AuditEventRead],
    responses={**_COMMON, **_400},
)
async def list_audit_events(
    response: Response,
    staff: StaffReader,
    service: Service,
    organization_id: uuid.UUID | None = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[AuditEventRead]:
    """The audit trail, newest first, optionally for one organization."""
    cursor = decode_cursor(after) if after else None
    try:
        rows = await service.list_audit_events_page(
            organization_id=organization_id, after=cursor, limit=limit + 1
        )
    except Exception as exc:
        mapped = _mapped(exc)
        if mapped is exc:
            raise
        raise mapped from None
    page = rows[:limit]
    _no_store(response)
    return Page[AuditEventRead](
        items=[
            AuditEventRead(
                id=e.id,
                occurred_at=e.occurred_at,
                actor_type=e.actor_type,  # type: ignore[arg-type]
                actor_user_id=e.actor_user_id,
                organization_id=e.organization_id,
                action=e.action,
                target_type=e.target_type,
                target_id=e.target_id,
                target_user_id=e.target_user_id,
                metadata=e.event_metadata,
            )
            for e in page
        ],
        next_cursor=(
            encode_cursor(_Cursor(page[-1].occurred_at, page[-1].id))
            if len(rows) > limit
            else None
        ),
    )
