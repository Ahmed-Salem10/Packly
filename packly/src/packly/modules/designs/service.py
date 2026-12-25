"""Design versions, the file guard and the counts behind the design tool."""

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import String, cast, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.errors import AppError, NotFound
from packly.modules.designs.models import (
    BrandKit,
    DesignVersion,
    PackagingDesign,
    RfqDesign,
)
from packly.modules.files.models import Files

# A save keeps the state it replaces once this much time has passed.
CHECKPOINT_AFTER = timedelta(minutes=10)
MAX_AUTO = 50
MAX_KEPT = 200


def fingerprint(name: str, document: dict[str, Any]) -> str:
    text = json.dumps(
        {"name": name, "document": document},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode()).hexdigest()


async def _latest(db: AsyncSession, design_id: uuid.UUID) -> DesignVersion | None:
    found: DesignVersion | None = await db.scalar(
        select(DesignVersion)
        .where(DesignVersion.design_id == design_id)
        .order_by(DesignVersion.number.desc())
        .limit(1)
    )
    return found


async def freeze(
    db: AsyncSession,
    design: PackagingDesign,
    user_id: uuid.UUID,
    kind: str,
    label: str | None = None,
) -> DesignVersion:
    """Copy the design as it is now. The caller holds the design's row lock,
    so numbers never repeat. An unchanged design is not copied twice."""
    latest = await _latest(db, design.id)
    sha = fingerprint(design.name, design.document)
    if (
        latest is not None
        and latest.sha256 == sha
        and not label
        and (kind != "submitted" or latest.kind == "submitted")
    ):
        return latest
    if kind != "auto":
        kept = await db.scalar(
            select(func.count())
            .select_from(DesignVersion)
            .where(DesignVersion.design_id == design.id, DesignVersion.kind != "auto")
        )
        if (kept or 0) >= MAX_KEPT:
            raise AppError(
                "design_version_limit_reached", "Too many kept versions.", 409
            )
    version = DesignVersion(
        organization_id=design.organization_id,
        design_id=design.id,
        number=latest.number + 1 if latest else 1,
        kind=kind,
        name=design.name,
        label=label or None,
        document=design.document,
        sha256=sha,
        created_by=user_id,
    )
    db.add(version)
    await db.flush()
    if kind == "auto":
        old = (
            select(DesignVersion.id)
            .where(DesignVersion.design_id == design.id, DesignVersion.kind == "auto")
            .where(~exists().where(RfqDesign.version_id == DesignVersion.id))
            .order_by(DesignVersion.number.desc())
            .offset(MAX_AUTO)
        )
        await db.execute(
            delete(DesignVersion)
            .where(DesignVersion.id.in_(old))
            .execution_options(synchronize_session=False)
        )
    return version


async def checkpoint(
    db: AsyncSession, design: PackagingDesign, user_id: uuid.UUID
) -> None:
    """Before a save overwrites the design: keep it if the last copy is old."""
    recent = await db.scalar(
        select(
            exists().where(
                DesignVersion.design_id == design.id,
                DesignVersion.created_at > func.now() - CHECKPOINT_AFTER,
            )
        )
    )
    if not recent:
        await freeze(db, design, user_id, "auto")


async def get_version(
    db: AsyncSession, org_id: uuid.UUID, version_id: uuid.UUID
) -> DesignVersion:
    found = await db.scalar(
        select(DesignVersion).where(
            DesignVersion.id == version_id, DesignVersion.organization_id == org_id
        )
    )
    if found is None:
        raise NotFound("design_version")
    return found


async def forget_unused_versions(db: AsyncSession, design_id: uuid.UUID) -> None:
    """A deleted design leaves only the versions an RFQ names."""
    await db.execute(
        delete(DesignVersion)
        .where(DesignVersion.design_id == design_id)
        .where(~exists().where(RfqDesign.version_id == DesignVersion.id))
        .execution_options(synchronize_session=False)
    )


async def refuse_used_file_delete(db: AsyncSession, file_id: uuid.UUID) -> None:
    """A picture or PDF inside a design, a kept version or the brand kit
    cannot be deleted from under it."""
    org = select(Files.organization_id).where(Files.id == file_id).scalar_subquery()
    needle = f"%{file_id}%"
    used = await db.scalar(
        select(
            or_(
                exists().where(
                    PackagingDesign.organization_id == org,
                    cast(PackagingDesign.document, String).like(needle),
                ),
                exists().where(
                    DesignVersion.organization_id == org,
                    cast(DesignVersion.document, String).like(needle),
                ),
                exists().where(
                    BrandKit.organization_id == org,
                    cast(BrandKit.kit, String).like(needle),
                ),
                exists().where(RfqDesign.file_id == file_id),
            )
        )
    )
    if used:
        raise AppError("file_in_use", "This file is used by a design.", 409)
