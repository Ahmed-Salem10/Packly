"""The RFQ lifecycle (Phase 5, Step 5.1; workflows section 2, R1–R11).

Every write locks the RFQ (``locks.lock_rfq``) and only then reads the
database clock (PD5-43). Reads never write: a published RFQ whose deadline
has passed is shown and treated as ``closed`` (``effective_status``); the
close is recorded by the closing job or by the first award or cancel that
needs it (``record_due_close``, PD5-44). The database backs every rule here
with CHECKs and triggers (INV-01, INV-03).

Roles (PD5-53): members and owners create, edit, delete, duplicate and
extend; publish, early close and cancel are owner-only (``require_owner``
in the router). Viewers read.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.config import get_settings
from packly.core.errors import AppError, NotFound
from packly.core.pagination import decode_cursor, encode_cursor
from packly.modules.catalog.vocabulary import service as vocabulary
from packly.modules.catalog.vocabulary.models import VocabularyValue
from packly.modules.designs.models import DesignVersion, RfqDesign
from packly.modules.files import scanning
from packly.modules.files.models import Files
from packly.modules.sourcing import clock, locks
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.models import (
    Quotation,
    QuotationItem,
    QuotationRevision,
    Rfq,
    RfqAttachment,
    RfqItem,
    RfqItemAttribute,
    RfqItemFinish,
)
from packly.modules.sourcing.schemas import (
    AttachmentRead,
    AttributeRead,
    DesignRefRead,
    RfqItemRead,
    RfqRead,
    RfqSummary,
    RfqWrite,
    ValueRead,
)

MAX_DEADLINE = timedelta(days=60)


def min_deadline() -> timedelta:
    """FR-RFQ-07: one hour (a test setting may shorten it, Step 5.5)."""
    return timedelta(seconds=get_settings().rfq_min_deadline_seconds)


# ───────────────────────── errors ─────────────────────────


def rfq_not_found() -> AppError:
    return NotFound("rfq")


def not_editable() -> AppError:
    return AppError("rfq_not_editable", "Only a draft RFQ can be changed.", 409)


def version_mismatch() -> AppError:
    return AppError("version_mismatch", "This RFQ was changed; reload and retry.", 409)


def not_published() -> AppError:
    return AppError("rfq_not_published", "This RFQ is not open for quotations.", 409)


def deadline_invalid(reason: str) -> AppError:
    return AppError(
        "deadline_invalid",
        "The quotation deadline is not allowed.",
        409,
        details={"reason": reason},
    )


def reason_required() -> AppError:
    return AppError(
        "reason_required", "A reason (and a note for other) is required.", 422
    )


def file_not_scanned() -> AppError:
    return AppError(
        "file_not_scanned", "This file was not scanned; upload it again.", 409
    )


# ───────────────────────── status ─────────────────────────


def effective_status(rfq: Rfq, now: datetime) -> str:
    """A stored ``published`` RFQ past its deadline is ``closed`` (FR-RFQ-09)."""
    if (
        rfq.status == "published"
        and rfq.quote_deadline is not None
        and now >= rfq.quote_deadline
    ):
        return "closed"
    return rfq.status


def is_open(rfq: Rfq, now: datetime) -> bool:
    return effective_status(rfq, now) == "published"


def check_version(expected: int, actual: int) -> None:
    if expected != actual:
        raise version_mismatch()


# Called with (session, rfq) in the transaction that records a close or a
# cancellation (Step 5.2 registers the invitee notifications).
RfqHook = Callable[[AsyncSession, Rfq], Awaitable[None]]
CLOSE_HOOKS: list[RfqHook] = []
CANCEL_HOOKS: list[RfqHook] = []
EXTEND_HOOKS: list[RfqHook] = []


def _audit(
    db: AsyncSession,
    action: audit.AuditAction,
    rfq: Rfq,
    actor_id: uuid.UUID | None,
    **metadata: object,
) -> None:
    audit.record(
        db,
        action=action,
        target_type="rfq",
        target_id=rfq.id,
        actor_user_id=actor_id,
        organization_id=rfq.buyer_org_id,
        metadata=metadata,
    )


async def record_due_close(db: AsyncSession, rfq: Rfq, now: datetime) -> bool:
    """R7 under the RFQ's exclusive lock (PD5-44): if the RFQ is stored
    ``published`` and the clock has reached its deadline, record the close at
    the deadline (actor: system). Whoever runs it first writes the audit and
    the notifications; later callers find ``closed`` and do nothing."""
    if rfq.status != "published" or rfq.quote_deadline is None:
        return False
    if now < rfq.quote_deadline:
        return False
    rfq.status = "closed"
    rfq.closed_at = rfq.quote_deadline
    rfq.close_reason = "deadline"
    rfq.closed_by = None
    rfq.version += 1
    await db.flush()
    _audit(db, "rfq.closed", rfq, None, reason="deadline")
    for hook in CLOSE_HOOKS:
        await hook(db, rfq)
    return True


# ───────────────────────── draft contents ─────────────────────────


@dataclass(frozen=True)
class _Ref:
    value_id: uuid.UUID
    list_name: str


def _refs(data: RfqWrite) -> list[_Ref]:
    refs: list[_Ref] = []
    if data.packaging_type_id:
        refs.append(_Ref(data.packaging_type_id, "packaging_type"))
    if data.delivery_governorate_id:
        refs.append(_Ref(data.delivery_governorate_id, "governorate"))
    for item in data.items:
        refs.append(_Ref(item.packaging_type_id, "packaging_type"))
        refs.append(_Ref(item.material_id, "material"))
        if item.product_type_id:
            refs.append(_Ref(item.product_type_id, "product_type"))
        if item.printing_method_id:
            refs.append(_Ref(item.printing_method_id, "printing_method"))
        refs.extend(_Ref(f, "finish") for f in item.finish_ids)
    return refs


async def _values(
    db: AsyncSession, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, VocabularyValue]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = await db.scalars(
        select(VocabularyValue).where(VocabularyValue.id.in_(wanted))
    )
    return {v.id: v for v in rows}


async def label_of(db: AsyncSession, value_id: uuid.UUID | None) -> str:
    """Step 5.3 snapshot: a vocabulary value's Arabic label now."""
    if value_id is None:
        return ""
    value = await db.get(VocabularyValue, value_id)
    return value.label_ar if value is not None else ""


