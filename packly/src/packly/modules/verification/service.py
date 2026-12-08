"""Verification transitions T1–T11 (requirements 8.3; technical design 3.3, 3.6).

Every transition runs in one transaction and takes the organization row lock
first (``SELECT ... FOR UPDATE``), the lock shared with profile writes,
staff catalog writes, membership changes and the legacy switch. Staff
actions then run the conflict-of-interest check (PD-10) after the lock.
Requests change through guarded updates (``status = 'submitted'`` and the
expected ``version``). A verification *event* takes the next value of the
organization's ``verification_seq`` under the same lock; a failure rolls
back everything, the counter included (S8).

The database proves the grant invariant (M4); this service orders its
writes so the invariant holds after every statement: the pointer is set
after the grant exists, and cleared before the grant is revoked.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.config import get_settings
from packly.core.errors import AppError, Forbidden, NotFound
from packly.modules.catalog import profile
from packly.modules.catalog.models import Factory
from packly.modules.files.models import Files
from packly.modules.files.scanning import scanner_required
from packly.modules.identity.conflicts import has_conflict
from packly.modules.identity.models import MembershipType, Organizations, OrgType
from packly.modules.verification import requirements as req
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
    VerificationRequestDocument,
)

log = structlog.get_logger(__name__)

OPEN = "submitted"


# ───────────────────────── errors ─────────────────────────
def state_changed() -> AppError:
    return AppError(
        "verification_state_changed",
        "The verification state changed; reload and retry.",
        409,
    )


def already_open() -> AppError:
    return AppError(
        "verification_already_open", "A verification request is already open.", 409
    )


def owner_required() -> AppError:
    return AppError(
        "verification_owner_required",
        "Only the organization owner can do this.",
        403,
    )


def field_locked(fields: Sequence[str]) -> AppError:
    return AppError(
        "verification_field_locked",
        "These fields cannot change now: they are under verification.",
        409,
        details={"fields": sorted(fields)},
    )


def version_mismatch() -> AppError:
    return AppError(
        "version_mismatch", "This request was changed; reload and retry.", 409
    )


def documents_missing(types: Sequence[str]) -> AppError:
    return AppError(
        "verification_documents_missing",
        "Required documents are missing.",
        422,
        details={"document_types": sorted(types)},
    )


def documents_not_accepted() -> AppError:
    return AppError(
        "verification_documents_not_accepted",
        "Every required document must be accepted first.",
        409,
    )


def document_needs_replacement() -> AppError:
    return AppError(
        "verification_document_needs_replacement",
        "A document marked for changes must be replaced by a new upload.",
        422,
    )


def document_purpose() -> AppError:
    return AppError(
        "file_purpose_mismatch",
        "Only files uploaded for verification can be attached.",
        422,
    )


def not_scanned() -> AppError:
    return AppError(
        "file_not_scanned", "This file was not scanned; upload it again.", 409
    )


def profile_incomplete(items: Sequence[str]) -> AppError:
    return AppError(
        "verification_profile_incomplete",
        "Complete the required profile items first.",
        409,
        details={"items": list(items)},
    )


def cooldown(until: datetime) -> AppError:
    return AppError(
        "verification_cooldown",
        "A new request cannot be submitted yet.",
        409,
        details={"retry_after": until.isoformat()},
    )


def explanation_required() -> AppError:
    return AppError(
        "verification_explanation_required",
        "The reason 'other' needs an explanation for the factory.",
        422,
    )


def flag_required() -> AppError:
    return AppError(
        "verification_flag_required",
        "Flag at least one document, or give a profile reason.",
        422,
    )


def exception_note_required() -> AppError:
    return AppError(
        "verification_exception_note_required",
        "An evidence exception needs an internal note.",
        422,
    )


def request_not_found() -> NotFound:
    return NotFound("verification_request")


def conflict_of_interest() -> AppError:
    return AppError(
        "conflict_of_interest",
        "You are or were a member of this organization and cannot act on it.",
        403,
    )


# ───────────────────────── hooks (Step 4.5) ─────────────────────────
@dataclass(frozen=True)
class Transition:
    """A committed-with-the-caller transition, for notifications."""

    name: str  # T1 ... T11
    organization_id: uuid.UUID
    request_id: uuid.UUID | None
    actor_id: uuid.UUID | None


# Run inside the transition's transaction, after its writes (PD-11: the
# email is enqueued in the decision's transaction).
TRANSITION_HOOKS: list[Callable[[AsyncSession, Transition], Awaitable[None]]] = []


async def _emit(session: AsyncSession, transition: Transition) -> None:
    for hook in TRANSITION_HOOKS:
        await hook(session, transition)


# ───────────────────────── reads ─────────────────────────
async def lock_org(session: AsyncSession, org_id: uuid.UUID) -> Organizations | None:
    return await session.scalar(
        select(Organizations)
        .where(Organizations.id == org_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def lock_factory_org(session: AsyncSession, org_id: uuid.UUID) -> Organizations:
    org = await lock_org(session, org_id)
    if org is None or org.type != OrgType.factory:
        raise NotFound("organization")
    return org


async def active_grant(
    session: AsyncSession, org_id: uuid.UUID
) -> VerificationGrant | None:
    return await session.scalar(
        select(VerificationGrant).where(
            VerificationGrant.organization_id == org_id, VerificationGrant.active
        )
    )


async def open_request(
    session: AsyncSession, org_id: uuid.UUID, *, lock: bool = False
) -> VerificationRequest | None:
    query = select(VerificationRequest).where(
        VerificationRequest.organization_id == org_id,
        VerificationRequest.status == OPEN,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


async def documents(
    session: AsyncSession, request_id: uuid.UUID
) -> list[VerificationRequestDocument]:
    return list(
        (
            await session.scalars(
                select(VerificationRequestDocument)
                .where(VerificationRequestDocument.request_id == request_id)
                .order_by(
                    VerificationRequestDocument.document_type,
                    VerificationRequestDocument.file_id,
                )
            )
        ).all()
    )


async def display_state(session: AsyncSession, org_id: uuid.UUID) -> str:
    """Technical design 3.6, in order; the first match wins."""
    opened = await open_request(session, org_id)
    grant = await active_grant(session, org_id)
    if opened is not None and opened.kind == "review":
        return "under_review"
    if grant is not None:
        return "verified_re_review" if opened is not None else "verified"
    latest_request = (
        await session.execute(
            select(VerificationRequest.event_seq, VerificationRequest.status)
            .where(
                VerificationRequest.organization_id == org_id,
                VerificationRequest.event_seq.is_not(None),
            )
            .order_by(VerificationRequest.event_seq.desc())
            .limit(1)
        )
    ).one_or_none()
    latest_revocation = await session.scalar(
        select(func.max(VerificationGrant.revoked_seq)).where(
            VerificationGrant.organization_id == org_id
        )
    )
    request_seq = latest_request.event_seq if latest_request else 0
    if latest_revocation is not None and latest_revocation > request_seq:
        return "revoked"
    if latest_request is not None:
        if latest_request.status == "changes_requested":
            return "action_needed"
        if latest_request.status == "rejected":
            return "rejected"
    return "unverified"


# ───────────────────────── helpers ─────────────────────────
async def _next_seq(session: AsyncSession, org_id: uuid.UUID) -> int:
    """Allocate the next event value under the organization lock."""
    value = await session.scalar(
        update(Organizations)
        .where(Organizations.id == org_id)
        .values(verification_seq=Organizations.verification_seq + 1)
        .returning(Organizations.verification_seq)
        .execution_options(synchronize_session=False)
    )
    assert value is not None
    return int(value)


async def _set_pointer(
    session: AsyncSession, org_id: uuid.UUID, grant_id: uuid.UUID | None
) -> None:
    await session.execute(
        update(Organizations)
        .where(Organizations.id == org_id)
        .values(verification_grant_id=grant_id, verified=grant_id is not None)
        .execution_options(synchronize_session=False)
    )


async def snapshot(session: AsyncSession, org: Organizations) -> dict:
    """Server-built allow-list of the fields under review (TD-6)."""
    factory = await profile.get_for_org(session, org.id)
    data: dict[str, object] = {"organization_name": org.name}
    if factory is not None:
        values = await profile.value_codes(session, factory.id)
        data |= {
            "name": factory.name,
            "kind": factory.kind.value,
            "governorate": factory.governorate,
            "city": factory.city,
            "address": factory.address,
            "coverage": sorted(v.code for v in values["governorate"]),
        }
    return data


@dataclass(frozen=True)
class DocumentIn:
    file_id: uuid.UUID
    document_type: str


async def _check_files(
    session: AsyncSession, org_id: uuid.UUID, items: Sequence[DocumentIn]
) -> None:
    ids = [d.file_id for d in items]
    if len(set(ids)) != len(ids):
        raise AppError("validation_error", "A file can be attached only once.", 422)
    found = {
        f.id: f
        for f in (
            await session.scalars(
                select(Files)
                .where(
                    Files.id.in_(ids),
                    Files.organization_id == org_id,
                    Files.status == "active",
                )
                .with_for_update()
            )
        ).all()
    }
    for file_id in ids:
        record = found.get(file_id)
        if record is None:  # another org's file is the same 404
            raise NotFound("file")
        if record.purpose != "verification":
            raise document_purpose()
        if scanner_required() and record.scanned_at is None:
            raise not_scanned()


async def _needs_replacement(
    session: AsyncSession, org_id: uuid.UUID
) -> set[uuid.UUID]:
    """Files flagged ``needs_changes`` in the org's latest decided request."""
    latest = await session.scalar(
        select(VerificationRequest.id)
        .where(
            VerificationRequest.organization_id == org_id,
            VerificationRequest.event_seq.is_not(None),
        )
        .order_by(VerificationRequest.event_seq.desc())
        .limit(1)
    )
    if latest is None:
        return set()
    return set(
        (
            await session.scalars(
                select(VerificationRequestDocument.file_id).where(
                    VerificationRequestDocument.request_id == latest,
                    VerificationRequestDocument.review_status == "needs_changes",
                )
            )
        ).all()
    )


