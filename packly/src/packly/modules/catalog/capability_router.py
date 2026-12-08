"""``/v1/organizations/{org_id}/factory/capabilities`` and ``.../overview``
(Phase 4, Step 4.2; technical design 4.1; requirements R-CAP, R-DASH).

Access is ``FactoryOrgAccess`` (outsiders, buyer and staff orgs: the same
404). Viewers read; members write. A capability of another organization's
factory is the same 404 as an unknown id (R-ISO). Writes run under the
organization lock (role re-checked), then the factory row lock, so the
count limit (PD-15) holds under concurrency.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.idempotency import IdemContext, idempotency
from packly.core.pagination import Page, PageParams, paginate
from packly.core.protection import require_quota
from packly.modules.catalog import capabilities, profile
from packly.modules.catalog.factory_router import (
    Member,
    ValueRef,
    Viewer,
    _plain,
    _ref,
)
from packly.modules.catalog.models import Capability, Factory
from packly.modules.catalog.schemas import StrictIn
from packly.modules.catalog.units import DAYS_PER_UNIT, LeadTimeUnit, MoqUnit

router = APIRouter(prefix="/v1/organizations/{org_id}/factory", tags=["Factory"])
Db = Annotated[AsyncSession, Depends(get_db)]
IdemDep = Annotated[IdemContext, Depends(idempotency)]
PageDep = Annotated[PageParams, Depends()]

CAPABILITY_WRITE = (user_limits.Window("hour", 600, 3600),)

Code = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Codes = Annotated[list[Code], Field(max_length=30)]
Summary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Moq = Annotated[int, Field(ge=1, le=100_000_000)]
LeadTime = Annotated[int, Field(ge=1, le=3650)]
SizeMm = Annotated[int, Field(ge=1, le=10_000)]
SortOrder = Annotated[int, Field(ge=0, le=10_000)]
Offering = Literal["product", "service"]


class _CapabilityFields(StrictIn):
    @field_validator("summary", check_fields=False)
    @classmethod
    def _summary(cls, v: str | None) -> str | None:
        return _plain(v, multiline=True)

    @field_validator("materials", "printing_methods", "finishes", check_fields=False)
    @classmethod
    def _dedupe(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else list(dict.fromkeys(v))


class CapabilityWrite(_CapabilityFields):
    offering: Offering = "product"
    packaging_type: Code
    product_type: Code | None = None
    summary: Summary
    moq: Moq
    moq_unit: MoqUnit = MoqUnit.piece
    lead_time: LeadTime
    lead_time_unit: LeadTimeUnit = LeadTimeUnit.day
    materials: Codes = Field(default_factory=list)
    printing_methods: Codes = Field(default_factory=list)
    finishes: Codes = Field(default_factory=list)
    size_min_mm: SizeMm | None = None
    size_max_mm: SizeMm | None = None
    sort_order: SortOrder = 0


class CapabilityPatch(_CapabilityFields):
    non_nullable = frozenset(
        {
            "offering",
            "packaging_type",
            "summary",
            "moq",
            "moq_unit",
            "lead_time",
            "lead_time_unit",
            "materials",
            "printing_methods",
            "finishes",
            "sort_order",
        }
    )

    version: int = Field(ge=1)
    offering: Offering | None = None
    packaging_type: Code | None = None
    product_type: Code | None = None
    summary: Summary | None = None
    moq: Moq | None = None
    moq_unit: MoqUnit | None = None
    lead_time: LeadTime | None = None
    lead_time_unit: LeadTimeUnit | None = None
    materials: Codes | None = None
    printing_methods: Codes | None = None
    finishes: Codes | None = None
    size_min_mm: SizeMm | None = None
    size_max_mm: SizeMm | None = None
    sort_order: SortOrder | None = None


class CapabilityRead(BaseModel):
    id: uuid.UUID
    offering: str
    packaging_type: ValueRef | None
    product_type: ValueRef | None
    summary: str
    moq: int
    moq_unit: str
    lead_time: int
    lead_time_unit: str
    lead_days: int
    materials: list[ValueRef]
    printing_methods: list[ValueRef]
    finishes: list[ValueRef]
    size_min_mm: int | None
    size_max_mm: int | None
    sort_order: int
    needs_mapping: bool
    version: int
    created_at: datetime
    updated_at: datetime


def read_capability(c: Capability) -> CapabilityRead:
    def refs(list_name: str) -> list[ValueRef]:
        return [r for v in c.values_in(list_name) if (r := _ref(v))]

    return CapabilityRead(
        id=c.id,
        offering=c.offering,
        packaging_type=_ref(c.packaging_type_value),
        product_type=_ref(c.product_type_value),
        summary=c.summary,
        moq=c.moq,
        moq_unit=c.moq_unit,
        lead_time=capabilities.lead_time(c),
        lead_time_unit=c.lead_time_unit,
        lead_days=c.lead_days,
        materials=refs("material"),
        printing_methods=refs("printing_method"),
        finishes=refs("finish"),
        size_min_mm=c.size_min_mm,
        size_max_mm=c.size_max_mm,
        sort_order=c.sort_order,
        needs_mapping=c.needs_mapping,
        version=c.version,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


_ERRORS: dict[int | str, dict] = {
    403: {"description": "forbidden"},
    404: {"description": "not_found / factory_profile_missing"},
    409: {"description": "version_mismatch / capability_limit_reached"},
    422: {
        "description": "validation / vocabulary_unknown / vocabulary_inactive / "
        "vocabulary_mismatch / invalid_size_range"
    },
}


async def _resolve(db: AsyncSession, fields: dict, current: Capability | None) -> dict:
    """API fields to model attributes and join lists (all codes resolved)."""
    out: dict = {}
    if "packaging_type" in fields or "product_type" in fields:
        packaging_raw = fields.get("packaging_type")
        if packaging_raw is None:
            assert current is not None  # creation requires packaging_type
            packaging_value = current.packaging_type_value
            if packaging_value is None:  # still waiting for staff mapping
                raise AppError(
                    "packaging_type_required",
                    "Choose the packaging type first.",
                    422,
                )
            packaging_raw = packaging_value.code
        product_raw = (
            fields.get("product_type")
            if "product_type" in fields
            else (
                current.product_type_value.code
                if current and current.product_type_value
                else None
            )
        )
        packaging, product = await capabilities.resolve_kind(
            db, packaging_type=packaging_raw, product_type=product_raw, current=current
        )
        out["packaging_type_id"] = packaging.id
        out["product_type_id"] = product.id if product else None
    for field, list_name in capabilities.VALUE_FIELDS.items():
        if field in fields:
            out[list_name] = await capabilities.resolve_values(
                db, field, fields[field], current=current
            )
    if "lead_time" in fields or "lead_time_unit" in fields:
        unit = LeadTimeUnit(
            fields.get("lead_time_unit")
            or (current.lead_time_unit if current else LeadTimeUnit.day)
        )
        amount = fields.get("lead_time") or (
            capabilities.lead_time(current) if current else 1
        )
        days = amount * DAYS_PER_UNIT[unit]
        if days > 3650:
            raise AppError(
                "invalid_lead_time", "The lead time cannot exceed 3650 days.", 422
            )
        out["lead_days"] = days
        out["lead_time_unit"] = unit.value
    for key in (
        "offering",
        "summary",
        "moq",
        "moq_unit",
        "size_min_mm",
        "size_max_mm",
        "sort_order",
    ):
        if key in fields:
            value = fields[key]
            out[key] = value.value if hasattr(value, "value") else value
    low = out.get("size_min_mm", current.size_min_mm if current else None)
    high = out.get("size_max_mm", current.size_max_mm if current else None)
    if low is not None and high is not None and low > high:
        raise capabilities.size_order()
    return out


async def _factory_id(db: AsyncSession, org_id: uuid.UUID) -> uuid.UUID:
    factory_id = await db.scalar(select(Factory.id).where(Factory.org_id == org_id))
    if factory_id is None:
        raise profile.profile_missing()
    return factory_id


@router.get("/capabilities", response_model=Page[CapabilityRead], responses=_ERRORS)
async def list_capabilities(ctx: Viewer, db: Db, params: PageDep) -> Page:
    factory_id = await _factory_id(db, ctx.org_id)
    page = await paginate(
        db,
        select(Capability).where(Capability.factory_id == factory_id),
        Capability,
        after=params.after,
        limit=params.limit,
    )
    return Page(
        items=[read_capability(c) for c in page.items], next_cursor=page.next_cursor
    )


@router.post(
    "/capabilities",
    response_model=CapabilityRead,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
)
async def create_capability(
    data: CapabilityWrite, ctx: Member, db: Db, idem: IdemDep
) -> JSONResponse:
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        await require_quota("factory_capability_write", ctx.user_id, CAPABILITY_WRITE)
        factory = await profile.lock_member_factory(db, ctx.org_id, ctx.user_id)
        await capabilities.ensure_below_limit(db, factory.id)
        resolved = await _resolve(db, data.model_dump(), None)
        capability, _ = await capabilities.write(
            db,
            factory_id=factory.id,
            capability=None,
            actor_id=ctx.user_id,
            resolved=resolved,
        )
        capabilities.record(
            db,
            "capability.created",
            capability.id,
            ctx.user_id,
            ctx.org_id,
            source="factory",
        )
        body = read_capability(capability)
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_201_CREATED, body)


@router.patch(
    "/capabilities/{capability_id}",
    response_model=CapabilityRead,
    responses=_ERRORS,
)
async def update_capability(
    capability_id: uuid.UUID, data: CapabilityPatch, ctx: Member, db: Db
) -> CapabilityRead:
    await require_quota("factory_capability_write", ctx.user_id, CAPABILITY_WRITE)
    changes = data.model_dump(exclude_unset=True)
    version = changes.pop("version")
    try:
        factory = await profile.lock_member_factory(db, ctx.org_id, ctx.user_id)
        capability = await capabilities.lock_capability(db, capability_id, factory.id)
        if capability.version != version:
            raise capabilities.version_mismatch()
        resolved = await _resolve(db, changes, capability)
        updated, changed = await capabilities.write(
            db,
            factory_id=factory.id,
            capability=capability,
            actor_id=ctx.user_id,
            resolved=resolved,
        )
        if changed:
            capabilities.record(
                db,
                "capability.updated",
                updated.id,
                ctx.user_id,
                ctx.org_id,
                source="factory",
                fields=changed,
            )
        body = read_capability(updated)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return body


@router.delete(
    "/capabilities/{capability_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
)
async def delete_capability(
    capability_id: uuid.UUID,
    ctx: Member,
    db: Db,
    version: Annotated[int, Query(ge=1)],
) -> None:
    """``version`` is a query parameter here: a DELETE carries no body."""
    await require_quota("factory_capability_write", ctx.user_id, CAPABILITY_WRITE)
    try:
        factory = await profile.lock_member_factory(db, ctx.org_id, ctx.user_id)
        capability = await capabilities.lock_capability(db, capability_id, factory.id)
        if capability.version != version:
            raise capabilities.version_mismatch()
        await db.delete(capability)
        await db.flush()
        capabilities.record(
            db,
            "capability.deleted",
            capability_id,
            ctx.user_id,
            ctx.org_id,
            source="factory",
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise


# ───────────────────────── Overview (dashboard data, R-DASH) ─────────────────
class CompletenessItem(BaseModel):
    item: str
    required: bool
    done: bool


class MoqRange(BaseModel):
    unit: str
    min: int
    max: int


class CapabilitySummary(BaseModel):
    count: int
    packaging_types: list[ValueRef]
    moq_ranges: list[MoqRange]
    lead_days_min: int | None
    lead_days_max: int | None
    # Entries that use a deactivated value (the factory should replace it).
    inactive_value_entries: list[uuid.UUID]
    needs_mapping_entries: list[uuid.UUID]


class Overview(BaseModel):
    profile_exists: bool
    completeness: list[CompletenessItem]
    required_done: int
    required_total: int
    capabilities: CapabilitySummary
    actions: list[str]
    ready_to_submit: bool


async def build_overview(db: AsyncSession, org_id: uuid.UUID) -> Overview:
    factory = await profile.get_for_org(db, org_id)
    caps: list[Capability] = []
    values: dict[str, list] = {"governorate": [], "service": []}
    if factory is not None:
        caps = list(
            (
                await db.scalars(
                    select(Capability)
                    .where(Capability.factory_id == factory.id)
                    .order_by(Capability.sort_order, Capability.created_at)
                )
            ).all()
        )
        values = await profile.value_codes(db, factory.id)

    items = [
        CompletenessItem(item="basics", required=True, done=factory is not None),
        CompletenessItem(item="capability", required=True, done=bool(caps)),
        CompletenessItem(
            item="coverage",
            required=True,
            done=factory is not None
            and (factory.coverage_all or bool(values["governorate"])),
        ),
        CompletenessItem(
            item="description",
            required=False,
            done=bool(factory and factory.description),
        ),
        CompletenessItem(
            item="city_address",
            required=False,
            done=bool(factory and factory.city and factory.address),
        ),
        CompletenessItem(item="services", required=False, done=bool(values["service"])),
    ]
    for extend in OVERVIEW_ITEMS:
        items += await extend(db, org_id, factory)

    packaging: dict[uuid.UUID, ValueRef] = {}
    ranges: dict[str, list[int]] = {}
    inactive: list[uuid.UUID] = []
    unmapped: list[uuid.UUID] = []
    for c in caps:
        if c.packaging_type_value is not None:
            ref = _ref(c.packaging_type_value)
            assert ref is not None
            packaging.setdefault(c.packaging_type_value.id, ref)
        ranges.setdefault(c.moq_unit, []).append(c.moq)
        used = [c.packaging_type_value, c.product_type_value] + [
            r.value for r in c.value_rows
        ]
        if any(v is not None and not v.active for v in used):
            inactive.append(c.id)
        if c.needs_mapping:
            unmapped.append(c.id)
    lead = [c.lead_days for c in caps]
    summary = CapabilitySummary(
        count=len(caps),
        packaging_types=list(packaging.values()),
        moq_ranges=[
            MoqRange(unit=u, min=min(v), max=max(v)) for u, v in sorted(ranges.items())
        ],
        lead_days_min=min(lead) if lead else None,
        lead_days_max=max(lead) if lead else None,
        inactive_value_entries=inactive,
        needs_mapping_entries=unmapped,
    )
    required = [i for i in items if i.required]
    actions = [f"complete_{i.item}" for i in required if not i.done]
    if inactive:
        actions.append("replace_inactive_values")
    actions += [f"add_{i.item}" for i in items if not i.required and not i.done]
    return Overview(
        profile_exists=factory is not None,
        completeness=items,
        required_done=sum(i.done for i in required),
        required_total=len(required),
        capabilities=summary,
        actions=actions,
        ready_to_submit=all(i.done for i in required),
    )


# Later steps add completeness items (gallery, documents): (db, org, factory).
OVERVIEW_ITEMS: list = []


@router.get("/overview", response_model=Overview, responses=_ERRORS)
async def get_overview(ctx: Viewer, db: Db) -> Overview:
    return await build_overview(db, ctx.org_id)