async def _current_value_ids(db: AsyncSession, rfq: Rfq) -> set[uuid.UUID]:
    ids = {rfq.packaging_type_id, rfq.delivery_governorate_id}
    for row in await db.execute(
        select(
            RfqItem.packaging_type_id,
            RfqItem.product_type_id,
            RfqItem.material_id,
            RfqItem.printing_method_id,
        ).where(RfqItem.rfq_id == rfq.id)
    ):
        ids.update(row)
    ids.update(
        await db.scalars(
            select(RfqItemFinish.finish_id)
            .join(RfqItem, RfqItem.id == RfqItemFinish.item_id)
            .where(RfqItem.rfq_id == rfq.id)
        )
    )
    return {i for i in ids if i is not None}


async def _validate_values(
    db: AsyncSession, data: RfqWrite, keep_inactive: set[uuid.UUID]
) -> None:
    """Each reference names a value of its list; inactive values are refused
    unless the draft already used them (deactivation hides a value from new
    selections only); a product type belongs to its item's packaging type."""
    refs = _refs(data)
    values = await _values(db, (r.value_id for r in refs))
    for ref in refs:
        value = values.get(ref.value_id)
        if value is None or value.list_name != ref.list_name:
            raise vocabulary.unknown(ref.list_name)
        if not value.active and ref.value_id not in keep_inactive:
            raise vocabulary.inactive(ref.list_name, value.code)
    for item in data.items:
        if item.product_type_id is not None:
            product = values[item.product_type_id]
            if product.parent_id != item.packaging_type_id:
                raise vocabulary.mismatch()


def _file_not_found() -> AppError:
    return AppError("file_not_found", "File not found.", status=404)


