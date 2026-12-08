"""Factory side of verification (Phase 4, Step 4.4).

``/v1/organizations/{org_id}/factory/verification``. Access is the factory
organization check of the profile routes (404 for outsiders, buyer and staff
organizations). Every role reads; only the owner submits, withdraws or adds
documents (PD-18: a member gets 403 ``verification_owner_required``).

The factory view never contains the internal note or staff identities
(PD-9).
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db import get_db
from packly.core.protection import require_quota
from packly.modules.catalog import profile
from packly.modules.catalog.factory_router import Member, Viewer
from packly.modules.catalog.schemas import StrictIn
from packly.modules.verification import requirements as req
from packly.modules.verification import service
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
    VerificationRequestDocument,
)

router = APIRouter(
    prefix="/v1/organizations/{org_id}/factory/verification", tags=["Verification"]
)
Db = Annotated[AsyncSession, Depends(get_db)]

# PD-4/PD-23: no product quota; the existing per-user write limit applies.
VERIFICATION_WRITE = (user_limits.Window("hour", 30, 3600),)

DocumentType = Literal[
    "commercial_register",
    "tax_card",
    "industrial_license",
    "iso_certificate",
    "food_safety_certificate",
    "other",
]


class DocumentWrite(StrictIn):
    file_id: uuid.UUID
    document_type: DocumentType


class SubmitWrite(StrictIn):
    documents: list[DocumentWrite] = Field(max_length=req.MAX_DOCUMENTS)


class AddDocumentsWrite(StrictIn):
    version: int = Field(ge=1)
    documents: list[DocumentWrite] = Field(min_length=1, max_length=req.MAX_DOCUMENTS)


class WithdrawWrite(StrictIn):
    version: int = Field(ge=1)


class DocumentRead(BaseModel):
    file_id: uuid.UUID
    document_type: str
    review_status: str
    review_reason: str | None


class RequestRead(BaseModel):
    """A request as the factory sees it: no internal note, no staff ids."""

    id: uuid.UUID
    kind: str
    status: str
    submitted_at: datetime
    decided_at: datetime | None
    reasons: list[str]
    staff_note: str | None
    version: int
    documents: list[DocumentRead]


class GrantRead(BaseModel):
    kind: str
    granted_at: datetime


class RevocationRead(BaseModel):
    revoked_at: datetime
    reason: str
    note: str | None


class VerificationRead(BaseModel):
    state: str
    required_documents: list[str]
    optional_documents: list[str]
    grant: GrantRead | None
    open_request: RequestRead | None
    history: list[RequestRead]
    revocations: list[RevocationRead]


HISTORY_LIMIT = 20


def _doc(d: VerificationRequestDocument) -> DocumentRead:
    return DocumentRead(
        file_id=d.file_id,
        document_type=d.document_type,
        review_status=d.review_status,
        review_reason=d.review_reason,
    )


async def request_read(db: AsyncSession, r: VerificationRequest) -> RequestRead:
    # Only decided requests show reasons and the explanation.
    return RequestRead(
        id=r.id,
        kind=r.kind,
        status=r.status,
        submitted_at=r.submitted_at,
        decided_at=r.decided_at,
        reasons=[c for c in r.reason_codes if c != req.EVIDENCE_EXCEPTION],
        staff_note=r.staff_note,
        version=r.version,
        documents=[_doc(d) for d in await service.documents(db, r.id)],
    )


async def read_verification(db: AsyncSession, org_id: uuid.UUID) -> VerificationRead:
    factory = await profile.get_for_org(db, org_id)
    grant = await service.active_grant(db, org_id)
    opened = await service.open_request(db, org_id)
    history = (
        await db.scalars(
            select(VerificationRequest)
            .where(VerificationRequest.organization_id == org_id)
            .order_by(
                VerificationRequest.submitted_at.desc(), VerificationRequest.id.desc()
            )
            .limit(HISTORY_LIMIT)
        )
    ).all()
    revoked = (
        await db.scalars(
            select(VerificationGrant)
            .where(
                VerificationGrant.organization_id == org_id,
                VerificationGrant.active.is_(False),
            )
            .order_by(VerificationGrant.revoked_at.desc())
            .limit(HISTORY_LIMIT)
        )
    ).all()
    return VerificationRead(
        state=await service.display_state(db, org_id),
        required_documents=list(
            req.required_for(factory.kind if factory else "factory")
        ),
        optional_documents=list(req.OPTIONAL),
        grant=GrantRead(kind=grant.kind, granted_at=grant.granted_at)
        if grant
        else None,
        open_request=await request_read(db, opened) if opened else None,
        history=[await request_read(db, r) for r in history],
        revocations=[
            RevocationRead(
                revoked_at=g.revoked_at,
                reason=g.revoke_reason,
                note=g.revoke_note,
            )
            for g in revoked
            if g.revoked_at is not None and g.revoke_reason is not None
        ],
    )


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


_WRITE_ERRORS: dict[int | str, dict] = {
    403: {"description": "forbidden / verification_owner_required"},
    404: {"description": "not_found / file not found / verification_request"},
    409: {
        "description": "verification_already_open / verification_state_changed / "
        "version_mismatch / verification_profile_incomplete / "
        "verification_cooldown / file_not_scanned"
    },
    422: {
        "description": "validation_error / verification_documents_missing / "
        "verification_document_needs_replacement / file_purpose_mismatch"
    },
    429: {"description": "rate_limited"},
}


@router.get("", response_model=VerificationRead)
async def get_verification(ctx: Viewer, db: Db, response: Response) -> VerificationRead:
    _no_store(response)
    return await read_verification(db, ctx.org_id)


def _items(documents: list[DocumentWrite]) -> list[service.DocumentIn]:
    return [service.DocumentIn(d.file_id, d.document_type) for d in documents]


@router.post(
    "/requests",
    response_model=VerificationRead,
    status_code=201,
    responses=_WRITE_ERRORS,
)
async def submit_request(
    data: SubmitWrite, ctx: Member, db: Db, response: Response
) -> VerificationRead:
    """T1: submit for review (or re-review, when already verified). Owner only."""
    await require_quota("verification_write", ctx.user_id, VERIFICATION_WRITE)
    try:
        await service.submit(
            db, org_id=ctx.org_id, actor_id=ctx.user_id, items=_items(data.documents)
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return await read_verification(db, ctx.org_id)


@router.post(
    "/requests/{request_id}/documents",
    response_model=VerificationRead,
    responses=_WRITE_ERRORS,
)
async def add_documents(
    request_id: uuid.UUID,
    data: AddDocumentsWrite,
    ctx: Member,
    db: Db,
    response: Response,
) -> VerificationRead:
    """Attach evidence to the open re-review (PD-22). Owner only."""
    await require_quota("verification_write", ctx.user_id, VERIFICATION_WRITE)
    try:
        await service.add_documents(
            db,
            org_id=ctx.org_id,
            actor_id=ctx.user_id,
            request_id=request_id,
            version=data.version,
            items=_items(data.documents),
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return await read_verification(db, ctx.org_id)


@router.post(
    "/requests/{request_id}/withdraw",
    response_model=VerificationRead,
    responses=_WRITE_ERRORS,
)
async def withdraw_request(
    request_id: uuid.UUID,
    data: WithdrawWrite,
    ctx: Member,
    db: Db,
    response: Response,
) -> VerificationRead:
    """T2: withdraw an open review. Owner only; a re-review cannot be withdrawn."""
    await require_quota("verification_write", ctx.user_id, VERIFICATION_WRITE)
    try:
        await service.withdraw(
            db,
            org_id=ctx.org_id,
            actor_id=ctx.user_id,
            request_id=request_id,
            version=data.version,
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    _no_store(response)
    return await read_verification(db, ctx.org_id)


# ───────────────────────── hooks ─────────────────────────
async def _org_name_guard(session, org, actor_id, fields):
    """``PATCH /v1/organizations/{id}``: a factory organization's name is a
    locked field (PD-3); the route is owner-only."""
    from packly.modules.identity.models import OrgType

    if org.type != OrgType.factory or "name" not in fields:
        return None
    return await service.guard_locked_change(
        session,
        org_id=org.id,
        actor_id=actor_id,
        actor_role="owner",
        source="factory",
        fields=frozenset({"organization_name"}),
    )


def _register() -> None:
    from packly.modules.files import router as files_router
    from packly.modules.identity import service as identity_service

    if service.profile_guard not in profile.PROFILE_GUARDS:
        profile.PROFILE_GUARDS.append(service.profile_guard)
    if service.refuse_attached_file_delete not in files_router.DELETE_HOOKS:
        files_router.DELETE_HOOKS.append(service.refuse_attached_file_delete)
    if _org_name_guard not in identity_service.ORG_UPDATE_GUARDS:
        identity_service.ORG_UPDATE_GUARDS.append(_org_name_guard)


_register()

from packly.modules.verification import notify as _notify

_notify.register()
