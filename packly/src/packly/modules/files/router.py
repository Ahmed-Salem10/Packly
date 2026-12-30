"""``/v1/organizations/{org_id}/files``: private tenant documents.

* Upload (member or above): the raw request body is the file, the name is the
  percent-encoded ``X-File-Name`` header (kept out of URLs and proxy logs). Streamed to storage under the body limit for
  this route, then validated by content; refused uploads leave nothing behind.
* List and download (any member): the download streams the bytes through the
  API as an attachment. There is no public or pre-signed URL.
* Delete (owner, or the member who uploaded it): soft delete; the bytes are
  removed by the ``files.purge`` job.

Every query filters by the organization in the path after OrgAccess has
checked membership, so another tenant's file id answers the same 404 as an
unknown one.
"""

import hashlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote

import anyio
import structlog
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import advisory_locks, audit, user_limits
from packly.core.config import get_settings
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.pagination import decode_cursor, encode_cursor
from packly.core.protection import require_quota
from packly.core.storage import (
    FileStorage,
    ObjectMissing,
    ObjectTooLarge,
    StorageError,
    StoredObject,
    TargetExists,
    get_storage,
    object_key,
)
from packly.modules.files import photo_privacy, scanning, validation
from packly.modules.files.models import Files
from packly.modules.files.scanning import get_scanner
from packly.modules.identity.deps import OrgAccess, OrgContext
from packly.modules.identity.models import MembershipType

log = structlog.get_logger("files")

router = APIRouter(prefix="/v1/organizations/{org_id}/files", tags=["Files"])
Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[OrgContext, Depends(OrgAccess(MembershipType.viewer))]
Member = Annotated[OrgContext, Depends(OrgAccess(MembershipType.member))]
Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    404: {"description": "not_found / file_not_found"},
}
UPLOAD_PATH_PATTERN = r"^/v1/organizations/[^/]+/files$"
FILE_UPLOAD = (user_limits.Window("day", 500, 86_400),)
# Bound for the shielded rollback and cleanup of a failed upload.
CLEANUP_TIMEOUT_S = 30.0
_UPLOAD_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))")


class FileRead(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    uploaded_by: uuid.UUID | None
    created_at: datetime
    purpose: str
    scanned: bool


class FilePage(BaseModel):
    items: list[FileRead]
    next_cursor: str | None


def _read(f: Files) -> FileRead:
    return FileRead(
        id=f.id,
        filename=f.filename,
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        uploaded_by=f.uploaded_by,
        created_at=f.created_at,
        purpose=f.purpose,
        scanned=f.scanned_at is not None,
    )


def _not_found() -> AppError:
    return AppError("file_not_found", "File not found.", status=404)


not_found = _not_found


def not_scanned() -> AppError:
    return AppError(
        "file_not_scanned", "This file was not scanned; upload it again.", 409
    )


Purpose = Literal["general", "gallery", "verification", "rfq", "quotation", "logo"]
IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})
IMAGE_PURPOSES = ("gallery", "logo")
# A directory page shows many logos at once.
MAX_LOGO_BYTES = 2 * 1024 * 1024
# Other modules drop their references to a file in the delete's transaction
# (the gallery, Step 4.3): (session, file_id).
DELETE_HOOKS: list[Callable[[AsyncSession, uuid.UUID], Awaitable[None]]] = []


async def _active(
    db: AsyncSession, ctx: OrgContext, file_id: uuid.UUID, *, lock: bool = False
) -> Files:
    query = select(Files).where(
        Files.id == file_id,
        Files.organization_id == ctx.org_id,
        Files.status == "active",
    )
    if lock:
        query = query.with_for_update()
    found = await db.scalar(query)
    if found is None:
        raise _not_found()
    return found


async def _used_bytes(db: AsyncSession, org_id: uuid.UUID) -> int:
    used = await db.scalar(
        select(func.coalesce(func.sum(Files.size_bytes), 0)).where(
            Files.organization_id == org_id, Files.status == "active"
        )
    )
    return int(used or 0)


def _quota_exceeded() -> AppError:
    return AppError(
        "storage_quota_exceeded", "Your organization's storage is full.", status=409
    )


class _PdfScanner:
    """Looks for active-content names across chunk boundaries. The overlap
    is longer than any name token, so a name split by a chunk boundary is
    seen whole in the next window."""

    OVERLAP = 4 * validation.MAX_NAME_TOKEN

    def __init__(self) -> None:
        self.tail = b""
        self.found = False

    def feed(self, chunk: bytes) -> None:
        window = self.tail + chunk
        if validation.has_active_content(window):
            self.found = True
        self.tail = window[-self.OVERLAP :]