async def _check_cooldown(session: AsyncSession, org_id: uuid.UUID) -> None:
    hours = get_settings().verification_resubmit_cooldown_hours
    if hours <= 0:
        return
    last = await session.scalar(
        select(func.max(VerificationRequest.decided_at)).where(
            VerificationRequest.organization_id == org_id,
            VerificationRequest.status.in_(("changes_requested", "rejected")),
        )
    )
    if last is not None:
        until = last + timedelta(hours=hours)
        if until > datetime.now(UTC):
            raise cooldown(until)


def _required_types(factory: Factory | None) -> tuple[str, ...]:
    return req.required_for(factory.kind if factory else "factory")


def _attach(
    session: AsyncSession,
    request: VerificationRequest,
    items: Sequence[DocumentIn],
) -> None:
    for item in items:
        session.add(
            VerificationRequestDocument(
                request_id=request.id,
                organization_id=request.organization_id,
                file_id=item.file_id,
                document_type=item.document_type,
            )
        )


def _record(
    session: AsyncSession,
    action: audit.AuditAction,
    *,
    org_id: uuid.UUID,
    target_type: str,
    target_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    metadata: dict[str, object],
) -> None:
    audit.record(
        session,
        action=action,
        target_type=target_type,
        target_id=target_id,
        actor_user_id=actor_id,
        organization_id=org_id,
        metadata=metadata,
    )


