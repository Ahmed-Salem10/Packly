"""Staff side of verification (Phase 4, Step 4.4).

``/v1/admin/verification``. Every staff role reads the queue, a request and
an organization's verification history; staff member and above review
documents, decide and revoke; only a staff owner grants an override.
Conflict of interest (PD-10) is checked on the server inside every write,
after the organization lock; the ``conflict_of_interest`` flag in the read
models only lets the UI hide buttons.

Document downloads are request-scoped: a staff user reaches a tenant file
only through a request it is attached to, and every download is audited
(``verification.document_viewed``) before the bytes are sent.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.db import get_db
from packly.core.errors import NotFound
from packly.core.ratelimit import admin_flood_limit
from packly.core.storage import StorageError, get_storage, object_key
from packly.modules.catalog.deps import StaffReader, StaffWriter
from packly.modules.catalog.schemas import StrictIn
from packly.modules.files import router as files_router
from packly.modules.files.models import Files
from packly.modules.files.scanning import scanner_required
from packly.modules.identity.conflicts import has_conflict
from packly.modules.identity.deps import StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType, Organizations, OrgType
from packly.modules.verification import requirements as req
from packly.modules.verification import service
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
)

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/v1/admin/verification",
    tags=["Admin - Verification"],
    dependencies=[Depends(admin_flood_limit)],
)
Db = Annotated[AsyncSession, Depends(get_db)]
StaffOwner = Annotated[StaffContext, Depends(StaffAccess(MembershipType.owner))]

Note = Annotated[str, Field(min_length=1, max_length=1000)]


class DocumentReview(StrictIn):
    version: int = Field(ge=1)
    status: Literal["accepted", "needs_changes"]
    reason: str | None = Field(default=None, max_length=40)


class Approve(StrictIn):
    version: int = Field(ge=1)
    staff_note: Note | None = None
    internal_note: Note | None = None
    evidence_exception: bool = False


class Decision(StrictIn):
    version: int = Field(ge=1)
    reasons: list[str] = Field(min_length=1, max_length=7)
    staff_note: Note | None = None
    internal_note: Note | None = None


class Revoke(StrictIn):
    reason: str = Field(max_length=40)
    note: Note | None = None


class Override(StrictIn):
    note: Note


class StaffDocument(BaseModel):
    file_id: uuid.UUID
    document_type: str
    review_status: str
    review_reason: str | None
    filename: str | None
    content_type: str | None
    size_bytes: int | None
    scanned: bool


class StaffRequest(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    kind: str
    status: str
    submitted_by: uuid.UUID | None
    submitted_at: datetime
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reasons: list[str]
    staff_note: str | None
    internal_note: str | None
    profile_snapshot: dict
    version: int
    documents: list[StaffDocument]
    required_documents: list[str]
    state: str
    grant_kind: str | None
    conflict_of_interest: bool


class QueueItem(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    kind: str
    submitted_at: datetime
    version: int


class Queue(BaseModel):
    items: list[QueueItem]


class StaffGrant(BaseModel):
    id: uuid.UUID
    kind: str
    request_id: uuid.UUID | None
    granted_by: uuid.UUID | None
    granted_at: datetime
    active: bool
    revoked_at: datetime | None
    revoked_by: uuid.UUID | None
    revoke_reason: str | None
    revoke_note: str | None
    note: str | None


class StaffHistoryItem(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    submitted_at: datetime
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    reasons: list[str]


class StaffOrganizationVerification(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    state: str
    verified: bool
    open_request_id: uuid.UUID | None
    grants: list[StaffGrant]
    requests: list[StaffHistoryItem]
    conflict_of_interest: bool


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


async def _request_or_404(
    db: AsyncSession, request_id: uuid.UUID
) -> VerificationRequest:
    found = await db.get(VerificationRequest, request_id, populate_existing=True)
    if found is None:
        raise service.request_not_found()
    return found


async def staff_request(
    db: AsyncSession, request: VerificationRequest, actor_id: uuid.UUID
) -> StaffRequest:
    from packly.modules.catalog import profile

    org = await db.get(Organizations, request.organization_id)
    assert org is not None
    docs = await service.documents(db, request.id)
    files = {
        f.id: f
        for f in (
            await db.scalars(
                select(Files).where(
                    Files.id.in_([d.file_id for d in docs]),
                    Files.organization_id == request.organization_id,
                )
            )
        ).all()
    }
    factory = await profile.get_for_org(db, org.id)
    grant = await service.active_grant(db, org.id)
    return StaffRequest(
        id=request.id,
        organization_id=org.id,
        organization_name=org.name,
        kind=request.kind,
        status=request.status,
        submitted_by=request.submitted_by,
        submitted_at=request.submitted_at,
        decided_by=request.decided_by,
        decided_at=request.decided_at,
        reasons=list(request.reason_codes),
        staff_note=request.staff_note,
        internal_note=request.internal_note,
        profile_snapshot=request.profile_snapshot,
        version=request.version,
        documents=[
            StaffDocument(
                file_id=d.file_id,
                document_type=d.document_type,
                review_status=d.review_status,
                review_reason=d.review_reason,
                filename=(f := files.get(d.file_id)) and f.filename,
                content_type=f.content_type if f else None,
                size_bytes=f.size_bytes if f else None,
                scanned=bool(f and f.scanned_at),
            )
            for d in docs
        ],
        required_documents=list(
            req.required_for(factory.kind if factory else "factory")
        ),
        state=await service.display_state(db, org.id),
        grant_kind=grant.kind if grant else None,
        conflict_of_interest=await has_conflict(db, actor_id, org.id),
    )


_ERRORS: dict[int | str, dict] = {
    403: {"description": "forbidden / conflict_of_interest"},
    404: {"description": "verification_request / document / organization"},
    409: {
        "description": "verification_state_changed / version_mismatch / "
        "verification_documents_not_accepted"
    },
    422: {
        "description": "validation_error / verification_explanation_required / "
        "verification_flag_required / verification_exception_note_required"
    },
    429: {"description": "rate_limited"},
}


@router.get("/requests", response_model=Queue)
async def queue(
    staff: StaffReader,
    db: Db,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Queue:
    """Open requests, oldest first."""
    rows = (
        await db.execute(
            select(VerificationRequest, Organizations.name)
            .join(
                Organizations, Organizations.id == VerificationRequest.organization_id
            )
            .where(VerificationRequest.status == service.OPEN)
            .order_by(VerificationRequest.submitted_at, VerificationRequest.id)
            .limit(limit)
        )
    ).all()
    _no_store(response)
    return Queue(
        items=[
            QueueItem(
                id=r.id,
                organization_id=r.organization_id,
                organization_name=name,
                kind=r.kind,
                submitted_at=r.submitted_at,
                version=r.version,
            )
            for r, name in rows
        ]
    )


@router.get("/requests/{request_id}", response_model=StaffRequest, responses=_ERRORS)
async def get_request(
    request_id: uuid.UUID, staff: StaffReader, db: Db, response: Response
) -> StaffRequest:
    request = await _request_or_404(db, request_id)
    _no_store(response)
    return await staff_request(db, request, staff.user_id)


@router.get(
    "/requests/{request_id}/documents/{file_id}/content",
    response_class=StreamingResponse,
    responses={**_ERRORS, 200: {"content": {"application/octet-stream": {}}}},
)
async def download_document(
    request_id: uuid.UUID, file_id: uuid.UUID, staff: StaffReader, db: Db
) -> StreamingResponse:
    """A document of a request, for review. Audited before the bytes go out."""
    request = await _request_or_404(db, request_id)
    doc = next(
        (d for d in await service.documents(db, request.id) if d.file_id == file_id),
        None,
    )
    if doc is None:
        raise NotFound("document")
    record = await db.scalar(
        select(Files).where(
            Files.id == file_id,
            Files.organization_id == request.organization_id,
            Files.status == "active",
        )
    )
    if record is None:
        raise NotFound("document")
    if scanner_required() and record.scanned_at is None:
        raise files_router.not_scanned()
    storage = get_storage()
    key = object_key(record.organization_id, record.id)
    if not await storage.exists(key):
        log.error("file_object_missing", file_id=str(record.id))
        raise NotFound("document")
    audit.record(
        db,
        action="verification.document_viewed",
        target_type="verification_request",
        target_id=request.id,
        actor_user_id=staff.user_id,
        organization_id=request.organization_id,
        metadata={"document_type": doc.document_type},
    )
    await db.commit()
    headers = {
        "Content-Disposition": files_router._disposition(record.filename),
        "Content-Length": str(record.size_bytes),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
    }

    async def stream() -> AsyncIterator[bytes]:
        try:
            async for chunk in storage.open(key):
                yield chunk
        except StorageError:
            log.error("file_stream_failed", file_id=str(record.id))
            raise

    return StreamingResponse(stream(), media_type=record.content_type, headers=headers)


async def _commit_and_read(
    db: AsyncSession, request_id: uuid.UUID, actor_id: uuid.UUID
) -> StaffRequest:
    await db.commit()
    return await staff_request(db, await _request_or_404(db, request_id), actor_id)


@router.post(
    "/requests/{request_id}/documents/{file_id}/review",
    response_model=StaffRequest,
    responses=_ERRORS,
)
async def review_document(
    request_id: uuid.UUID,
    file_id: uuid.UUID,
    data: DocumentReview,
    staff: StaffWriter,
    db: Db,
    response: Response,
) -> StaffRequest:
    """T3."""
    try:
        await service.review_document(
            db,
            actor_id=staff.user_id,
            request_id=request_id,
            file_id=file_id,
            version=data.version,
            status=data.status,
            reason=data.reason,
        )
        result = await _commit_and_read(db, request_id, staff.user_id)
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return result


@router.post(
    "/requests/{request_id}/approve", response_model=StaffRequest, responses=_ERRORS
)
async def approve(
    request_id: uuid.UUID, data: Approve, staff: StaffWriter, db: Db, response: Response
) -> StaffRequest:
    """T4 (review) or T8 (re-review)."""
    try:
        await service.approve(
            db,
            actor_id=staff.user_id,
            request_id=request_id,
            version=data.version,
            staff_note=data.staff_note,
            internal_note=data.internal_note,
            evidence_exception=data.evidence_exception,
        )
        result = await _commit_and_read(db, request_id, staff.user_id)
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return result


@router.post(
    "/requests/{request_id}/request-changes",
    response_model=StaffRequest,
    responses=_ERRORS,
)
async def request_changes(
    request_id: uuid.UUID,
    data: Decision,
    staff: StaffWriter,
    db: Db,
    response: Response,
) -> StaffRequest:
    """T5 (a review only)."""
    try:
        await service.request_changes(
            db,
            actor_id=staff.user_id,
            request_id=request_id,
            version=data.version,
            reasons=data.reasons,
            staff_note=data.staff_note,
            internal_note=data.internal_note,
        )
        result = await _commit_and_read(db, request_id, staff.user_id)
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return result


@router.post(
    "/requests/{request_id}/reject", response_model=StaffRequest, responses=_ERRORS
)
async def reject(
    request_id: uuid.UUID,
    data: Decision,
    staff: StaffWriter,
    db: Db,
    response: Response,
) -> StaffRequest:
    """T6 (review) or T9 (re-review; revokes the grant in the same event)."""
    try:
        await service.reject(
            db,
            actor_id=staff.user_id,
            request_id=request_id,
            version=data.version,
            reasons=data.reasons,
            staff_note=data.staff_note,
            internal_note=data.internal_note,
        )
        result = await _commit_and_read(db, request_id, staff.user_id)
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return result


async def organization_verification(
    db: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID
) -> StaffOrganizationVerification:
    org = await db.get(Organizations, org_id, populate_existing=True)
    if org is None or org.type != OrgType.factory:
        raise NotFound("organization")
    grants = (
        await db.scalars(
            select(VerificationGrant)
            .where(VerificationGrant.organization_id == org_id)
            .order_by(VerificationGrant.granted_seq.desc())
        )
    ).all()
    requests = (
        await db.scalars(
            select(VerificationRequest)
            .where(VerificationRequest.organization_id == org_id)
            .order_by(
                VerificationRequest.submitted_at.desc(), VerificationRequest.id.desc()
            )
            .limit(50)
        )
    ).all()
    opened = await service.open_request(db, org_id)
    return StaffOrganizationVerification(
        organization_id=org.id,
        organization_name=org.name,
        state=await service.display_state(db, org_id),
        verified=org.verified,
        open_request_id=opened.id if opened else None,
        grants=[
            StaffGrant(
                id=g.id,
                kind=g.kind,
                request_id=g.request_id,
                granted_by=g.granted_by,
                granted_at=g.granted_at,
                active=g.active,
                revoked_at=g.revoked_at,
                revoked_by=g.revoked_by,
                revoke_reason=g.revoke_reason,
                revoke_note=g.revoke_note,
                note=g.note,
            )
            for g in grants
        ],
        requests=[
            StaffHistoryItem(
                id=r.id,
                kind=r.kind,
                status=r.status,
                submitted_at=r.submitted_at,
                decided_at=r.decided_at,
                decided_by=r.decided_by,
                reasons=list(r.reason_codes),
            )
            for r in requests
        ],
        conflict_of_interest=await has_conflict(db, actor_id, org_id),
    )


@router.get(
    "/organizations/{org_id}",
    response_model=StaffOrganizationVerification,
    responses=_ERRORS,
)
async def get_organization(
    org_id: uuid.UUID, staff: StaffReader, db: Db, response: Response
) -> StaffOrganizationVerification:
    _no_store(response)
    return await organization_verification(db, org_id, staff.user_id)


@router.post(
    "/organizations/{org_id}/revoke",
    response_model=StaffOrganizationVerification,
    responses=_ERRORS,
)
async def revoke(
    org_id: uuid.UUID, data: Revoke, staff: StaffWriter, db: Db, response: Response
) -> StaffOrganizationVerification:
    """T10."""
    try:
        await service.revoke(
            db,
            actor_id=staff.user_id,
            org_id=org_id,
            reason=data.reason,
            note=data.note,
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return await organization_verification(db, org_id, staff.user_id)


@router.post(
    "/organizations/{org_id}/override",
    response_model=StaffOrganizationVerification,
    responses=_ERRORS,
)
async def override(
    org_id: uuid.UUID, data: Override, staff: StaffOwner, db: Db, response: Response
) -> StaffOrganizationVerification:
    """T11: staff owner only; reason ``staff_override`` and a required note."""
    try:
        await service.override(
            db, actor_id=staff.user_id, org_id=org_id, note=data.note
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return await organization_verification(db, org_id, staff.user_id)