async def _validate_files(
    db: AsyncSession, org_id: uuid.UUID, data: RfqWrite, keep: set[uuid.UUID]
) -> None:
    """Attachments are active files of the buyer organization with purpose
    ``rfq`` (FR-RFQ-04). Files the draft already references stay valid."""
    ids = {a.file_id for a in data.attachments}
    if not ids:
        return
    rows = {
        f.id: f
        for f in await db.scalars(
            select(Files).where(
                Files.id.in_(ids),
                Files.organization_id == org_id,
                Files.status == "active",
            )
        )
    }
    for file_id in ids:
        record = rows.get(file_id)
        if record is None:
            raise _file_not_found()
        if record.purpose != "rfq" and file_id not in keep:
            raise AppError(
                "file_purpose",
                "Attach files uploaded for an RFQ (purpose rfq).",
                422,
                details={"file_id": str(file_id)},
            )


async def _validate_designs(
    db: AsyncSession, org_id: uuid.UUID, data: RfqWrite
) -> None:
    ids = {d.version_id for d in data.designs or []}
    if not ids:
        return
    found = await db.scalar(
        select(func.count())
        .select_from(DesignVersion)
        .where(DesignVersion.id.in_(ids), DesignVersion.organization_id == org_id)
    )
    if found != len(ids):
        raise AppError("design_version_not_found", "Design version not found.", 404)


async def _write_designs(db: AsyncSession, rfq: Rfq, data: RfqWrite) -> None:
    """The links to frozen design versions. A client that does not send them
    keeps those whose file is still attached."""
    if data.designs is None:
        kept = {a.file_id for a in data.attachments}
        await db.execute(
            delete(RfqDesign).where(
                RfqDesign.rfq_id == rfq.id, RfqDesign.file_id.not_in(kept)
            )
        )
        return
    await db.execute(delete(RfqDesign).where(RfqDesign.rfq_id == rfq.id))
    for position, ref in enumerate(data.designs, start=1):
        db.add(
            RfqDesign(
                rfq_id=rfq.id,
                version_id=ref.version_id,
                buyer_org_id=rfq.buyer_org_id,
                file_id=ref.file_id,
                position=position,
            )
        )
    await db.flush()


async def _write_children(db: AsyncSession, rfq: Rfq, data: RfqWrite) -> None:
    await db.execute(delete(RfqAttachment).where(RfqAttachment.rfq_id == rfq.id))
    await db.execute(delete(RfqItem).where(RfqItem.rfq_id == rfq.id))
    item_ids: list[uuid.UUID] = []
    for position, item in enumerate(data.items, start=1):
        row = RfqItem(
            rfq_id=rfq.id,
            buyer_org_id=rfq.buyer_org_id,
            position=position,
            name=item.name,
            packaging_type_id=item.packaging_type_id,
            product_type_id=item.product_type_id,
            quantity=item.quantity,
            unit=item.unit,
            length_mm=item.length_mm,
            width_mm=item.width_mm,
            height_mm=item.height_mm,
            material_id=item.material_id,
            printing_method_id=item.printing_method_id,
            colors_count=item.colors_count,
            quality_requirements=item.quality_requirements or None,
            notes=item.notes or None,
        )
        db.add(row)
        await db.flush()
        item_ids.append(row.id)
        for finish_id in item.finish_ids:
            db.add(RfqItemFinish(item_id=row.id, finish_id=finish_id))
        for apos, attr in enumerate(item.attributes, start=1):
            db.add(
                RfqItemAttribute(
                    item_id=row.id, position=apos, name=attr.name, value=attr.value
                )
            )
    for position, att in enumerate(data.attachments, start=1):
        db.add(
            RfqAttachment(
                rfq_id=rfq.id,
                file_id=att.file_id,
                buyer_org_id=rfq.buyer_org_id,
                item_id=(
                    item_ids[att.item_position - 1] if att.item_position else None
                ),
                position=position,
            )
        )
    await db.flush()
    await _write_designs(db, rfq, data)


def _apply_header(rfq: Rfq, data: RfqWrite) -> None:
    rfq.title = data.title
    rfq.description = data.description
    rfq.packaging_type_id = data.packaging_type_id
    rfq.delivery_governorate_id = data.delivery_governorate_id
    rfq.delivery_address = data.delivery_address
    rfq.contact_name = data.contact_name
    rfq.contact_phone = data.contact_phone
    rfq.target_delivery_date = data.target_delivery_date
    rfq.quote_deadline = data.quote_deadline