async def _ensure_no_conflict(
    session: AsyncSession, actor_id: uuid.UUID, org_id: uuid.UUID, action: str
) -> None:
    if await has_conflict(session, actor_id, org_id):
        # Refusals are logged, not audited (PD-10; audit rows record success).
        log.warning(
            "verification_conflict_refused",
            actor_id=str(actor_id),
            organization_id=str(org_id),
            action=action,
        )
        raise conflict_of_interest()


def _reasons(
    codes: Sequence[str], allowed: Sequence[str], staff_note: str | None
) -> list[str]:
    unique = list(dict.fromkeys(codes))
    if not unique or any(c not in allowed for c in unique):
        raise AppError("validation_error", "Unknown or missing reason code.", 422)
    if "other" in unique and not staff_note:
        raise explanation_required()
    return unique


# ───────────────────────── factory side ─────────────────────────
async def _owner_lock(
    session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID
) -> Organizations:
    role = await profile.lock_as_member(session, org_id, actor_id)
    if role != MembershipType.owner:
        raise owner_required()
    org = await session.get(Organizations, org_id, populate_existing=True)
    assert org is not None
    return org


async def submit(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    items: Sequence[DocumentIn],
) -> VerificationRequest:
    """T1. A ``review`` without an active grant, a ``re_review`` with one."""
    from packly.modules.catalog.capability_router import build_overview

    org = await _owner_lock(session, org_id, actor_id)
    if await open_request(session, org_id) is not None:
        raise already_open()
    factory = await profile.get_for_org(session, org_id)
    overview = await build_overview(session, org_id)
    missing = [i.item for i in overview.completeness if i.required and not i.done]
    if factory is None or missing:
        raise profile_incomplete(missing or ["basics"])
    await _check_cooldown(session, org_id)
    grant = await active_grant(session, org_id)
    kind = "re_review" if grant is not None else "review"

    await _check_files(session, org_id, items)
    flagged = await _needs_replacement(session, org_id)
    if any(i.file_id in flagged for i in items):
        raise document_needs_replacement()
    present = {i.document_type for i in items}
    if kind == "review" or (grant is not None and grant.kind != "review"):
        missing_types = set(_required_types(factory)) - present
        if missing_types:
            raise documents_missing(sorted(missing_types))
    elif not items:
        raise documents_missing([])

    request = VerificationRequest(
        organization_id=org_id,
        kind=kind,
        status=OPEN,
        submitted_by=actor_id,
        profile_snapshot=await snapshot(session, org),
    )
    session.add(request)
    try:
        await session.flush()
    except IntegrityError:
        raise already_open() from None
    _attach(session, request, items)
    await session.flush()
    _record(
        session,
        "verification.submitted",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"kind": kind, "source": "factory"},
    )
    await _emit(session, Transition("T1", org_id, request.id, actor_id))
    return request


