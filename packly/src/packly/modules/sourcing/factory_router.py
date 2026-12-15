"""The factory side of sourcing (Phase 5, Step 5.2; API contracts 3.2,
E16–E27 and E42).

Access: members of a factory organization (everyone else 404). Viewers
read; members respond to invitations and prepare drafts; submitting and
withdrawing a quotation and changing the directory listing are owner-only
(PD5-53, PD5-40: a member gets 403 ``owner_required``). A revoked invitation
is not found (PD5-01). E25 takes an ``Idempotency-Key`` (``begin()`` before
any row lock, PD5-48); other writes use ``version``.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse, StreamingResponse

from packly.core import user_limits
from packly.core.idempotency import IdemContext, idempotency
from packly.core.protection import require_quota
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.sourcing import (
    directory_service,
    invitation_service,
    quotation_service,
)
from packly.modules.sourcing.deps import (
    Db,
    FactoryMember,
    FactoryViewer,
    require_owner,
)
from packly.modules.sourcing.schemas import (
    DeclineWrite,
    FactoryInvitationRead,
    FactoryQuotationRead,
    InvitationPage,
    ListingRead,
    ListingWrite,
    QuotationDraftWrite,
    QuotationWithdrawWrite,
    RevisionRead,
    VersionWrite,
)

router = APIRouter(prefix="/v1/organizations/{org_id}", tags=["RFQ invitations"])
IdemDep = Annotated[IdemContext, Depends(idempotency)]

# Architecture section 9 (starting values, not measured).
QUOTATION_WRITE = (user_limits.Window("hour", 60, 3600),)
CROSS_ORG_DOWNLOAD = (user_limits.Window("hour", 200, 3600),)

Responses = dict[int | str, dict[str, Any]]
_COMMON: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden / owner_required"},
    404: {"description": "not_found"},
    429: {"description": "quota_exceeded"},
}
_WRITE: Responses = {
    **_COMMON,
    409: {
        "description": "invitation_not_pending / invitation_not_accepted / "
        "rfq_not_published / deadline_passed / quotation_no_draft / "
        "quotation_empty / quotation_not_submitted / quotation_draft_exists / "
        "validity_invalid / file_not_scanned / version_mismatch / "
        "listing_requires_verification"
    },
    422: {
        "description": "validation_error / reason_required / currency_mismatch / "
        "moq_exceeds_quantity / unknown_item / deviation_required / "
        "vat_rate_invalid / charge_not_applicable / amount_too_large / "
        "file_purpose"
    },
}

InvitationStatusFilter = Literal["pending", "accepted", "declined", "expired"]


async def _quotation_quota(user_id: uuid.UUID) -> None:
    await require_quota("quotation_write", user_id, QUOTATION_WRITE)


# ───────────────────────── E42: listing ─────────────────────────


@router.put("/factory/rfq-listing", response_model=ListingRead, responses=_WRITE)
async def set_listing(data: ListingWrite, ctx: FactoryMember, db: Db) -> ListingRead:
    require_owner(ctx)
    try:
        body = await directory_service.set_listing(db, ctx, data.listed, data.version)
        await db.commit()
        return body
    except BaseException:
        await db.rollback()
        raise


# ───────────────────────── invitations ─────────────────────────


@router.get("/rfq-invitations", response_model=InvitationPage, responses=_COMMON)
async def list_invitations(
    ctx: FactoryViewer,
    db: Db,
    status_filter: Annotated[
        InvitationStatusFilter | None, Query(alias="status")
    ] = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> InvitationPage:
    return await invitation_service.factory_list(
        db, ctx, status=status_filter, after=after, limit=limit
    )


@router.get(
    "/rfq-invitations/{invitation_id}",
    response_model=FactoryInvitationRead,
    responses=_COMMON,
)
async def get_invitation(
    invitation_id: uuid.UUID, ctx: FactoryViewer, db: Db
) -> FactoryInvitationRead:
    """E17: the first open records ``viewed_at`` once (I2)."""
    try:
        body = await invitation_service.factory_read(
            db, ctx, invitation_id, mark_viewed=True
        )
        await db.commit()
        return body
    except BaseException:
        await db.rollback()
        raise


async def _respond(
    db: Db, ctx, invitation_id: uuid.UUID, version: int, **kwargs
) -> FactoryInvitationRead:
    try:
        _, invitation = await invitation_service.respond(
            db, ctx, invitation_id, version, **kwargs
        )
        body = await invitation_service.factory_view(db, invitation)
        await db.commit()
        return body
    except BaseException:
        await db.rollback()
        raise


@router.post(
    "/rfq-invitations/{invitation_id}/accept",
    response_model=FactoryInvitationRead,
    responses=_WRITE,
)
async def accept_invitation(
    invitation_id: uuid.UUID, data: VersionWrite, ctx: FactoryMember, db: Db
) -> FactoryInvitationRead:
    return await _respond(db, ctx, invitation_id, data.version, accept=True)


@router.post(
    "/rfq-invitations/{invitation_id}/decline",
    response_model=FactoryInvitationRead,
    responses=_WRITE,
)
async def decline_invitation(
    invitation_id: uuid.UUID, data: DeclineWrite, ctx: FactoryMember, db: Db
) -> FactoryInvitationRead:
    return await _respond(
        db,
        ctx,
        invitation_id,
        data.version,
        accept=False,
        reason=data.reason,
        note=data.note,
    )


@router.get(
    "/rfq-invitations/{invitation_id}/attachments/{file_id}/content",
    responses={
        **_COMMON,
        409: {"description": "file_not_scanned"},
        200: {
            "description": "The buyer's file, as an attachment",
            "content": {t: {} for t in validation.TYPES},
        },
    },
    response_class=Response,
)
async def download_rfq_attachment(
    invitation_id: uuid.UUID, file_id: uuid.UUID, ctx: FactoryViewer, db: Db
) -> StreamingResponse:
    """E20: audited (``rfq.attachment_viewed``) before the bytes are sent."""
    await require_quota("cross_org_download", ctx.user_id, CROSS_ORG_DOWNLOAD)
    try:
        invitation, record = await invitation_service.factory_attachment(
            db, ctx, invitation_id, file_id
        )
        await files_router.ensure_downloadable(record)
        invitation_service.record_attachment_view(db, ctx, invitation)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return files_router.attachment_response(record)


# ───────────────────────── quotations ─────────────────────────


@router.get(
    "/rfq-invitations/{invitation_id}/quotation",
    response_model=FactoryQuotationRead,
    responses=_COMMON,
)
async def get_quotation(
    invitation_id: uuid.UUID, ctx: FactoryViewer, db: Db
) -> FactoryQuotationRead:
    return await quotation_service.factory_read(db, ctx, invitation_id)


async def _commit_quotation(
    db: Db, ctx, invitation_id: uuid.UUID
) -> FactoryQuotationRead:
    body = await quotation_service.factory_read(db, ctx, invitation_id)
    await db.commit()
    return body


@router.put(
    "/rfq-invitations/{invitation_id}/quotation/draft",
    response_model=FactoryQuotationRead,
    responses=_WRITE,
)
async def save_draft(
    invitation_id: uuid.UUID, data: QuotationDraftWrite, ctx: FactoryMember, db: Db
) -> FactoryQuotationRead:
    try:
        await _quotation_quota(ctx.user_id)
        await quotation_service.save_draft(db, ctx, invitation_id, data)
        return await _commit_quotation(db, ctx, invitation_id)
    except BaseException:
        await db.rollback()
        raise


@router.post(
    "/rfq-invitations/{invitation_id}/quotation/draft/from-current",
    response_model=FactoryQuotationRead,
    responses=_WRITE,
)
async def draft_from_current(
    invitation_id: uuid.UUID, data: VersionWrite, ctx: FactoryMember, db: Db
) -> FactoryQuotationRead:
    try:
        await _quotation_quota(ctx.user_id)
        await quotation_service.from_current(db, ctx, invitation_id, data.version)
        return await _commit_quotation(db, ctx, invitation_id)
    except BaseException:
        await db.rollback()
        raise


@router.delete(
    "/rfq-invitations/{invitation_id}/quotation/draft",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE,
)
async def discard_draft(
    invitation_id: uuid.UUID,
    ctx: FactoryMember,
    db: Db,
    version: Annotated[int, Query(ge=1)],
) -> Response:
    try:
        await quotation_service.discard(db, ctx, invitation_id, version)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/rfq-invitations/{invitation_id}/quotation/submit",
    response_model=FactoryQuotationRead,
    responses=_WRITE,
)
async def submit_quotation(
    invitation_id: uuid.UUID,
    data: VersionWrite,
    ctx: FactoryMember,
    db: Db,
    idem: IdemDep,
) -> JSONResponse:
    """E25 (keyed, owner only): Q4 with the deadline rule (PD5-43)."""
    require_owner(ctx)
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        await _quotation_quota(ctx.user_id)
        await quotation_service.submit(db, ctx, invitation_id, data.version)
        body = await quotation_service.factory_read(db, ctx, invitation_id)
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_200_OK, body)


@router.post(
    "/rfq-invitations/{invitation_id}/quotation/withdraw",
    response_model=FactoryQuotationRead,
    responses=_WRITE,
)
async def withdraw_quotation(
    invitation_id: uuid.UUID, data: QuotationWithdrawWrite, ctx: FactoryMember, db: Db
) -> FactoryQuotationRead:
    """E26 (owner only): Q5 with a reason the buyer sees (PD5-59)."""
    require_owner(ctx)
    try:
        await _quotation_quota(ctx.user_id)
        await quotation_service.withdraw(
            db, ctx, invitation_id, data.version, data.reason, data.note
        )
        return await _commit_quotation(db, ctx, invitation_id)
    except BaseException:
        await db.rollback()
        raise


@router.get(
    "/rfq-invitations/{invitation_id}/quotation/revisions/{revision_id}",
    response_model=RevisionRead,
    responses=_COMMON,
)
async def get_revision(
    invitation_id: uuid.UUID, revision_id: uuid.UUID, ctx: FactoryViewer, db: Db
) -> RevisionRead:
    return await quotation_service.factory_revision(db, ctx, invitation_id, revision_id)