# ───────────────────────── R1–R3, R11 ─────────────────────────


async def create_draft(db: AsyncSession, ctx: SideContext, data: RfqWrite) -> Rfq:
    await _validate_values(db, data, set())
    await _validate_files(db, ctx.org_id, data, set())
    await _validate_designs(db, ctx.org_id, data)
    rfq = Rfq(buyer_org_id=ctx.org_id, created_by=ctx.user_id, status="draft")
    _apply_header(rfq, data)
    db.add(rfq)
    await db.flush()
    await _write_children(db, rfq, data)
    _audit(db, "rfq.created", rfq, ctx.user_id)
    return rfq


async def _locked(db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID) -> Rfq:
    rfq = await locks.lock_rfq(db, rfq_id, ctx.org_id)
    if rfq is None:
        raise rfq_not_found()
    return rfq


async def replace_draft(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, data: RfqWrite, version: int
) -> Rfq:
    rfq = await _locked(db, ctx, rfq_id)
    if rfq.status != "draft":
        raise not_editable()
    check_version(version, rfq.version)
    await _validate_values(db, data, await _current_value_ids(db, rfq))
    current_files = set(
        await db.scalars(
            select(RfqAttachment.file_id).where(RfqAttachment.rfq_id == rfq.id)
        )
    )
    await _validate_files(db, ctx.org_id, data, current_files)
    await _validate_designs(db, ctx.org_id, data)
    _apply_header(rfq, data)
    rfq.version += 1
    await _write_children(db, rfq, data)
    return rfq


async def delete_draft(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, version: int
) -> None:
    rfq = await _locked(db, ctx, rfq_id)
    if rfq.status != "draft":
        raise not_editable()
    check_version(version, rfq.version)
    await db.delete(rfq)
    await db.flush()


async def duplicate(db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID) -> Rfq:
    """R11: a new draft with the source's header, items, finishes,
    attributes and attachment references (FR-RFQ-12)."""
    source = await db.scalar(
        select(Rfq).where(Rfq.id == rfq_id, Rfq.buyer_org_id == ctx.org_id)
    )
    if source is None:
        raise rfq_not_found()
    copy = Rfq(
        buyer_org_id=ctx.org_id,
        created_by=ctx.user_id,
        status="draft",
        title=source.title,
        description=source.description,
        packaging_type_id=source.packaging_type_id,
        delivery_governorate_id=source.delivery_governorate_id,
        delivery_address=source.delivery_address,
        contact_name=source.contact_name,
        contact_phone=source.contact_phone,
        target_delivery_date=source.target_delivery_date,
        quote_deadline=source.quote_deadline,
    )
    db.add(copy)
    await db.flush()
    items = (
        await db.scalars(
            select(RfqItem)
            .where(RfqItem.rfq_id == source.id)
            .order_by(RfqItem.position)
        )
    ).all()
    mapping: dict[uuid.UUID, uuid.UUID] = {}
    for item in items:
        new = RfqItem(
            rfq_id=copy.id,
            buyer_org_id=ctx.org_id,
            position=item.position,
            name=item.name,
            packaging_type_id=item.packaging_type_id,
            product_type_id=item.product_type_id,
            quantity=item.quantity,
            unit=item.unit,
            length_mm=item.length_mm,
            width_mm=item.width_mm,
            height_mm=item.height_mm,
            material_id=item.material_id,
            printing_method_id=item.printing_method_id,
            colors_count=item.colors_count,
            quality_requirements=item.quality_requirements,
            notes=item.notes,
        )
        db.add(new)
        await db.flush()
        mapping[item.id] = new.id
    if mapping:
        for finish in await db.scalars(
            select(RfqItemFinish).where(RfqItemFinish.item_id.in_(mapping))
        ):
            db.add(
                RfqItemFinish(
                    item_id=mapping[finish.item_id], finish_id=finish.finish_id
                )
            )
        for attr in await db.scalars(
            select(RfqItemAttribute).where(RfqItemAttribute.item_id.in_(mapping))
        ):
            db.add(
                RfqItemAttribute(
                    item_id=mapping[attr.item_id],
                    position=attr.position,
                    name=attr.name,
                    value=attr.value,
                )
            )
    for att in await db.scalars(
        select(RfqAttachment)
        .join(Files, Files.id == RfqAttachment.file_id)
        .where(RfqAttachment.rfq_id == source.id, Files.status == "active")
    ):
        db.add(
            RfqAttachment(
                rfq_id=copy.id,
                file_id=att.file_id,
                buyer_org_id=ctx.org_id,
                item_id=mapping.get(att.item_id) if att.item_id else None,
                position=att.position,
            )
        )
    for ref in await db.scalars(
        select(RfqDesign)
        .join(Files, Files.id == RfqDesign.file_id)
        .where(RfqDesign.rfq_id == source.id, Files.status == "active")
    ):
        db.add(
            RfqDesign(
                rfq_id=copy.id,
                version_id=ref.version_id,
                buyer_org_id=ctx.org_id,
                file_id=ref.file_id,
                position=ref.position,
            )
        )
    await db.flush()
    _audit(db, "rfq.created", copy, ctx.user_id)
    return copy