async def add_documents(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    version: int,
    items: Sequence[DocumentIn],
) -> VerificationRequest:
    """Owner adds evidence to an open re-review (PD-22: migrated and override
    grants need the full set before approval)."""
    await _owner_lock(session, org_id, actor_id)
    request = await open_request(session, org_id, lock=True)
    if request is None or request.id != request_id:
        if await _request_in_org(session, request_id, org_id) is None:
            raise request_not_found()
        raise state_changed()
    if request.kind != "re_review":
        raise state_changed()
    if request.version != version:
        raise version_mismatch()
    if not items:
        raise documents_missing([])
    existing = {d.file_id for d in await documents(session, request.id)}
    if any(i.file_id in existing for i in items):
        raise AppError("validation_error", "A file can be attached only once.", 422)
    await _check_files(session, org_id, items)
    _attach(session, request, items)
    request.version += 1
    await session.flush()
    _record(
        session,
        "verification.documents_added",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"document_types": sorted({i.document_type for i in items})},
    )
    return request


async def _request_in_org(
    session: AsyncSession, request_id: uuid.UUID, org_id: uuid.UUID
) -> VerificationRequest | None:
    return await session.scalar(
        select(VerificationRequest).where(
            VerificationRequest.id == request_id,
            VerificationRequest.organization_id == org_id,
        )
    )


async def withdraw(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    version: int,
) -> VerificationRequest:
    """T2: the owner withdraws an open ``review`` (never a re-review, PD-7)."""
    await _owner_lock(session, org_id, actor_id)
    request = await _request_in_org(session, request_id, org_id)
    if request is None:
        raise request_not_found()
    if request.status != OPEN or request.kind != "review":
        raise state_changed()
    if request.version != version:
        raise version_mismatch()
    request.status = "withdrawn"
    request.version += 1
    await session.flush()
    _record(
        session,
        "verification.withdrawn",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"kind": "review", "source": "factory"},
    )
    await _emit(session, Transition("T2", org_id, request.id, actor_id))
    return request


# ───────────────────────── T7: locked-field edits ─────────────────────────
async def _open_re_review(
    session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID, source: str
) -> None:
    """T7 (PD-7 a): the edit is saved, then the system opens a re-review that
    carries the documents of the latest approved request (``pending``). A
    ``migrated`` or ``override`` grant has none: the owner attaches the full
    set before it can be approved (PD-22)."""
    org = await session.get(Organizations, org_id, populate_existing=True)
    assert org is not None
    request = VerificationRequest(
        organization_id=org_id,
        kind="re_review",
        status=OPEN,
        submitted_by=actor_id,
        profile_snapshot=await snapshot(session, org),
    )
    session.add(request)
    await session.flush()
    approved = await session.scalar(
        select(VerificationRequest.id)
        .where(
            VerificationRequest.organization_id == org_id,
            VerificationRequest.status == "approved",
        )
        .order_by(VerificationRequest.event_seq.desc())
        .limit(1)
    )
    grant = await active_grant(session, org_id)
    if approved is not None and grant is not None and grant.kind == "review":
        for doc in await documents(session, approved):
            session.add(
                VerificationRequestDocument(
                    request_id=request.id,
                    organization_id=org_id,
                    file_id=doc.file_id,
                    document_type=doc.document_type,
                )
            )
    await session.flush()
    _record(
        session,
        "verification.submitted",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"kind": "re_review", "source": source},
    )
    await _emit(session, Transition("T7", org_id, request.id, actor_id))


