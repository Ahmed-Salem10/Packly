"""``/v1/organizations/{org_id}/designs``: the buyer's packaging designs.

Buyer organizations only; everyone else gets the same 404. Viewers read,
members and owners write. A save names the version it started from, so two
people editing one design never overwrite each other silently. Factories never
read a design here: they receive the file attached to a request for quotation,
with the name and number of the frozen version it was made from.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from packly.core import user_limits
from packly.core.errors import AppError, NotFound
from packly.core.pagination import paginate
from packly.core.protection import require_quota
from packly.modules.designs import service
from packly.modules.designs.models import (
    BrandKit,
    DesignVersion,
    PackagingDesign,
    RfqDesign,
)
from packly.modules.designs.schemas import (
    BrandKitContent,
    BrandKitRead,
    BrandKitWrite,
    DesignCreate,
    DesignKind,
    DesignPage,
    DesignRead,
    DesignReplace,
    DesignStats,
    VersionCreate,
    VersionList,
    VersionRead,
    VersionRestore,
    VersionSummary,
)
from packly.modules.files import router as files_router
from packly.modules.sourcing.deps import BuyerMember, BuyerViewer, Db
from packly.modules.sourcing.models import Quotation, Rfq

router = APIRouter(prefix="/v1/organizations/{org_id}/designs", tags=["Designs"])
brand_router = APIRouter(
    prefix="/v1/organizations/{org_id}/brand-kit", tags=["Designs"]
)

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


def _check(design: PackagingDesign, version: int) -> None:
    if design.version != version:
        raise AppError("version_mismatch", "The design changed; reload it.", 409)


def _read(design: PackagingDesign) -> DesignRead:
    return DesignRead.model_validate(design, from_attributes=True)


@router.get("", response_model=DesignPage, responses=_COMMON)
async def list_designs(
    ctx: BuyerViewer,
    db: Db,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    kind: DesignKind = "design",
) -> DesignPage:
    page = await paginate(
        db,
        select(PackagingDesign).where(
            PackagingDesign.organization_id == ctx.org_id, PackagingDesign.kind == kind
        ),
        PackagingDesign,
        after=after,
        limit=limit,
    )
    return DesignPage(
        items=[_read(d) for d in page.items], next_cursor=page.next_cursor
    )


@router.post("", response_model=DesignRead, status_code=201, responses=_WRITE)
async def create_design(data: DesignCreate, ctx: BuyerMember, db: Db) -> DesignRead:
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
        kind=data.kind,
        name=data.name,
        document=data.document.model_dump(mode="json"),
    )
    db.add(design)
    await db.commit()
    await db.refresh(design)
    return _read(design)


@router.get("/stats", response_model=DesignStats, responses=_COMMON)
async def design_stats(ctx: BuyerViewer, db: Db) -> DesignStats:
    """Counted from the organization's own rows; nothing is tracked for it."""
    mine = PackagingDesign.organization_id == ctx.org_id
    designs = mine & (PackagingDesign.kind == "design")
    product = PackagingDesign.document["product"].astext
    products = await db.execute(
        select(product, func.count()).where(designs).group_by(product)
    )
    counts = {str(code): int(n) for code, n in products}

    async def count(query: Any) -> int:
        return int(await db.scalar(query) or 0)

    # A draft is not sent yet.
    sent = (
        select(RfqDesign.rfq_id)
        .join(Rfq, Rfq.id == RfqDesign.rfq_id)
        .where(RfqDesign.buyer_org_id == ctx.org_id, Rfq.status != "draft")
    )
    return DesignStats(
        designs=sum(counts.values()),
        templates=await count(
            select(func.count())
            .select_from(PackagingDesign)
            .where(mine, PackagingDesign.kind == "template")
        ),
        edited_last_30_days=await count(
            select(func.count())
            .select_from(PackagingDesign)
            .where(
                designs,
                PackagingDesign.updated_at > func.now() - text("interval '30 days'"),
            )
        ),
        sent=await count(
            select(func.count(func.distinct(RfqDesign.version_id)))
            .join(Rfq, Rfq.id == RfqDesign.rfq_id)
            .where(RfqDesign.buyer_org_id == ctx.org_id, Rfq.status != "draft")
        ),
        rfqs_with_design=await count(
            select(func.count()).select_from(sent.distinct().subquery())
        ),
        offers_on_designs=await count(
            select(func.count())
            .select_from(Quotation)
            .where(Quotation.rfq_id.in_(sent), Quotation.status == "submitted")
        ),
        products=counts,
    )


