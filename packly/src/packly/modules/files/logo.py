"""``PUT /v1/organizations/{org_id}/logo``: the organization's logo.

The logo is one of the organization's own files: active, PNG or JPEG, uploaded
with ``purpose = logo`` and, when a scanner is required, scanned. Owners only.
Members read it like any other file; buyers read a listed factory's logo
through the factory directory (modules/sourcing).

Lock order: files (by id), then the organization, the order a file delete
uses (it locks the file, then ``_drop_deleted_file`` updates the organization).
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit, user_limits
from packly.core.errors import AppError, Forbidden, NotFound
from packly.core.protection import require_quota
from packly.modules.files import router as files_router
from packly.modules.files import scanning
from packly.modules.files.models import Files
from packly.modules.files.router import Db, Member
from packly.modules.identity.models import Memberships, MembershipType, Organizations

router = APIRouter(prefix="/v1/organizations/{org_id}/logo", tags=["Organizations"])

LOGO_WRITE = (user_limits.Window("hour", 60, 3600),)


class LogoWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: uuid.UUID | None  # null removes the logo


class LogoRead(BaseModel):
    logo_file_id: uuid.UUID | None


@router.put(
    "",
    response_model=LogoRead,
    responses={
        401: {"description": "unauthorized"},
        403: {"description": "forbidden: owners only"},
        404: {"description": "not_found / file_not_found"},
        409: {"description": "file_not_scanned"},
        422: {"description": "validation_error / file_purpose_mismatch"},
        429: {"description": "quota_exceeded"},
    },
)
async def put_logo(data: LogoWrite, ctx: Member, db: Db) -> LogoRead:
    """Set, replace or remove the logo. The replaced file is deleted."""
    if ctx.role != MembershipType.owner:
        raise Forbidden("Insufficient role")
    await require_quota("organization_logo", ctx.user_id, LOGO_WRITE)
    try:
        previous = await db.scalar(
            select(Organizations.logo_file_id).where(Organizations.id == ctx.org_id)
        )
        wanted = {i for i in (previous, data.file_id) if i is not None}
        files = {
            f.id: f
            for f in await db.scalars(
                select(Files)
                .where(
                    Files.id.in_(wanted),
                    Files.organization_id == ctx.org_id,
                    Files.status == "active",
                )
                .order_by(Files.id)
                .with_for_update()
            )
        }
        if data.file_id is not None:
            found = files.get(data.file_id)
            if found is None:  # another organization's file is the same 404
                raise files_router.not_found()
            if found.purpose != "logo":
                raise AppError(
                    "file_purpose_mismatch",
                    "Only an image uploaded as a logo can be the logo.",
                    422,
                )
            if scanning.scanner_required() and found.scanned_at is None:
                raise files_router.not_scanned()
        org = await db.scalar(
            select(Organizations)
            .where(Organizations.id == ctx.org_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        # Re-read under the lock: a concurrent demotion is seen here.
        role = await db.scalar(
            select(Memberships.role).where(
                Memberships.user_id == ctx.user_id,
                Memberships.organization_id == ctx.org_id,
            )
        )
        if org is None or role is None:
            raise NotFound("organization")
        if MembershipType(role) != MembershipType.owner:
            raise Forbidden("Insufficient role")
        current = org.logo_file_id
        if current != data.file_id:
            org.logo_file_id = data.file_id
            await db.flush()
            # Only a file locked above: one set in between stays a plain file.
            if current in files:
                await db.execute(
                    update(Files)
                    .where(Files.id == current)
                    .values(status="deleted", deleted_at=func.now())
                    .execution_options(synchronize_session=False)
                )
            audit.record(
                db,
                action="organization.updated",
                target_type="organization",
                target_id=ctx.org_id,
                actor_user_id=ctx.user_id,
                organization_id=ctx.org_id,
                metadata={"fields": ["logo"]},
            )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return LogoRead(logo_file_id=data.file_id)


async def _drop_deleted_file(db: AsyncSession, file_id: uuid.UUID) -> None:
    """A deleted file is nobody's logo any more, in the delete's transaction."""
    await db.execute(
        update(Organizations)
        .where(Organizations.logo_file_id == file_id)
        .values(logo_file_id=None)
        .execution_options(synchronize_session=False)
    )


files_router.DELETE_HOOKS.append(_drop_deleted_file)
