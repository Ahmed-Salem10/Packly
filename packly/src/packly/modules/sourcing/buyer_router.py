"""``/v1/organizations/{org_id}/rfqs``: the buyer's RFQs (Phase 5, Step 5.1;
API contracts section 3.1, E01–E11).

Access: ``BuyerOrgAccess`` (members of a buyer organization; everyone else
404). Viewers read; members create, edit, delete, duplicate and extend;
publish, early close and cancel are owner-only (PD5-53: a member gets 403
``owner_required``). E02 and E11 take an ``Idempotency-Key``; the replay is
served after the access dependency, and ``begin()`` runs before any row lock
(PD5-48). Other writes use ``version``.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from packly.core import user_limits
from packly.core.config import get_settings
from packly.core.idempotency import IdemContext, idempotency
from packly.core.protection import require_quota
from packly.modules.files import router as files_router
from packly.modules.files import validation
from packly.modules.sourcing import (
    award_service,
    dashboard_service,
    directory_service,
    invitation_service,
    quotation_service,
    rfq_service,
    visibility,
)
from packly.modules.sourcing.deps import BuyerMember, BuyerViewer, Db, require_owner
from packly.modules.sourcing.matching import service as suggestion_service
from packly.modules.sourcing.schemas import (
    AwardRead,
    AwardWrite,
    BuyerDashboard,
    BuyerInvitationRead,
    BuyerQuotationRead,
    BuyerQuotationSummary,
    CancelWrite,
    Comparison,
    DeadlineWrite,
    DirectoryFactory,
    DirectoryPage,
    DuplicateWrite,
    InviteWrite,
    RevisionRead,
    RevokeWrite,
    RfqPage,
    RfqRead,
    RfqReplace,
    RfqStatus,
    RfqWrite,
    SuggestionPage,
    VersionWrite,
)

router = APIRouter(prefix="/v1/organizations/{org_id}/rfqs", tags=["RFQs"])
IdemDep = Annotated[IdemContext, Depends(idempotency)]

# Architecture section 9: starting values, not measured.
RFQ_WRITE = (user_limits.Window("hour", 60, 3600),)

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
        "description": "rfq_not_editable / version_mismatch / rfq_incomplete / "
        "deadline_invalid / rfq_not_published / rfq_not_cancellable / "
        "file_not_scanned"
    },
    422: {
        "description": "validation_error / reason_required / file_purpose / "
        "vocabulary_unknown / vocabulary_inactive / vocabulary_mismatch"
    },
}


async def _quota(user_id: uuid.UUID) -> None:
    await require_quota("rfq_write", user_id, RFQ_WRITE)


async def _buyer_read(db: Db, rfq) -> RfqRead:
    """The buyer's view of an RFQ: with its active award (Step 5.3) and its
    contact, which the shared view leaves out."""
    body = await rfq_service.read(db, rfq)
    body.contact_name = rfq.contact_name
    body.contact_phone = rfq.contact_phone
    body.award = await award_service.award_ref(db, rfq)
    return body


@router.get("", response_model=RfqPage, responses=_COMMON)
async def list_rfqs(
    ctx: BuyerViewer,
    db: Db,
    status_filter: Annotated[RfqStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    with_quotations: bool = False,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> RfqPage:
    items, cursor, now = await rfq_service.list_page(
        db,
        ctx.org_id,
        status=status_filter,
        q=q,
        with_quotations=with_quotations,
        after=after,
        limit=limit,
    )
    return RfqPage(items=items, next_cursor=cursor, server_time=now)


@router.post(
    "", response_model=RfqRead, status_code=status.HTTP_201_CREATED, responses=_WRITE
)
async def create_rfq(
    data: RfqWrite, ctx: BuyerMember, db: Db, idem: IdemDep
) -> JSONResponse:
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.create_draft(db, ctx, data)
        body = await _buyer_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_201_CREATED, body)


@router.get("/{rfq_id}", response_model=RfqRead, responses=_COMMON)
async def get_rfq(rfq_id: uuid.UUID, ctx: BuyerViewer, db: Db) -> RfqRead:
    rfq = await rfq_service.get_for_buyer(db, ctx.org_id, rfq_id)
    return await _buyer_read(db, rfq)


async def _commit_read(db: Db, rfq) -> RfqRead:
    body = await _buyer_read(db, rfq)
    await db.commit()
    return body


@router.put("/{rfq_id}", response_model=RfqRead, responses=_WRITE)
async def replace_rfq(
    rfq_id: uuid.UUID, data: RfqReplace, ctx: BuyerMember, db: Db
) -> RfqRead:
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.replace_draft(
            db,
            ctx,
            rfq_id,
            RfqWrite(**data.model_dump(exclude={"version"})),
            data.version,
        )
        return await _commit_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise


@router.delete("/{rfq_id}", status_code=204, responses=_WRITE)
async def delete_rfq(
    rfq_id: uuid.UUID,
    ctx: BuyerMember,
    db: Db,
    version: Annotated[int, Query(ge=1)],
) -> Response:
    try:
        await rfq_service.delete_draft(db, ctx, rfq_id, version)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return Response(status_code=204)


@router.post("/{rfq_id}/publish", response_model=RfqRead, responses=_WRITE)
async def publish_rfq(
    rfq_id: uuid.UUID, data: VersionWrite, ctx: BuyerMember, db: Db
) -> RfqRead:
    require_owner(ctx)
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.publish(db, ctx, rfq_id, data.version)
        return await _commit_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise


@router.post("/{rfq_id}/deadline", response_model=RfqRead, responses=_WRITE)
async def extend_deadline(
    rfq_id: uuid.UUID, data: DeadlineWrite, ctx: BuyerMember, db: Db
) -> RfqRead:
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.extend_deadline(
            db, ctx, rfq_id, data.version, data.quote_deadline
        )
        return await _commit_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise


@router.post("/{rfq_id}/close", response_model=RfqRead, responses=_WRITE)
async def close_rfq(
    rfq_id: uuid.UUID, data: VersionWrite, ctx: BuyerMember, db: Db
) -> RfqRead:
    require_owner(ctx)
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.close_early(db, ctx, rfq_id, data.version)
        return await _commit_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise


@router.post("/{rfq_id}/cancel", response_model=RfqRead, responses=_WRITE)
async def cancel_rfq(
    rfq_id: uuid.UUID, data: CancelWrite, ctx: BuyerMember, db: Db
) -> RfqRead:
    require_owner(ctx)
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.cancel(
            db, ctx, rfq_id, data.version, data.reason, data.note
        )
        return await _commit_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise


@router.get(
    "/{rfq_id}/attachments/{file_id}/content",
    responses={
        **_COMMON,
        409: {"description": "file_not_scanned"},
        200: {
            "description": "The file, as an attachment",
            "content": {t: {} for t in validation.TYPES},
        },
    },
    response_class=Response,
)
async def download_attachment(
    rfq_id: uuid.UUID, file_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> StreamingResponse:
    record = await rfq_service.attachment_file(db, ctx.org_id, rfq_id, file_id)
    await files_router.ensure_downloadable(record)
    return files_router.attachment_response(record)


@router.post(
    "/{rfq_id}/duplicate",
    response_model=RfqRead,
    status_code=status.HTTP_201_CREATED,
    responses=_WRITE,
)
async def duplicate_rfq(
    rfq_id: uuid.UUID, data: DuplicateWrite, ctx: BuyerMember, db: Db, idem: IdemDep
) -> JSONResponse:
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        await _quota(ctx.user_id)
        rfq = await rfq_service.duplicate(db, ctx, rfq_id)
        body = await _buyer_read(db, rfq)
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_201_CREATED, body)


for _hook in (
    rfq_service.refuse_attached_file_delete,
    quotation_service.refuse_attached_file_delete,
):
    if _hook not in files_router.DELETE_HOOKS:
        files_router.DELETE_HOOKS.append(_hook)


# ───────────── Step 5.2: directory (E12) and invitations (E13–E15) ─────────────

# Architecture section 9 (starting values, not measured).
RFQ_INVITE = (user_limits.Window("day", 100, 86400),)
FACTORY_DIRECTORY = (user_limits.Window("hour", 120, 3600),)
# A directory page asks for one logo per factory.
FACTORY_LOGO = (user_limits.Window("hour", 3000, 3600),)
FACTORY_PAGE = (user_limits.Window("hour", 300, 3600),)
FACTORY_PHOTO = (user_limits.Window("hour", 3000, 3600),)

_INVITE: Responses = {
    **_COMMON,
    409: {
        "description": "rfq_not_published / factory_not_eligible / "
        "conflict_of_interest / invitation_exists / invitation_limit / "
        "invitation_has_quotation / invitation_not_active / version_mismatch"
    },
    422: {"description": "validation_error / reason_required"},
}

dashboard_router = APIRouter(
    prefix="/v1/organizations/{org_id}/buyer-dashboard", tags=["RFQs"]
)


@dashboard_router.get("", response_model=BuyerDashboard, responses=_COMMON)
async def buyer_dashboard(ctx: BuyerViewer, db: Db) -> BuyerDashboard:
    """Counts, the last six months and the newest events, for the buyer home."""
    return await dashboard_service.read(db, ctx.org_id)


directory_router = APIRouter(
    prefix="/v1/organizations/{org_id}/factory-directory", tags=["RFQs"]
)


@directory_router.get("", response_model=DirectoryPage, responses=_COMMON)
async def search_directory(
    ctx: BuyerMember,
    db: Db,
    packaging_type_id: uuid.UUID | None = None,
    governorate_id: uuid.UUID | None = None,
    verified: bool | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DirectoryPage:
    """E12: the factories on Packly, verified or not, except the ones their
    owner hid. Members only. Only verified ones can be invited."""
    await require_quota("factory_directory", ctx.user_id, FACTORY_DIRECTORY)
    return await directory_service.search(
        db,
        packaging_type_id=packaging_type_id,
        governorate_id=governorate_id,
        verified=verified,
        q=q,
        after=after,
        limit=limit,
    )


@directory_router.get(
    "/{factory_org_id}/logo/{file_id}/content",
    responses={
        **_COMMON,
        200: {
            "description": "The logo, as an attachment",
            "content": {t: {} for t in sorted(files_router.IMAGE_TYPES)},
        },
    },
    response_class=Response,
)
async def directory_logo(
    factory_org_id: uuid.UUID, file_id: uuid.UUID, ctx: BuyerMember, db: Db
) -> StreamingResponse:
    """The logo of a listed factory, or of one this buyer has invited."""
    await require_quota("factory_logo", ctx.user_id, FACTORY_LOGO)
    record = await directory_service.logo(db, ctx.org_id, factory_org_id, file_id)
    await files_router.ensure_downloadable(record)
    return files_router.attachment_response(record)


@directory_router.get(
    "/{factory_org_id}", response_model=DirectoryFactory, responses=_COMMON
)
async def read_directory_factory(
    factory_org_id: uuid.UUID, ctx: BuyerMember, db: Db
) -> DirectoryFactory:
    """One factory of the directory: its public entry and its gallery. Never
    its phone or its street address."""
    await require_quota("factory_page", ctx.user_id, FACTORY_PAGE)
    return await directory_service.read(db, factory_org_id)


@directory_router.get(
    "/{factory_org_id}/photos/{file_id}/content",
    responses={
        **_COMMON,
        200: {
            "description": "The photo without its metadata, as an attachment",
            "content": {t: {} for t in sorted(files_router.IMAGE_TYPES)},
        },
    },
    response_class=Response,
)
async def directory_photo(
    factory_org_id: uuid.UUID, file_id: uuid.UUID, ctx: BuyerMember, db: Db
) -> Response:
    """A picture of the gallery of a factory of the directory."""
    await require_quota("factory_photo", ctx.user_id, FACTORY_PHOTO)
    record = await directory_service.photo(db, factory_org_id, file_id)
    await files_router.ensure_downloadable(record)
    return await files_router.public_photo_response(record, "photo")


# ───────────── Phase 6A.5: factory suggestions (decision record A-9) ─────────────


def _suggestions_enabled() -> None:
    """E1 (A-9.3): off, the route answers exactly like an unknown path (404),
    before authentication and without a database session."""
    if not get_settings().factory_suggestions_enabled:
        raise StarletteHTTPException(status_code=404)


_SUGGESTIONS: Responses = {
    **_COMMON,
    409: {"description": "rfq_not_published"},
    503: {"description": "suggestions_unavailable (Retry-After) / service_unavailable"},
}


@router.get(
    "/{rfq_id}/factory-suggestions",
    response_model=SuggestionPage,
    responses=_SUGGESTIONS,
    dependencies=[Depends(_suggestions_enabled)],
)
async def factory_suggestions(
    rfq_id: uuid.UUID,
    ctx: BuyerMember,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=suggestion_service.MAX_LIMIT)] = (
        suggestion_service.MAX_LIMIT
    ),
) -> SuggestionPage:
    """Factories suited to an open RFQ, best first (plan v2 3.1). Read-only:
    it never invites; inviting stays E14."""
    return await suggestion_service.suggest(db, ctx, rfq_id, limit=limit)


@router.get(
    "/{rfq_id}/invitations",
    response_model=list[BuyerInvitationRead],
    responses=_COMMON,
)
async def list_invitations(
    rfq_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> list[BuyerInvitationRead]:
    return await invitation_service.buyer_list(db, ctx, rfq_id)


@router.post(
    "/{rfq_id}/invitations",
    response_model=list[BuyerInvitationRead],
    status_code=status.HTTP_201_CREATED,
    responses=_INVITE,
)
async def invite_factories(
    rfq_id: uuid.UUID, data: InviteWrite, ctx: BuyerMember, db: Db, idem: IdemDep
) -> JSONResponse:
    """E14 (keyed): invite 1–20 eligible factories (I1)."""
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        # The quota counts invitations (architecture section 9).
        for _ in data.factory_org_ids:
            await require_quota("rfq_invite", ctx.user_id, RFQ_INVITE)
        rfq, created = await invitation_service.invite(
            db, ctx, rfq_id, data.factory_org_ids
        )
        body = [
            await invitation_service.buyer_read_one(db, rfq, invitation)
            for invitation in created
        ]
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_201_CREATED, body)


@router.post(
    "/{rfq_id}/invitations/{invitation_id}/revoke",
    response_model=BuyerInvitationRead,
    responses=_INVITE,
)
async def revoke_invitation(
    rfq_id: uuid.UUID,
    invitation_id: uuid.UUID,
    data: RevokeWrite,
    ctx: BuyerMember,
    db: Db,
) -> BuyerInvitationRead:
    """E15 (I5): with a reason; the factory is told without it (PD5-59)."""
    try:
        await _quota(ctx.user_id)
        rfq, invitation = await invitation_service.revoke(
            db, ctx, rfq_id, invitation_id, data.version, data.reason, data.note
        )
        body = await invitation_service.buyer_read_one(db, rfq, invitation)
        await db.commit()
        return body
    except BaseException:
        await db.rollback()
        raise


# ───────────── Step 5.3: quotations, comparison and award (E28–E33) ─────────────

AWARD = (user_limits.Window("hour", 10, 3600),)
CROSS_ORG_DOWNLOAD = (user_limits.Window("hour", 200, 3600),)

_AWARD: Responses = {
    **_COMMON,
    409: {
        "description": "rfq_not_closed / award_exists / rfq_not_awardable / "
        "version_mismatch / quotation_not_submitted / revision_superseded / "
        "quotation_expired / invitation_not_accepted / factory_not_verified / "
        "conflict_of_interest / quotation_already_awarded"
    },
    422: {"description": "validation_error"},
}


@router.get(
    "/{rfq_id}/quotations",
    response_model=list[BuyerQuotationSummary],
    responses=_COMMON,
)
async def list_quotations(
    rfq_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> list[BuyerQuotationSummary]:
    """E28: open quotations (PD5-21), in invitation order; never drafts."""
    return await award_service.buyer_list(db, ctx, rfq_id)


@router.get("/{rfq_id}/comparison", response_model=Comparison, responses=_COMMON)
async def get_comparison(rfq_id: uuid.UUID, ctx: BuyerViewer, db: Db) -> Comparison:
    """E31: submitted quotations only; no score or ranking (FR-AWD-05)."""
    return await award_service.comparison(db, ctx, rfq_id)


@router.get(
    "/{rfq_id}/quotations/{quotation_id}",
    response_model=BuyerQuotationRead,
    responses=_COMMON,
)
async def get_quotation(
    rfq_id: uuid.UUID, quotation_id: uuid.UUID, ctx: BuyerViewer, db: Db
) -> BuyerQuotationRead:
    """E29: the current revision and labelled history (PD5-41, PD5-57 b)."""
    return await award_service.buyer_read(db, ctx, rfq_id, quotation_id)


@router.get(
    "/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}",
    response_model=RevisionRead,
    responses=_COMMON,
)
async def get_quotation_revision(
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    revision_id: uuid.UUID,
    ctx: BuyerViewer,
    db: Db,
) -> RevisionRead:
    """E30: any submitted revision; drafts are 404."""
    return await award_service.buyer_revision(
        db, ctx, rfq_id, quotation_id, revision_id
    )


@router.get(
    "/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}"
    "/attachments/{file_id}/content",
    responses={
        **_COMMON,
        409: {"description": "file_not_scanned"},
        200: {
            "description": "The file, as an attachment.",
            "content": {t: {} for t in validation.TYPES},
        },
    },
    response_class=Response,
)
async def download_quotation_attachment(
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    revision_id: uuid.UUID,
    file_id: uuid.UUID,
    ctx: BuyerViewer,
    db: Db,
) -> StreamingResponse:
    """E32: audited (``quotation.attachment_viewed``) before the bytes."""
    await require_quota("cross_org_download", ctx.user_id, CROSS_ORG_DOWNLOAD)
    try:
        quotation, record = await visibility.buyer_attachment(
            db, ctx.org_id, rfq_id, quotation_id, revision_id, file_id
        )
        await files_router.ensure_downloadable(record)
        award_service.record_attachment_view(db, ctx, quotation)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return files_router.attachment_response(record)


@router.post(
    "/{rfq_id}/award",
    response_model=AwardRead,
    status_code=status.HTTP_201_CREATED,
    responses=_AWARD,
)
async def award_rfq(
    rfq_id: uuid.UUID, data: AwardWrite, ctx: BuyerMember, db: Db, idem: IdemDep
) -> JSONResponse:
    """E33 (A1, keyed, owner only): the award, the RFQ state and the order
    with its snapshot in one transaction (PD5-08). A removed member's
    replay is refused by the access dependency before the stored body."""
    require_owner(ctx)
    if (replay := await idem.begin(scope=str(ctx.user_id))) is not None:
        return replay
    try:
        await require_quota("award", ctx.user_id, AWARD)
        record, order, rfq = await award_service.award(db, ctx, rfq_id, data)
        body = AwardRead(
            award_id=record.id,
            order_id=order.id,
            order_number=order.number,
            rfq=await _buyer_read(db, rfq),
        )
    except BaseException:
        await db.rollback()
        raise
    return await idem.complete(status.HTTP_201_CREATED, body)