@router.post(
    "",
    response_model=FileRead,
    status_code=201,
    responses={
        **_COMMON,
        403: {"description": "forbidden"},
        409: {"description": "storage_quota_exceeded"},
        413: {"description": "payload_too_large"},
        422: {
            "description": "file_name_invalid / file_type_not_allowed / file_type_mismatch / file_content_rejected / file_empty / file_purpose_mismatch / file_rejected_malware"
        },
        503: {"description": "scanner_unavailable"},
        429: {"description": "quota_exceeded"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                t: {"schema": {"type": "string", "format": "binary"}}
                for t in validation.TYPES
            },
        }
    },
)
async def upload_file(
    request: Request,
    ctx: Member,
    db: Db,
    x_file_name: Annotated[
        str,
        Header(
            min_length=1,
            max_length=1200,
            description="The file's name, percent-encoded UTF-8. A header, not a "
            "query parameter, so proxy access logs do not record it.",
        ),
    ],
    x_file_purpose: Annotated[
        Purpose,
        Header(
            description="What the file is for (Phase 4): general (default), "
            "gallery (PNG or JPEG only) or verification; Phase 5: rfq, quotation; "
            "logo (PNG or JPEG only, up to 2 MB)."
        ),
    ] = "general",
) -> FileRead:
    settings = get_settings()
    try:
        raw_name = unquote(x_file_name, errors="strict")
    except UnicodeDecodeError:
        raise validation.invalid(
            "file_name_invalid", "The file name is not valid."
        ) from None
    name = validation.clean_filename(raw_name)
    validation.check_extension(name)
    declared = request.headers.get("content-length")
    expected = int(declared) if declared and declared.isdigit() else 0
    # Early refusal before reading the body; rechecked exactly after it.
    if expected and (
        await _used_bytes(db, ctx.org_id) + expected > settings.org_storage_quota_bytes
    ):
        raise _quota_exceeded()
    await require_quota("file_upload", ctx.org_id, FILE_UPLOAD)
    # Nothing written yet: end the read transaction so no connection sits
    # idle in a transaction while the body streams in.
    await db.rollback()

    file_id = uuid.uuid4()
    key = object_key(ctx.org_id, file_id)
    # Bytes land under a quarantine key first: a fresh id that never gets a
    # row, so they can never be downloaded. Only a clean scan moves them to
    # the final key (technical design 8). A crash in between leaves an
    # orphan, which the hourly purge removes.
    quarantine = object_key(ctx.org_id, uuid.uuid4())
    storage = get_storage()
    scanner = _PdfScanner()

    async def body() -> AsyncIterator[bytes]:
        async for chunk in request.stream():
            if chunk:
                scanner.feed(chunk)
                yield chunk

    try:
        stored = await storage.put(quarantine, body(), settings.max_upload_bytes)
    except ObjectTooLarge:
        raise AppError(
            "payload_too_large", "Request body too large", status=413
        ) from None
    # Cleanup state (Phase 7.1C): what this request may remove if it fails.
    # ``rename_attempted``: the rename was started. It is set BEFORE the await:
    # a cancellation can arrive after the file moved but before the await
    # returns, so whether it moved is decided by the ownership check below.
    # ``commit_attempted``: COMMIT was sent; its outcome may be unknown, so the
    # final object is never removed after that (a committed row may point at
    # it; if the commit really failed, the locked orphan sweep removes it).
    rename_attempted = False
    commit_attempted = False
    try:
        if stored.size == 0:
            raise validation.invalid("file_empty", "The file is empty.")
        content_type = validation.detect(name, stored.head)
        if content_type == "application/pdf" and scanner.found:
            raise validation.invalid(
                "file_content_rejected", "This PDF contains active content."
            )
        if x_file_purpose in IMAGE_PURPOSES and content_type not in IMAGE_TYPES:
            raise AppError(
                "file_purpose_mismatch",
                "Only PNG or JPEG images can be uploaded for this purpose.",
                422,
            )
        if x_file_purpose == "logo" and stored.size > MAX_LOGO_BYTES:
            raise AppError("payload_too_large", "The logo is too large.", 413)
        malware = get_scanner()
        try:
            result = await malware.scan(storage.open(quarantine))
        except ObjectMissing:
            raise _upload_interrupted() from None
        if isinstance(result, scanning.Infected):
            log.warning("file_scan_rejected", signature=result.signature)
            audit.record(
                db,
                action="file.scan_rejected",
                target_type="file",
                target_id=file_id,
                actor_user_id=ctx.user_id,
                organization_id=ctx.org_id,
                metadata={"type": validation.extension(name)},
            )
            await db.commit()
            raise AppError(
                "file_rejected_malware",
                "This file was rejected by the virus scan.",
                422,
            )
        if isinstance(result, scanning.Unavailable):
            raise AppError(
                "scanner_unavailable",
                "Uploads are temporarily unavailable; try again shortly.",
                503,
            )
        # F (Phase 7.1C): held from before the rename until the commit, so the
        # orphan sweep never removes the final object while its row is being
        # written. Lock order: F, then the organization lock.
        await db.execute(
            advisory_locks.XACT_LOCK, {"k": advisory_locks.file_object(file_id)}
        )
        rename_attempted = True
        try:
            await storage.rename(quarantine, key)
        except ObjectMissing:
            # The quarantine object vanished (e.g. removed by the orphan sweep
            # after an upload slower than its grace period): nothing was moved.
            raise _upload_interrupted() from None
        # Serialize uploads per organization so the quota check is exact.
        await db.execute(_UPLOAD_LOCK, {"k": f"files:{ctx.org_id}"})
        if (
            await _used_bytes(db, ctx.org_id) + stored.size
            > settings.org_storage_quota_bytes
        ):
            raise _quota_exceeded()
        record = Files(
            id=file_id,
            organization_id=ctx.org_id,
            uploaded_by=ctx.user_id,
            filename=name,
            content_type=content_type,
            size_bytes=stored.size,
            sha256=stored.sha256,
            purpose=x_file_purpose,
            scanned_at=func.now() if malware.marks_scanned else None,
            scan_engine=result.engine if malware.marks_scanned else None,
        )
        db.add(record)
        audit.record(
            db,
            action="file.uploaded",
            target_type="file",
            target_id=file_id,
            actor_user_id=ctx.user_id,
            organization_id=ctx.org_id,
            metadata={"type": validation.extension(name)},
        )
        # Constraint errors surface here, BEFORE the commit is attempted, so
        # the final object can still be removed safely.
        await db.flush()
        commit_attempted = True
        await db.commit()
    except BaseException as error:
        # Shielded and bounded: a cancelled request (client gone, shutdown)
        # keeps re-delivering cancellation to every await, which would skip
        # the cleanup and leave the objects behind.
        with anyio.move_on_after(CLEANUP_TIMEOUT_S, shield=True):
            try:
                await db.rollback()
            except Exception as rollback_error:  # noqa: BLE001
                # The cleanup below still runs; the ORIGINAL error is re-raised.
                log.warning(
                    "file_upload_rollback_failed", error=type(rollback_error).__name__
                )
            await _cleanup_failed_upload(
                storage,
                quarantine=quarantine,
                key=key,
                stored=stored,
                rename_attempted=rename_attempted,
                commit_attempted=commit_attempted,
                target_existed=isinstance(error, TargetExists),
            )
        raise
    await db.refresh(record)
    log.info("file_uploaded", file_id=str(file_id), size_bytes=stored.size)
    return _read(record)