async def guard_locked_change(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_role: str | None,
    source: str,
    fields: frozenset[str],
) -> Callable[[], Awaitable[None]] | None:
    """The R-LOCK rule for one organization, called under its lock.

    Factory side: open request → 409; active grant → owner only, and the
    change opens a re-review after it is written (T7). Staff side (PD-24):
    open request or active grant → 409.
    """
    locked = fields & (req.LOCKED_PROFILE_FIELDS | {"org_id", "organization_name"})
    if not locked:
        return None
    opened = await open_request(session, org_id)
    if opened is not None:
        raise field_locked(sorted(locked))
    grant = await active_grant(session, org_id)
    if grant is None:
        return None
    if source == "staff":
        raise field_locked(sorted(locked))
    if actor_role != MembershipType.owner.value:
        raise owner_required()

    async def after() -> None:
        await _open_re_review(session, org_id, actor_id, "profile_edit")

    return after


async def profile_guard(
    session: AsyncSession, change: profile.ProfileChange
) -> Callable[[], Awaitable[None]] | None:
    return await guard_locked_change(
        session,
        org_id=change.organization_id,
        actor_id=change.actor_id,
        actor_role=change.actor_role,
        source=change.source,
        fields=change.fields,
    )


# ───────────────────────── staff side ─────────────────────────
@dataclass
class Locked:
    org: Organizations
    request: VerificationRequest
    docs: list[VerificationRequestDocument] = field(default_factory=list)