# ───────────────────────── R4–R6, R9 ─────────────────────────


PUBLISH_FIELDS = (
    "packaging_type_id",
    "delivery_governorate_id",
    "target_delivery_date",
    "quote_deadline",
)


async def publish(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, version: int
) -> Rfq:
    rfq = await _locked(db, ctx, rfq_id)
    if rfq.status != "draft":
        raise not_editable()
    check_version(version, rfq.version)
    now = await clock.db_clock(db)
    missing = [f for f in PUBLISH_FIELDS if getattr(rfq, f) is None]
    item_count = await db.scalar(
        select(func.count()).select_from(RfqItem).where(RfqItem.rfq_id == rfq.id)
    )
    if not item_count:
        missing.append("items")
    if missing:
        raise AppError(
            "rfq_incomplete",
            "Complete the RFQ before publishing.",
            409,
            details={"fields": missing},
        )
    assert rfq.quote_deadline is not None and rfq.target_delivery_date is not None
    if rfq.quote_deadline < now + min_deadline():
        raise deadline_invalid("too_soon")
    if rfq.quote_deadline > now + MAX_DEADLINE:
        raise deadline_invalid("too_late")
    if rfq.target_delivery_date < await clock.cairo_date(db, rfq.quote_deadline):
        raise deadline_invalid("delivery_before_deadline")
    if scanning.scanner_required():
        unscanned = await db.scalar(
            select(func.count())
            .select_from(RfqAttachment)
            .join(Files, Files.id == RfqAttachment.file_id)
            .where(RfqAttachment.rfq_id == rfq.id, Files.scanned_at.is_(None))
        )
        if unscanned:
            raise file_not_scanned()
    rfq.status = "published"
    rfq.published_at = now
    rfq.published_by = ctx.user_id
    rfq.version += 1
    await db.flush()
    _audit(db, "rfq.published", rfq, ctx.user_id)
    return rfq


async def extend_deadline(
    db: AsyncSession,
    ctx: SideContext,
    rfq_id: uuid.UUID,
    version: int,
    deadline: datetime,
) -> Rfq:
    """R5: later only, while effectively published, ≤ 60 days ahead."""
    rfq = await _locked(db, ctx, rfq_id)
    now = await clock.db_clock(db)
    if not is_open(rfq, now):
        raise not_published()
    check_version(version, rfq.version)
    assert rfq.quote_deadline is not None
    if deadline <= rfq.quote_deadline:
        raise deadline_invalid("not_later")
    if deadline > now + MAX_DEADLINE:
        raise deadline_invalid("too_late")
    if rfq.target_delivery_date is not None and rfq.target_delivery_date < (
        await clock.cairo_date(db, deadline)
    ):
        raise deadline_invalid("delivery_before_deadline")
    rfq.quote_deadline = deadline
    rfq.version += 1
    await db.flush()
    _audit(db, "rfq.deadline_extended", rfq, ctx.user_id)
    for hook in EXTEND_HOOKS:
        await hook(db, rfq)
    return rfq