def _upload_interrupted() -> AppError:
    return AppError(
        "upload_interrupted",
        "The upload was interrupted; send the file again.",
        503,
    )


async def _owned(storage: FileStorage, key: str, stored: StoredObject) -> bool:
    """True if the object at ``key`` is byte-for-byte this request's upload."""
    digest, size = hashlib.sha256(), 0
    try:
        async for chunk in storage.open(key):
            digest.update(chunk)
            size += len(chunk)
    except StorageError:
        return False
    return size == stored.size and digest.hexdigest() == stored.sha256


async def _cleanup_failed_upload(
    storage: FileStorage,
    *,
    quarantine: str,
    key: str,
    stored: StoredObject,
    rename_attempted: bool,
    commit_attempted: bool,
    target_existed: bool,
) -> None:
    """Remove what a failed upload left behind, and nothing else.

    * The quarantine key is always this request's own (a fresh uuid4 never
      given to anyone): removed (a no-op once renamed).
    * The final key is removed only if no commit was attempted, the rename
      did not find something already there, and the object there is
      byte-identical to this upload. Anything else is left to the locked
      orphan sweep, which re-checks the row under the F lock.
    """
    try:
        await storage.delete(quarantine)
        if (
            rename_attempted
            and not commit_attempted
            and not target_existed
            and await _owned(storage, key, stored)
        ):
            await storage.delete(key)
    except Exception as error:  # noqa: BLE001 - the original error matters more
        log.warning("file_upload_cleanup_failed", error=type(error).__name__)


