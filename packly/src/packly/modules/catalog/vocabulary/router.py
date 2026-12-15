"""Vocabulary routes (technical design 4.1 and 4.2; PD-13, PD-14).

* ``GET /v1/vocabulary``: every list with labels and ``active``, and the
  unit lists, for any signed-in user.
* ``/v1/admin/vocabulary``: staff viewers read; staff owners write (PD-14).
  There is no delete route, and codes cannot be changed (the update body has
  no ``code`` field, so sending one is a 422).
"""

import builtins
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.modules.catalog.schemas import StrictIn
from packly.modules.catalog.units import UNIT_LABELS_AR, LeadTimeUnit, MoqUnit
from packly.modules.catalog.vocabulary import service
from packly.modules.catalog.vocabulary.models import VocabularyValue
from packly.modules.identity.deps import CurrentPrincipal, StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType

router = APIRouter(prefix="/v1/vocabulary", tags=["Vocabulary"])
admin_router = APIRouter(prefix="/v1/admin/vocabulary", tags=["Admin - Vocabulary"])

Db = Annotated[AsyncSession, Depends(get_db)]
StaffReader = Annotated[StaffContext, Depends(StaffAccess(MembershipType.viewer))]
StaffOwner = Annotated[StaffContext, Depends(StaffAccess(MembershipType.owner))]
ListName = Literal[
    "governorate",
    "packaging_type",
    "product_type",
    "material",
    "printing_method",
    "finish",
    "service",
]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Aliases = Annotated[list[Label], Field(max_length=20)]


class VocabularyItem(BaseModel):
    # Phase 5 (additive): RFQ items reference values by id (API contracts 2).
    id: uuid.UUID
    code: str
    label_ar: str
    label_en: str | None
    parent_code: str | None
    active: bool
    sort_order: int


class UnitItem(BaseModel):
    code: str
    label_ar: str


class VocabularyRead(BaseModel):
    lists: dict[str, list[VocabularyItem]]
    units: dict[str, list[UnitItem]]


class AdminVocabularyItem(VocabularyItem):
    list: str
    aliases: builtins.list[str]
    version: int
    updated_at: datetime


class AdminVocabularyPage(BaseModel):
    items: list[AdminVocabularyItem]


class VocabularyCreate(StrictIn):
    code: Code
    label_ar: Label
    label_en: Label | None = None
    parent_code: Code | None = None
    sort_order: int = Field(0, ge=0, le=32767)
    aliases: Aliases = Field(default_factory=list)


class VocabularyUpdate(StrictIn):
    non_nullable = frozenset({"label_ar", "sort_order", "active", "aliases"})

    version: int = Field(ge=1)
    label_ar: Label | None = None
    label_en: Label | None = None
    sort_order: int | None = Field(None, ge=0, le=32767)
    active: bool | None = None
    aliases: Aliases | None = None


class UnmappedItem(BaseModel):
    id: uuid.UUID
    source_table: str
    source_column: str
    row_id: uuid.UUID
    original_text: str
    list: str | None
    migrated_at: datetime


class UnmappedPage(BaseModel):
    items: list[UnmappedItem]
    next_cursor: str | None


class MapLegacy(StrictIn):
    value_id: uuid.UUID


def _item(v: VocabularyValue, codes: dict[uuid.UUID, str]) -> VocabularyItem:
    return VocabularyItem(
        id=v.id,
        code=v.code,
        label_ar=v.label_ar,
        label_en=v.label_en,
        parent_code=codes.get(v.parent_id) if v.parent_id else None,
        active=v.active,
        sort_order=v.sort_order,
    )


def _admin_item(v: VocabularyValue, codes: dict[uuid.UUID, str]) -> AdminVocabularyItem:
    return AdminVocabularyItem(
        **_item(v, codes).model_dump(),
        list=v.list_name,
        aliases=list(v.aliases),
        version=v.version,
        updated_at=v.updated_at,
    )


async def _codes(db: AsyncSession) -> dict[uuid.UUID, str]:
    return {v.id: v.code for v in await service.values_of(db, "packaging_type")}


@router.get("", response_model=VocabularyRead)
async def read_vocabulary(
    _: CurrentPrincipal, db: Db, response: Response
) -> VocabularyRead:
    values = await service.all_values(db)
    codes = {v.id: v.code for v in values}
    lists: dict[str, list[VocabularyItem]] = {}
    for v in values:
        lists.setdefault(v.list_name, []).append(_item(v, codes))
    units = {
        "moq": [
            UnitItem(code=u.value, label_ar=UNIT_LABELS_AR["moq"][u.value])
            for u in MoqUnit
        ],
        "lead_time": [
            UnitItem(code=u.value, label_ar=UNIT_LABELS_AR["lead_time"][u.value])
            for u in LeadTimeUnit
        ],
    }
    response.headers["Cache-Control"] = "private, max-age=300"
    return VocabularyRead(lists=lists, units=units)


@admin_router.get("/unmapped", response_model=UnmappedPage)
async def list_unmapped(
    _: StaffReader,
    db: Db,
    after: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> UnmappedPage:
    rows, cursor = await service.unmapped_page(db, after=after, limit=limit)
    return UnmappedPage(
        items=[
            UnmappedItem(
                id=r.id,
                source_table=r.source_table,
                source_column=r.source_column,
                row_id=r.row_id,
                original_text=r.original_text,
                list=(
                    service.LEGACY_TARGETS.get((r.source_table, r.source_column))
                    or (None,)
                )[0],
                migrated_at=r.migrated_at,
            )
            for r in rows
        ],
        next_cursor=cursor,
    )


@admin_router.post("/unmapped/{archive_id}/map", status_code=204)
async def map_unmapped(
    archive_id: uuid.UUID, data: MapLegacy, staff: StaffOwner, db: Db
) -> Response:
    try:
        await service.map_legacy(db, staff.user_id, archive_id, data.value_id)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return Response(status_code=204)


@admin_router.get("/{list_name}", response_model=AdminVocabularyPage)
async def admin_list(
    list_name: ListName, _: StaffReader, db: Db
) -> AdminVocabularyPage:
    codes = await _codes(db)
    return AdminVocabularyPage(
        items=[_admin_item(v, codes) for v in await service.values_of(db, list_name)]
    )


@admin_router.post("/{list_name}", response_model=AdminVocabularyItem, status_code=201)
async def admin_create(
    list_name: ListName, data: VocabularyCreate, staff: StaffOwner, db: Db
) -> AdminVocabularyItem:
    try:
        value = await service.create_value(
            db,
            staff.user_id,
            list_name,
            code=data.code,
            label_ar=data.label_ar,
            label_en=data.label_en,
            parent_code=data.parent_code,
            sort_order=data.sort_order,
            aliases=list(dict.fromkeys(data.aliases)),
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    await db.refresh(value)
    return _admin_item(value, await _codes(db))


@admin_router.patch("/{list_name}/{value_id}", response_model=AdminVocabularyItem)
async def admin_update(
    list_name: ListName,
    value_id: uuid.UUID,
    data: VocabularyUpdate,
    staff: StaffOwner,
    db: Db,
) -> AdminVocabularyItem:
    changes = data.model_dump(exclude_unset=True, exclude={"version"})
    if "aliases" in changes:
        changes["aliases"] = list(dict.fromkeys(changes["aliases"]))
    try:
        value = await service.update_value(
            db,
            staff.user_id,
            list_name,
            value_id,
            version=data.version,
            changes=changes,
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    await db.refresh(value)
    return _admin_item(value, await _codes(db))