async def close_early(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, version: int
) -> Rfq:
    """R6: the owner closes an effectively published RFQ (reason manual).
    After the deadline that close is R7, so this refuses."""
    rfq = await _locked(db, ctx, rfq_id)
    now = await clock.db_clock(db)
    if not is_open(rfq, now):
        raise not_published()
    check_version(version, rfq.version)
    rfq.status = "closed"
    rfq.closed_at = now
    rfq.closed_by = ctx.user_id
    rfq.close_reason = "manual"
    rfq.version += 1
    await db.flush()
    _audit(db, "rfq.closed", rfq, ctx.user_id, reason="manual")
    for hook in CLOSE_HOOKS:
        await hook(db, rfq)
    return rfq


async def cancel(
    db: AsyncSession,
    ctx: SideContext,
    rfq_id: uuid.UUID,
    version: int,
    reason: str,
    note: str | None,
) -> Rfq:
    """R9 from published or closed without an active award; a due close is
    recorded first (one ``rfq.closed`` audit), and does not count as a
    version mismatch (PD5-44)."""
    if reason == "other" and not note:
        raise reason_required()
    rfq = await _locked(db, ctx, rfq_id)
    seen_version = rfq.version
    now = await clock.db_clock(db)
    if rfq.status not in ("published", "closed"):
        raise AppError(
            "rfq_not_cancellable",
            "Only a published or closed RFQ without an award can be cancelled.",
            409,
        )
    check_version(version, seen_version)
    await record_due_close(db, rfq, now)
    rfq.status = "cancelled"
    rfq.cancelled_at = now
    rfq.cancelled_by = ctx.user_id
    rfq.cancel_reason = reason
    rfq.cancel_note = note or None
    rfq.version += 1
    await db.flush()
    _audit(db, "rfq.cancelled", rfq, ctx.user_id, reason=reason)
    for hook in CANCEL_HOOKS:
        await hook(db, rfq)
    return rfq


# ───────────────────────── reads ─────────────────────────


def _value(v: VocabularyValue | None) -> ValueRead | None:
    if v is None:
        return None
    return ValueRead(id=v.id, code=v.code, label_ar=v.label_ar, active=v.active)


async def items_of(db: AsyncSession, rfq_id: uuid.UUID) -> list[RfqItemRead]:
    items = (
        await db.scalars(
            select(RfqItem).where(RfqItem.rfq_id == rfq_id).order_by(RfqItem.position)
        )
    ).all()
    ids = [i.id for i in items]
    finishes: dict[uuid.UUID, list[uuid.UUID]] = {i: [] for i in ids}
    attrs: dict[uuid.UUID, list[AttributeRead]] = {i: [] for i in ids}
    if ids:
        for f in await db.scalars(
            select(RfqItemFinish).where(RfqItemFinish.item_id.in_(ids))
        ):
            finishes[f.item_id].append(f.finish_id)
        for a in await db.scalars(
            select(RfqItemAttribute)
            .where(RfqItemAttribute.item_id.in_(ids))
            .order_by(RfqItemAttribute.item_id, RfqItemAttribute.position)
        ):
            attrs[a.item_id].append(AttributeRead(name=a.name, value=a.value))
    value_ids: set[uuid.UUID] = set()
    for i in items:
        value_ids.update(
            v
            for v in (
                i.packaging_type_id,
                i.product_type_id,
                i.material_id,
                i.printing_method_id,
            )
            if v
        )
        value_ids.update(finishes[i.id])
    values = await _values(db, value_ids)
    out = []
    for i in items:
        packaging = _value(values[i.packaging_type_id])
        material = _value(values[i.material_id])
        assert packaging is not None and material is not None
        finish_values = sorted(
            (values[f] for f in finishes[i.id]), key=lambda v: (v.sort_order, v.code)
        )
        out.append(
            RfqItemRead(
                id=i.id,
                position=i.position,
                name=i.name,
                packaging_type=packaging,
                product_type=_value(values.get(i.product_type_id))
                if i.product_type_id
                else None,
                quantity=i.quantity,
                unit=i.unit,
                length_mm=i.length_mm,
                width_mm=i.width_mm,
                height_mm=i.height_mm,
                material=material,
                printing_method=_value(values.get(i.printing_method_id))
                if i.printing_method_id
                else None,
                colors_count=i.colors_count,
                finishes=[r for v in finish_values if (r := _value(v))],
                quality_requirements=i.quality_requirements,
                notes=i.notes,
                attributes=attrs[i.id],
            )
        )
    return out