@router.get("", response_model=FilePage, responses=_COMMON)
async def list_files(
    ctx: Viewer,
    db: Db,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> FilePage:
    query = select(Files).where(
        Files.organization_id == ctx.org_id, Files.status == "active"
    )
    if after:
        created_at, last_id = decode_cursor(after)
        query = query.where(
            (Files.created_at < created_at)
            | ((Files.created_at == created_at) & (Files.id < last_id))
        )
    rows = (
        await db.scalars(
            query.order_by(Files.created_at.desc(), Files.id.desc()).limit(limit + 1)
        )
    ).all()
    items = rows[:limit]
    cursor = encode_cursor(items[-1]) if len(rows) > limit else None
    return FilePage(items=[_read(f) for f in items], next_cursor=cursor)


@router.get("/{file_id}", response_model=FileRead, responses=_COMMON)
async def get_file(file_id: uuid.UUID, ctx: Viewer, db: Db) -> FileRead:
    return _read(await _active(db, ctx, file_id))


def _disposition(name: str) -> str:
    ascii_name = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in r'"\;' else "_" for ch in name
    )
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


def _download_headers(filename: str, size: int) -> dict[str, str]:
    return {
        "Content-Disposition": _disposition(filename),
        "Content-Length": str(size),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
    }


def attachment_response(record: Files) -> StreamingResponse:
    """Stream an active file as an attachment with the safe download headers.

    Shared by every route that serves a stored file (here, and the Phase 5
    sourcing downloads); callers have already resolved access and the scan."""
    storage = get_storage()
    key = object_key(record.organization_id, record.id)
    headers = _download_headers(record.filename, record.size_bytes)

    async def stream() -> AsyncIterator[bytes]:
        try:
            async for chunk in storage.open(key):
                yield chunk
        except StorageError:
            log.error("file_stream_failed", file_id=str(record.id))
            raise

    return StreamingResponse(stream(), media_type=record.content_type, headers=headers)


async def public_photo_response(record: Files, name: str) -> Response:
    """An image for another organization: without its metadata (the place it
    was taken) and under ``name``, not the uploader's file name."""
    key = object_key(record.organization_id, record.id)
    data = b"".join([chunk async for chunk in get_storage().open(key)])
    try:
        photo = await anyio.to_thread.run_sync(
            photo_privacy.strip, record.content_type, data
        )
    except photo_privacy.UnreadablePhoto:
        log.warning("photo_unreadable", file_id=str(record.id))
        raise not_found() from None
    extension = "png" if record.content_type == "image/png" else "jpg"
    return Response(
        photo,
        media_type=record.content_type,
        headers=_download_headers(f"{name}.{extension}", len(photo)),
    )


async def ensure_downloadable(record: Files) -> None:
    """The scan rule and the stored object, checked before streaming."""
    if scanning.scanner_required() and record.scanned_at is None:
        raise not_scanned()
    if not await get_storage().exists(object_key(record.organization_id, record.id)):
        log.error("file_object_missing", file_id=str(record.id))
        raise _not_found()


@router.get(
    "/{file_id}/content",
    responses={
        **_COMMON,
        200: {
            "description": "The file, as an attachment",
            "content": {t: {} for t in validation.TYPES},
        },
    },
    response_class=Response,
)
async def download_file(file_id: uuid.UUID, ctx: Viewer, db: Db) -> StreamingResponse:
    record = await _active(db, ctx, file_id)
    await ensure_downloadable(record)
    return attachment_response(record)


@router.delete(
    "/{file_id}",
    status_code=204,
    responses={**_COMMON, 403: {"description": "forbidden"}},
)
async def delete_file(file_id: uuid.UUID, ctx: Viewer, db: Db) -> Response:
    try:
        record = await _active(db, ctx, file_id, lock=True)
        if ctx.role != MembershipType.owner and record.uploaded_by != ctx.user_id:
            raise AppError(
                "forbidden",
                "Only owners or the uploader can delete a file.",
                status=403,
            )
        if ctx.role == MembershipType.viewer:
            raise AppError("forbidden", "Viewers cannot delete files.", status=403)
        await db.execute(
            update(Files)
            .where(Files.id == record.id)
            .values(status="deleted", deleted_at=func.now())
            .execution_options(synchronize_session=False)
        )
        for hook in DELETE_HOOKS:
            await hook(db, record.id)
        audit.record(
            db,
            action="file.deleted",
            target_type="file",
            target_id=record.id,
            actor_user_id=ctx.user_id,
            organization_id=ctx.org_id,
            metadata={"type": validation.extension(record.filename)},
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return Response(status_code=204)
