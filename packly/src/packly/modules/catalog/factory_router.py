"""``/v1/organizations/{org_id}/factory``: the factory's own profile
(Phase 4, Step 4.1; technical design 4.1).

Access goes through ``FactoryOrgAccess``: membership of the organization in
the path and ``type = factory``. A non-member, a buyer organization or the
staff organization all answer the same 404 (R-ISO); a member below the
required role gets 403. Staff-only fields (``active``, ``response_rate``,
``avg_reply_min``) are neither accepted (422, ``extra="forbid"``) nor
returned.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db import get_db
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.protection import require_quota
from packly.modules.catalog import profile
from packly.modules.catalog.models import Factory, FactoryKind
from packly.modules.catalog.schemas import Name150, StrictIn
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
from packly.modules.identity.utils.phone import normalize_phone

router = APIRouter(prefix="/v1/organizations/{org_id}/factory", tags=["Factory"])
Db = Annotated[AsyncSession, Depends(get_db)]

# Writes per user (abuse bound, not a product limit: PD-15 keeps existing
# protections and makes limits explicit).
PROFILE_WRITE = (user_limits.Window("hour", 120, 3600),)


@dataclass(frozen=True)
class FactoryContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: MembershipType


def FactoryOrgAccess(
    min_role: MembershipType = MembershipType.viewer,
) -> Callable[..., Awaitable[FactoryContext]]:
    async def check(
        org_id: uuid.UUID,
        principal: CurrentPrincipal,
        db: Db,
    ) -> FactoryContext:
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
        if row is None or OrgType(row.type) != OrgType.factory:
            raise NotFound("organization")
        require_active(row.suspended_at, row.suspension_reason)
        role = MembershipType(row.role)
        if ROLE_RANK[role] < ROLE_RANK[min_role]:
            raise Forbidden("Insufficient role")
        return FactoryContext(user_id=principal.user_id, org_id=org_id, role=role)

    return check


Viewer = Annotated[FactoryContext, Depends(FactoryOrgAccess(MembershipType.viewer))]
Member = Annotated[FactoryContext, Depends(FactoryOrgAccess(MembershipType.member))]

Code = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
City = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Address = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
WorkforceBand = Literal["1_10", "11_50", "51_200", "201_500", "500_plus"]
_CONTROL = {chr(c) for c in range(32)} - {"\n"}


def _plain(value: str | None, *, multiline: bool = False) -> str | None:
    if value is None:
        return None
    bad = _CONTROL if multiline else _CONTROL | {"\n"}
    if any(ch in bad or ch == "\x7f" for ch in value):
        raise ValueError("control characters are not allowed")
    return value


class ProfileWrite(StrictIn):
    """The whole profile (PUT). ``version`` is required except on creation."""

    version: int | None = Field(None, ge=1)
    name: Name150
    governorate: Code
    wa_phone: str
    kind: FactoryKind
    city: City | None = None
    address: Address | None = None
    description: Description | None = None
    established_year: int | None = Field(None, ge=1800, le=2100)
    workforce_band: WorkforceBand | None = None
    coverage_all: bool = False
    coverage: list[Code] = Field(default_factory=list, max_length=27)
    services: list[Code] = Field(default_factory=list, max_length=20)

    @field_validator("wa_phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalize_phone(v)

    @field_validator("name", "city", "address")
    @classmethod
    def _single_line(cls, v: str | None) -> str | None:
        return _plain(v)

    @field_validator("description")
    @classmethod
    def _multi_line(cls, v: str | None) -> str | None:
        return _plain(v, multiline=True)


class ValueRef(BaseModel):
    code: str
    label_ar: str
    active: bool


class ProfileRead(BaseModel):
    id: uuid.UUID
    name: str
    governorate: ValueRef | None
    wa_phone: str
    kind: FactoryKind
    city: str | None
    address: str | None
    description: str | None
    established_year: int | None
    workforce_band: str | None
    coverage_all: bool
    coverage: list[ValueRef]
    services: list[ValueRef]
    # Phase 5 (additive): listed in the buyers' factory directory (PD5-40).
    rfq_listing: bool = False
    version: int
    created_at: datetime
    updated_at: datetime


def _ref(value) -> ValueRef | None:
    if value is None:
        return None
    return ValueRef(code=value.code, label_ar=value.label_ar, active=value.active)


async def read_profile(db: AsyncSession, factory: Factory) -> ProfileRead:
    values = await profile.value_codes(db, factory.id)
    return ProfileRead(
        id=factory.id,
        name=factory.name,
        governorate=_ref(factory.governorate_value),
        wa_phone=factory.wa_phone,
        kind=factory.kind,
        city=factory.city,
        address=factory.address,
        description=factory.description,
        established_year=factory.established_year,
        workforce_band=factory.workforce_band,
        coverage_all=factory.coverage_all,
        coverage=[r for v in values["governorate"] if (r := _ref(v))],
        services=[r for v in values["service"] if (r := _ref(v))],
        rfq_listing=factory.rfq_listing,
        version=factory.version,
        created_at=factory.created_at,
        updated_at=factory.updated_at,
    )


_ERRORS: dict[int | str, dict] = {
    403: {"description": "forbidden / verification_owner_required"},
    404: {"description": "not_found / factory_profile_missing"},
    409: {"description": "version_mismatch / phone_in_use / verification_field_locked"},
    422: {"description": "validation / vocabulary_unknown / vocabulary_inactive"},
}


@router.get("", response_model=ProfileRead, responses=_ERRORS)
async def get_profile(ctx: Viewer, db: Db) -> ProfileRead:
    factory = await profile.get_for_org(db, ctx.org_id)
    if factory is None:
        raise profile.profile_missing()
    return await read_profile(db, factory)


@router.put("", response_model=ProfileRead, responses=_ERRORS)
async def put_profile(data: ProfileWrite, ctx: Member, db: Db) -> ProfileRead:
    await require_quota("factory_profile_write", ctx.user_id, PROFILE_WRITE)
    try:
        await profile.save_profile(
            db,
            org_id=ctx.org_id,
            actor_id=ctx.user_id,
            actor_role=ctx.role.value,
            version=data.version,
            data=data.model_dump(exclude={"version"}),
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    refreshed = await profile.get_for_org(db, ctx.org_id)
    if refreshed is None:  # pragma: no cover - committed above
        raise AppError("factory_profile_missing", "Profile not found.", 404)
    await db.refresh(refreshed)
    return await read_profile(db, refreshed)