async def attachments_of(db: AsyncSession, rfq_id: uuid.UUID) -> list[AttachmentRead]:
    rows = (
        await db.execute(
            select(RfqAttachment, Files, RfqItem.position)
            .join(Files, Files.id == RfqAttachment.file_id)
            .outerjoin(RfqItem, RfqItem.id == RfqAttachment.item_id)
            .where(RfqAttachment.rfq_id == rfq_id)
            .order_by(RfqAttachment.position)
        )
    ).all()
    return [
        AttachmentRead(
            file_id=f.id,
            filename=f.filename,
            content_type=f.content_type,
            size_bytes=f.size_bytes,
            scanned=f.scanned_at is not None,
            item_position=item_position,
            position=a.position,
        )
        for a, f, item_position in rows
    ]


async def designs_of(db: AsyncSession, rfq_id: uuid.UUID) -> list[DesignRefRead]:
    rows = await db.execute(
        select(
            DesignVersion.id.label("version_id"),
            RfqDesign.file_id,
            DesignVersion.name,
            DesignVersion.number,
            DesignVersion.sha256,
            DesignVersion.created_at,
        )
        .join(RfqDesign, RfqDesign.version_id == DesignVersion.id)
        .where(RfqDesign.rfq_id == rfq_id)
        .order_by(RfqDesign.position)
    )
    return [DesignRefRead.model_validate(r, from_attributes=True) for r in rows]


async def read(db: AsyncSession, rfq: Rfq, now: datetime | None = None) -> RfqRead:
    # Server-set columns (updated_at, number) are expired after a write.
    await db.refresh(rfq)
    if now is None:
        now = await clock.db_clock(db)
    header = await _values(
        db, (v for v in (rfq.packaging_type_id, rfq.delivery_governorate_id) if v)
    )
    (deadline_cairo,) = await clock.cairo_wall_times(db, [rfq.quote_deadline])
    return RfqRead(
        id=rfq.id,
        number=rfq.number,
        status=rfq.status,  # type: ignore[arg-type]
        effective_status=effective_status(rfq, now),  # type: ignore[arg-type]
        version=rfq.version,
        title=rfq.title,
        description=rfq.description,
        packaging_type=_value(header.get(rfq.packaging_type_id))
        if rfq.packaging_type_id
        else None,
        delivery_governorate=_value(header.get(rfq.delivery_governorate_id))
        if rfq.delivery_governorate_id
        else None,
        delivery_address=rfq.delivery_address,
        target_delivery_date=rfq.target_delivery_date,
        quote_deadline=rfq.quote_deadline,
        quote_deadline_cairo=deadline_cairo,
        server_time=now,
        currency=rfq.currency,
        items=await items_of(db, rfq.id),
        attachments=await attachments_of(db, rfq.id),
        designs=await designs_of(db, rfq.id),
        published_at=rfq.published_at,
        closed_at=rfq.closed_at,
        close_reason=rfq.close_reason,
        cancelled_at=rfq.cancelled_at,
        cancel_reason=rfq.cancel_reason,
        cancel_note=rfq.cancel_note,
        created_at=rfq.created_at,
        updated_at=rfq.updated_at,
    )


async def get_for_buyer(db: AsyncSession, org_id: uuid.UUID, rfq_id: uuid.UUID) -> Rfq:
    rfq = await db.scalar(
        select(Rfq).where(Rfq.id == rfq_id, Rfq.buyer_org_id == org_id)
    )
    if rfq is None:
        raise rfq_not_found()
    return rfq


