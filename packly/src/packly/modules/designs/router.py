"""``/v1/organizations/{org_id}/designs``: the buyer's packaging designs.

Buyer organizations only; everyone else gets the same 404. Viewers read,
members and owners write. A save names the version it started from, so two
people editing one design never overwrite each other silently. Factories never
read a design here: they receive the file attached to a request for quotation.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select

from packly.core import user_limits
from packly.core.errors import AppError, NotFound
from packly.core.pagination import paginate
from packly.core.protection import require_quota
from packly.modules.designs.models import PackagingDesign
from packly.modules.designs.schemas import (
    DesignPage,
    DesignRead,
    DesignReplace,
    DesignWrite,
)
from packly.modules.sourcing.deps import BuyerMember, BuyerViewer, Db

router = APIRouter(prefix="/v1/organizations/{org_id}/designs", tags=["Designs"])

MAX_DESIGNS = 200
# The editor saves by itself a moment after each change.
DESIGN_WRITE = (user_limits.Window("hour", 1200, 3600),)

Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden"},
    404: {"description": "not_found"},
}
_WRITE: Responses = {
    **_COMMON,
    409: {"description": "version_mismatch / design_limit_reached"},
    422: {"description": "validation_error"},
    429: {"description": "quota_exceeded"},
}


async def _get(
    db: Db, org_id: uuid.UUID, design_id: uuid.UUID, *, lock: bool = False
) -> PackagingDesign:
    query = select(PackagingDesign).where(
        PackagingDesign.id == design_id, PackagingDesign.organization_id == org_id
    )
    if lock:
        query = query.with_for_update()
    found = await db.scalar(query)
    if found is None:
        raise NotFound("design")
    return found


def _read(design: PackagingDesign) -> DesignRead:
    return DesignRead.model_validate(design, from_attributes=True)


@router.get("", response_model=DesignPage, responses=_COMMON)
async def list_designs(
    ctx: BuyerViewer,
    db: Db,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DesignPage:
    page = await paginate(
        db,
        select(PackagingDesign).where(PackagingDesign.organization_id == ctx.org_id),
        PackagingDesign,
        after=after,
        limit=limit,
    )
    return DesignPage(
        items=[_read(d) for d in page.items], next_cursor=page.next_cursor
    )


@router.post("", response_model=DesignRead, status_code=201, responses=_WRITE)
async def create_design(data: DesignWrite, ctx: BuyerMember, db: Db) -> DesignRead:
    await require_quota("design_write", ctx.user_id, DESIGN_WRITE)
    count = await db.scalar(
        select(func.count())
        .select_from(PackagingDesign)
        .where(PackagingDesign.organization_id == ctx.org_id)
    )
    if (count or 0) >= MAX_DESIGNS:
        raise AppError("design_limit_reached", "Too many saved designs.", 409)
    design = PackagingDesign(
        organization_id=ctx.org_id,
        created_by=ctx.user_id,
        name=data.name,
        document=data.document.model_dump(mode="json"),
    )
    db.add(design)
    await db.commit()
    await db.refresh(design)
    return _read(design)


@router.get("/{design_id}", response_model=DesignRead, responses=_COMMON)
async def get_design(design_id: uuid.UUID, ctx: BuyerViewer, db: Db) -> DesignRead:
    return _read(await _get(db, ctx.org_id, design_id))


@router.put("/{design_id}", response_model=DesignRead, responses=_WRITE)
async def replace_design(
    design_id: uuid.UUID, data: DesignReplace, ctx: BuyerMember, db: Db
) -> DesignRead:
    await require_quota("design_write", ctx.user_id, DESIGN_WRITE)
    design = await _get(db, ctx.org_id, design_id, lock=True)
    if design.version != data.version:
        raise AppError("version_mismatch", "The design changed; reload it.", 409)
    design.name = data.name
    design.document = data.document.model_dump(mode="json")
    design.version += 1
    await db.commit()
    await db.refresh(design)
    return _read(design)


@router.delete("/{design_id}", status_code=204, responses=_COMMON)
async def delete_design(design_id: uuid.UUID, ctx: BuyerMember, db: Db) -> Response:
    await db.delete(await _get(db, ctx.org_id, design_id, lock=True))
    await db.commit()
    return Response(status_code=204)
