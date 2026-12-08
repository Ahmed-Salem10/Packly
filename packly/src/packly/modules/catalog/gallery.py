"""``/v1/organizations/{org_id}/factory/gallery`` (Phase 4, Step 4.3; R-GAL).

The gallery is an ordered list of the organization's own files: active,
PNG or JPEG, uploaded with ``purpose = gallery`` and, when a scanner is
required, scanned. The database binds every row to the factory's own
organization (composite FKs, M3); the service checks the rest. At most
``FACTORY_MAX_GALLERY_IMAGES`` entries (PD-15). A PUT replaces the whole
list under the organization and factory locks and is audited as a profile
update of the ``gallery`` field.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit, user_limits
from packly.core.config import get_settings
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.protection import require_quota
from packly.modules.catalog import profile
from packly.modules.catalog.capability_router import (
    OVERVIEW_ITEMS,
    CompletenessItem,
)
from packly.modules.catalog.factory_router import Member, Viewer
from packly.modules.catalog.models import Factory, FactoryGallery
from packly.modules.catalog.schemas import StrictIn
from packly.modules.files import router as files_router
from packly.modules.files.models import Files
from packly.modules.files.scanning import scanner_required

router = APIRouter(prefix="/v1/organizations/{org_id}/factory", tags=["Factory"])
Db = Annotated[AsyncSession, Depends(get_db)]

GALLERY_WRITE = (user_limits.Window("hour", 120, 3600),)
IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})


class GalleryWrite(StrictIn):
    version: int = Field(ge=1)  # the profile version (TD-4)
    file_ids: list[uuid.UUID] = Field(max_length=100)


class GalleryItem(BaseModel):
    file_id: uuid.UUID
    filename: str
    content_type: str
    position: int
    created_at: datetime


class GalleryRead(BaseModel):
    items: list[GalleryItem]
    version: int


def limit_reached() -> AppError:
    return AppError(
        "gallery_limit_reached", "The gallery already has the maximum images.", 409
    )


def purpose_mismatch() -> AppError:
    return AppError(
        "file_purpose_mismatch",
        "Only images uploaded for the gallery can be added to it.",
        422,
    )


def not_scanned() -> AppError:
    return AppError(
        "file_not_scanned", "This file was not scanned; upload it again.", 409
    )


async def read_gallery(db: AsyncSession, factory: Factory) -> GalleryRead:
    rows = (
        await db.execute(
            select(FactoryGallery, Files)
            .join(Files, Files.id == FactoryGallery.file_id)
            .where(
                FactoryGallery.factory_id == factory.id,
                Files.organization_id == factory.org_id,
            )
            .order_by(FactoryGallery.position)
        )
    ).all()
    return GalleryRead(
        items=[
            GalleryItem(
                file_id=f.id,
                filename=f.filename,
                content_type=f.content_type,
                position=g.position,
                created_at=f.created_at,
            )
            for g, f in rows
        ],
        version=factory.version,
    )


@router.get("/gallery", response_model=GalleryRead)
async def get_gallery(ctx: Viewer, db: Db) -> GalleryRead:
    factory = await profile.get_for_org(db, ctx.org_id)
    if factory is None:
        raise profile.profile_missing()
    return await read_gallery(db, factory)


@router.put(
    "/gallery",
    response_model=GalleryRead,
    responses={
        404: {"description": "factory_profile_missing / file_not_found"},
        409: {
            "description": "version_mismatch / gallery_limit_reached / file_not_scanned"
        },
        422: {"description": "validation / file_purpose_mismatch"},
    },
)
async def put_gallery(data: GalleryWrite, ctx: Member, db: Db) -> GalleryRead:
    ids = list(dict.fromkeys(data.file_ids))
    try:
        await require_quota("factory_gallery_write", ctx.user_id, GALLERY_WRITE)
        factory = await profile.lock_member_factory(db, ctx.org_id, ctx.user_id)
        if factory.version != data.version:
            raise profile.version_mismatch()
        if len(ids) > get_settings().factory_max_gallery_images:
            raise limit_reached()
        files = {
            f.id: f
            for f in (
                await db.scalars(
                    select(Files)
                    .where(
                        Files.id.in_(ids),
                        Files.organization_id == ctx.org_id,
                        Files.status == "active",
                    )
                    .with_for_update()
                )
            ).all()
        }
        for file_id in ids:
            found = files.get(file_id)
            if found is None:  # another org's file is the same 404
                raise files_router.not_found()
            if found.purpose != "gallery" or found.content_type not in IMAGE_TYPES:
                raise purpose_mismatch()
            if scanner_required() and found.scanned_at is None:
                raise not_scanned()
        current = list(
            (
                await db.scalars(
                    select(FactoryGallery.file_id)
                    .where(FactoryGallery.factory_id == factory.id)
                    .order_by(FactoryGallery.position)
                )
            ).all()
        )
        if current != ids:
            await db.execute(
                delete(FactoryGallery).where(FactoryGallery.factory_id == factory.id)
            )
            await db.flush()
            for position, file_id in enumerate(ids):
                db.add(
                    FactoryGallery(
                        factory_id=factory.id,
                        organization_id=ctx.org_id,
                        file_id=file_id,
                        position=position,
                    )
                )
            factory.version += 1
            factory.updated_by = ctx.user_id
            await db.flush()
            audit.record(
                db,
                action="factory.profile_updated",
                target_type="factory",
                target_id=factory.id,
                actor_user_id=ctx.user_id,
                organization_id=ctx.org_id,
                metadata={"source": "factory", "fields": ["gallery"]},
            )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    refreshed = await profile.get_for_org(db, ctx.org_id)
    assert refreshed is not None
    await db.refresh(refreshed)
    return await read_gallery(db, refreshed)


# ── hooks ──
async def _drop_deleted_file(db: AsyncSession, file_id: uuid.UUID) -> None:
    """A deleted file leaves the gallery in the delete's transaction."""
    await db.execute(delete(FactoryGallery).where(FactoryGallery.file_id == file_id))


files_router.DELETE_HOOKS.append(_drop_deleted_file)


async def _gallery_item(db: AsyncSession, org_id, factory) -> list[CompletenessItem]:
    has = False
    if factory is not None:
        has = (
            await db.scalar(
                select(FactoryGallery.file_id)
                .where(FactoryGallery.factory_id == factory.id)
                .limit(1)
            )
        ) is not None
    return [CompletenessItem(item="gallery", required=False, done=has)]


OVERVIEW_ITEMS.append(_gallery_item)