async def _lock_request(
    session: AsyncSession, request_id: uuid.UUID, actor_id: uuid.UUID, action: str
) -> Locked:
    org_id = await session.scalar(
        select(VerificationRequest.organization_id).where(
            VerificationRequest.id == request_id
        )
    )
    if org_id is None:
        raise request_not_found()
    org = await lock_factory_org(session, org_id)
    await _ensure_no_conflict(session, actor_id, org_id, action)
    request = await session.scalar(
        select(VerificationRequest)
        .where(VerificationRequest.id == request_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert request is not None
    return Locked(org, request, await documents(session, request_id))


def _guard_open(request: VerificationRequest, version: int) -> None:
    if request.status != OPEN:
        raise state_changed()
    if request.version != version:
        raise version_mismatch()


async def review_document(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    file_id: uuid.UUID,
    version: int,
    status: str,
    reason: str | None,
) -> VerificationRequest:
    """T3: accept a document, or flag it with a change reason."""
    locked = await _lock_request(session, request_id, actor_id, "T3")
    _guard_open(locked.request, version)
    doc = next((d for d in locked.docs if d.file_id == file_id), None)
    if doc is None:
        raise NotFound("document")
    if status == "accepted":
        reason = None
    elif reason not in req.CHANGE_REASONS:
        raise AppError("validation_error", "A flagged document needs a reason.", 422)
    doc.review_status = status
    doc.review_reason = reason
    locked.request.version += 1
    await session.flush()
    _record(
        session,
        "verification.document_reviewed",
        org_id=locked.org.id,
        target_type="verification_request",
        target_id=request_id,
        actor_id=actor_id,
        metadata={"document_type": doc.document_type, "review_status": status},
    )
    return locked.request


def _decide(
    request: VerificationRequest,
    *,
    status: str,
    actor_id: uuid.UUID,
    seq: int,
    reasons: list[str],
    staff_note: str | None,
    internal_note: str | None,
) -> None:
    request.status = status
    request.decided_by = actor_id
    request.decided_at = datetime.now(UTC)
    request.event_seq = seq
    request.reason_codes = reasons
    request.staff_note = staff_note
    request.internal_note = internal_note
    request.version += 1


async def approve(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    version: int,
    staff_note: str | None,
    internal_note: str | None,
    evidence_exception: bool,
) -> VerificationRequest:
    """T4 (review: creates the grant) and T8 (re-review: grant unchanged)."""
    locked = await _lock_request(session, request_id, actor_id, "approve")
    request, org_id = locked.request, locked.org.id
    _guard_open(request, version)
    grant = await active_grant(session, org_id)
    factory = await profile.get_for_org(session, org_id)
    accepted = {d.document_type for d in locked.docs if d.review_status == "accepted"}
    if any(d.review_status != "accepted" for d in locked.docs):
        raise documents_not_accepted()
    reasons: list[str] = []
    if request.kind == "review":
        if grant is not None or evidence_exception:
            raise state_changed() if grant is not None else documents_not_accepted()
        if set(_required_types(factory)) - accepted:
            raise documents_not_accepted()
    else:
        if grant is None:
            raise state_changed()
        full_set_needed = grant.kind != "review"
        if full_set_needed and set(_required_types(factory)) - accepted:
            if not evidence_exception:
                raise documents_not_accepted()
            if not internal_note:
                raise exception_note_required()
            reasons = [req.EVIDENCE_EXCEPTION]
        elif evidence_exception:
            raise AppError(
                "validation_error", "No evidence exception is needed here.", 422
            )
    seq = await _next_seq(session, org_id)
    _decide(
        request,
        status="approved",
        actor_id=actor_id,
        seq=seq,
        reasons=reasons,
        staff_note=staff_note,
        internal_note=internal_note,
    )
    await session.flush()
    if request.kind == "review":
        # The grant is its own event: a request and a grant never share a
        # value (technical design 3.6).
        new = VerificationGrant(
            organization_id=org_id,
            kind="review",
            request_id=request.id,
            granted_by=actor_id,
            granted_seq=await _next_seq(session, org_id),
        )
        session.add(new)
        await session.flush()
        await _set_pointer(session, org_id, new.id)
    _record(
        session,
        "verification.approved",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"kind": request.kind, "reasons": reasons},
    )
    name = "T4" if request.kind == "review" else "T8"
    await _emit(session, Transition(name, org_id, request.id, actor_id))
    return request


async def request_changes(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    version: int,
    reasons: Sequence[str],
    staff_note: str | None,
    internal_note: str | None,
) -> VerificationRequest:
    """T5: only for a ``review`` (PD-7: a re-review is approved or rejected)."""
    locked = await _lock_request(session, request_id, actor_id, "T5")
    request = locked.request
    _guard_open(request, version)
    if request.kind != "review":
        raise state_changed()
    codes = _reasons(reasons, req.CHANGE_REASONS, staff_note)
    flagged = any(d.review_status == "needs_changes" for d in locked.docs)
    if not flagged and not (set(codes) & req.PROFILE_REASONS):
        raise flag_required()
    seq = await _next_seq(session, locked.org.id)
    _decide(
        request,
        status="changes_requested",
        actor_id=actor_id,
        seq=seq,
        reasons=codes,
        staff_note=staff_note,
        internal_note=internal_note,
    )
    await session.flush()
    _record(
        session,
        "verification.changes_requested",
        org_id=locked.org.id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"reasons": codes},
    )
    await _emit(session, Transition("T5", locked.org.id, request.id, actor_id))
    return request


async def _revoke(
    session: AsyncSession,
    grant: VerificationGrant,
    *,
    actor_id: uuid.UUID,
    reason: str,
    note: str | None,
    seq: int | None,
    by_request: uuid.UUID | None,
) -> None:
    await _set_pointer(session, grant.organization_id, None)  # the FK needs this first
    grant.active = False
    grant.revoked_at = datetime.now(UTC)
    grant.revoked_by = actor_id
    grant.revoke_reason = reason
    grant.revoke_note = note
    grant.revoked_seq = seq
    grant.revoked_by_request_id = by_request
    await session.flush()