@router.get("/versions/{version_id}", response_model=VersionRead, responses=_COMMON)
async def get_design_version(
    version_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> VersionRead:
    version = await service.get_version(db, ctx.org_id, version_id)
    return VersionRead.model_validate(version, from_attributes=True)


@router.get("/{design_id}/versions", response_model=VersionList, responses=_COMMON)
async def list_design_versions(
    design_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> VersionList:
    """Newest first, without the documents."""
    await _get(db, ctx.org_id, design_id)
    columns = (getattr(DesignVersion, name) for name in VersionSummary.model_fields)
    rows = await db.execute(
        select(*columns)
        .where(DesignVersion.design_id == design_id)
        .order_by(DesignVersion.number.desc())
    )
    return VersionList(
        items=[VersionSummary.model_validate(r, from_attributes=True) for r in rows]
    )


@router.post(
    "/{design_id}/versions",
    response_model=VersionSummary,
    status_code=201,
    responses=_WRITE,
)
async def create_design_version(
    design_id: uuid.UUID, data: VersionCreate, ctx: BuyerMember, db: Db
) -> VersionSummary:
    await require_quota("design_write", ctx.user_id, DESIGN_WRITE)
    design = await _get(db, ctx.org_id, design_id, lock=True)
    _check(design, data.version)
    version = await service.freeze(db, design, ctx.user_id, data.kind, data.label)
    await db.commit()
    await db.refresh(version)
    return VersionSummary.model_validate(version, from_attributes=True)


@router.post("/{design_id}/restore", response_model=DesignRead, responses=_WRITE)
async def restore_design_version(
    design_id: uuid.UUID, data: VersionRestore, ctx: BuyerMember, db: Db
) -> DesignRead:
    """Go back to a version. What it replaces is kept first."""
    await require_quota("design_write", ctx.user_id, DESIGN_WRITE)
    design = await _get(db, ctx.org_id, design_id, lock=True)
    _check(design, data.version)
    version = await service.get_version(db, ctx.org_id, data.version_id)
    if version.design_id != design.id:
        raise NotFound("design_version")
    await service.freeze(db, design, ctx.user_id, "auto")
    design.name = version.name
    design.document = version.document
    design.version += 1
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
    _check(design, data.version)
    await service.checkpoint(db, design, ctx.user_id)
    design.name = data.name
    design.document = data.document.model_dump(mode="json")
    design.version += 1
    await db.commit()
    await db.refresh(design)
    return _read(design)


@router.delete("/{design_id}", status_code=204, responses=_COMMON)
async def delete_design(design_id: uuid.UUID, ctx: BuyerMember, db: Db) -> Response:
    design = await _get(db, ctx.org_id, design_id, lock=True)
    await service.forget_unused_versions(db, design.id)
    await db.delete(design)
    await db.commit()
    return Response(status_code=204)


@brand_router.get("", response_model=BrandKitRead, responses=_COMMON)
async def get_brand_kit(ctx: BuyerViewer, db: Db) -> BrandKitRead:
    kit = await db.get(BrandKit, ctx.org_id)
    if kit is None:
        return BrandKitRead(version=0, kit=BrandKitContent())
    return BrandKitRead.model_validate(kit, from_attributes=True)


@brand_router.put("", response_model=BrandKitRead, responses=_WRITE)
async def replace_brand_kit(
    data: BrandKitWrite, ctx: BuyerMember, db: Db
) -> BrandKitRead:
    await require_quota("design_write", ctx.user_id, DESIGN_WRITE)
    mismatch = AppError("version_mismatch", "The brand kit changed; reload it.", 409)
    content = data.kit.model_dump(mode="json")
    kit = await db.scalar(
        select(BrandKit).where(BrandKit.organization_id == ctx.org_id).with_for_update()
    )
    if kit is None:
        if data.version != 0:
            raise mismatch
        # Two first saves at once: the second finds the row and is refused.
        made = await db.scalar(
            insert(BrandKit)
            .values(organization_id=ctx.org_id, version=1, kit=content)
            .on_conflict_do_nothing()
            .returning(BrandKit.version)
        )
        if made is None:
            raise mismatch
        await db.commit()
        return BrandKitRead(version=1, kit=data.kit)
    if kit.version != data.version:
        raise mismatch
    kit.kit = content
    kit.version += 1
    await db.commit()
    return BrandKitRead(version=data.version + 1, kit=data.kit)


if service.refuse_used_file_delete not in files_router.DELETE_HOOKS:
    files_router.DELETE_HOOKS.append(service.refuse_used_file_delete)