def _status_filter(status: str, now: datetime):
    """Filter by EFFECTIVE status: a published RFQ past its deadline is
    listed as closed."""
    past = and_(Rfq.status == "published", Rfq.quote_deadline <= now)
    if status == "published":
        return and_(Rfq.status == "published", Rfq.quote_deadline > now)
    if status == "closed":
        return or_(Rfq.status == "closed", past)
    return Rfq.status == status


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_page(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    status: str | None,
    q: str | None,
    with_quotations: bool = False,
    after: str | None,
    limit: int,
) -> tuple[list[RfqSummary], str | None, datetime]:
    now = await clock.db_clock(db)
    count = (
        select(func.count())
        .select_from(RfqItem)
        .where(RfqItem.rfq_id == Rfq.id)
        .correlate(Rfq)
        .scalar_subquery()
    )
    current = and_(
        Quotation.rfq_id == Rfq.id,
        Quotation.buyer_org_id == org_id,
        Quotation.status == "submitted",
    )
    offers = (
        select(func.count()).select_from(Quotation).where(current).scalar_subquery()
    )
    offered = (
        select(func.count())
        .select_from(QuotationItem)
        .where(QuotationItem.revision_id == QuotationRevision.id)
        .correlate(QuotationRevision)
        .scalar_subquery()
    )
    lowest = (
        select(func.min(QuotationRevision.total))
        .select_from(Quotation)
        .join(QuotationRevision, QuotationRevision.id == Quotation.current_revision_id)
        .where(current, QuotationRevision.status == "submitted", offered == count)
        .correlate(Rfq)
        .scalar_subquery()
    )
    query = select(Rfq, count, offers, lowest).where(Rfq.buyer_org_id == org_id)
    if status:
        query = query.where(_status_filter(status, now))
    if with_quotations:
        query = query.where(exists().where(current).correlate(Rfq))
    if q:
        query = query.where(Rfq.title.ilike(_like(q), escape="\\"))
    if after:
        created_at, last_id = decode_cursor(after)
        query = query.where(
            or_(
                Rfq.created_at < created_at,
                and_(Rfq.created_at == created_at, Rfq.id < last_id),
            )
        )
    rows = (
        await db.execute(
            query.order_by(Rfq.created_at.desc(), Rfq.id.desc()).limit(limit + 1)
        )
    ).all()
    page = rows[:limit]
    walls = await clock.cairo_wall_times(db, [r.quote_deadline for r, *_ in page])
    items = [
        RfqSummary(
            id=r.id,
            number=r.number,
            title=r.title,
            status=r.status,  # type: ignore[arg-type]
            effective_status=effective_status(r, now),  # type: ignore[arg-type]
            item_count=int(n or 0),
            quotation_count=int(offers_n or 0),
            lowest_total=low,
            quote_deadline=r.quote_deadline,
            quote_deadline_cairo=wall,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for (r, n, offers_n, low), wall in zip(page, walls, strict=True)
    ]
    cursor = encode_cursor(page[-1][0]) if len(rows) > limit else None
    return items, cursor, now


async def attachment_file(
    db: AsyncSession, org_id: uuid.UUID, rfq_id: uuid.UUID, file_id: uuid.UUID
) -> Files:
    """E10: a file attached to an RFQ of the path organization (one query)."""
    record = await db.scalar(
        select(Files)
        .join(RfqAttachment, RfqAttachment.file_id == Files.id)
        .join(Rfq, Rfq.id == RfqAttachment.rfq_id)
        .where(
            RfqAttachment.rfq_id == rfq_id,
            RfqAttachment.file_id == file_id,
            Rfq.buyer_org_id == org_id,
            Files.organization_id == org_id,
            Files.status == "active",
        )
    )
    if record is None:
        raise _file_not_found()
    return record


async def refuse_attached_file_delete(db: AsyncSession, file_id: uuid.UUID) -> None:
    """INV-18: a file attached to an RFQ cannot be deleted."""
    attached = await db.scalar(
        select(RfqAttachment.file_id).where(RfqAttachment.file_id == file_id).limit(1)
    )
    if attached is not None:
        raise AppError("file_in_use", "This file is attached to an RFQ.", 409)