async def reject(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    version: int,
    reasons: Sequence[str],
    staff_note: str | None,
    internal_note: str | None,
) -> VerificationRequest:
    """T6 (review) and T9 (re-review: the grant is revoked by the same event)."""
    locked = await _lock_request(session, request_id, actor_id, "reject")
    request, org_id = locked.request, locked.org.id
    _guard_open(request, version)
    codes = _reasons(reasons, req.REJECT_REASONS, staff_note)
    grant = await active_grant(session, org_id)
    if request.kind == "re_review" and grant is None:
        raise state_changed()
    seq = await _next_seq(session, org_id)
    _decide(
        request,
        status="rejected",
        actor_id=actor_id,
        seq=seq,
        reasons=codes,
        staff_note=staff_note,
        internal_note=internal_note,
    )
    await session.flush()
    _record(
        session,
        "verification.rejected",
        org_id=org_id,
        target_type="verification_request",
        target_id=request.id,
        actor_id=actor_id,
        metadata={"kind": request.kind, "reasons": codes},
    )
    if request.kind == "re_review":
        assert grant is not None
        await _revoke(
            session,
            grant,
            actor_id=actor_id,
            reason=req.RE_REVIEW_REJECTED,
            note=None,
            seq=None,
            by_request=request.id,
        )
        _record(
            session,
            "verification.revoked",
            org_id=org_id,
            target_type="verification_grant",
            target_id=grant.id,
            actor_id=actor_id,
            metadata={"reason": req.RE_REVIEW_REJECTED, "source": "re_review"},
        )
    name = "T6" if request.kind == "review" else "T9"
    await _emit(session, Transition(name, org_id, request.id, actor_id))
    return request


async def revoke(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    org_id: uuid.UUID,
    reason: str,
    note: str | None,
) -> VerificationGrant:
    """T10: revoke the active grant; an open re-review is withdrawn by the
    system (not an event)."""
    await lock_factory_org(session, org_id)
    await _ensure_no_conflict(session, actor_id, org_id, "T10")
    if reason not in req.REVOKE_REASONS:
        raise AppError("validation_error", "Unknown revocation reason.", 422)
    if reason == "other" and not note:
        raise explanation_required()
    grant = await active_grant(session, org_id)
    if grant is None:
        raise state_changed()
    seq = await _next_seq(session, org_id)
    await _revoke(
        session,
        grant,
        actor_id=actor_id,
        reason=reason,
        note=note,
        seq=seq,
        by_request=None,
    )
    _record(
        session,
        "verification.revoked",
        org_id=org_id,
        target_type="verification_grant",
        target_id=grant.id,
        actor_id=actor_id,
        metadata={"reason": reason, "source": "staff"},
    )
    opened = await open_request(session, org_id, lock=True)
    if opened is not None:  # only a re-review can be open next to a grant
        opened.status = "withdrawn"
        opened.version += 1
        await session.flush()
        _record(
            session,
            "verification.withdrawn",
            org_id=org_id,
            target_type="verification_request",
            target_id=opened.id,
            actor_id=None,  # the system, as part of T10
            metadata={"kind": opened.kind, "source": "system"},
        )
    await _emit(session, Transition("T10", org_id, None, actor_id))
    return grant


async def override(
    session: AsyncSession, *, actor_id: uuid.UUID, org_id: uuid.UUID, note: str
) -> VerificationGrant:
    """T11: a staff owner grants without a request (reason ``staff_override``,
    a required note)."""
    await lock_factory_org(session, org_id)
    await _ensure_no_conflict(session, actor_id, org_id, "T11")
    if await active_grant(session, org_id) is not None:
        raise state_changed()
    if await open_request(session, org_id) is not None:
        raise state_changed()
    seq = await _next_seq(session, org_id)
    grant = VerificationGrant(
        organization_id=org_id,
        kind="override",
        granted_by=actor_id,
        granted_seq=seq,
        note=note,
    )
    session.add(grant)
    await session.flush()
    await _set_pointer(session, org_id, grant.id)
    _record(
        session,
        "verification.override_granted",
        org_id=org_id,
        target_type="verification_grant",
        target_id=grant.id,
        actor_id=actor_id,
        metadata={},
    )
    await _emit(session, Transition("T11", org_id, None, actor_id))
    return grant


# ───────────────────────── files ─────────────────────────
async def refuse_attached_file_delete(
    session: AsyncSession, file_id: uuid.UUID
) -> None:
    """Evidence is immutable: a file attached to any request cannot be
    deleted (requirements 8.4)."""
    attached = await session.scalar(
        select(VerificationRequestDocument.file_id)
        .where(VerificationRequestDocument.file_id == file_id)
        .limit(1)
    )
    if attached is not None:
        raise AppError(
            "file_in_use", "This file is evidence for a verification request.", 409
        )


def ensure_role(role: MembershipType) -> None:
    if role == MembershipType.viewer:
        raise Forbidden("Insufficient role")
