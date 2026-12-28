"""Orders (Phase 5; workflows section 6).

Step 5.3: ``create_from_award`` writes the order, its snapshot (typed
agreed values and ``snapshot_sha256``), items, charges, documents and event 1
(``null → pending_confirmation``) inside the award transaction (PD5-08,
O1). Reads (E34, E35, E41) serve the order's buyer and factory only: the
path organization must be one of the two parties, otherwise 404. The order
view reads the order rows only, never the RFQ or the quotation
(architecture 5.4). This module never imports ``sourcing`` (3.1).
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.core.pagination import decode_cursor, encode_cursor
from packly.modules.files.models import Files
from packly.modules.identity.models import MembershipType, Organizations, Users
from packly.modules.orders.models import (
    Order,
    OrderCharge,
    OrderDocument,
    OrderEvent,
    OrderItem,
)
from packly.modules.orders.schemas import (
    BuyerContact,
    OrderAction,
    OrderChargeRead,
    OrderDocumentRead,
    OrderEventRead,
    OrderExcludedItemRead,
    OrderItemRead,
    OrderRead,
    OrderSummary,
)
from packly.modules.orders.snapshot import (
    SNAPSHOT_VERSION,
    AgreedCharge,
    AgreedDocument,
    AgreedItem,
    AgreedTerms,
    ExcludedItem,
    snapshot_sha256,
)


def order_not_found() -> NotFound:
    return NotFound("order")


# ───────────────────────── O1: creation ─────────────────────────


async def create_from_award(
    db: AsyncSession,
    *,
    award_id: uuid.UUID,
    rfq_id: uuid.UUID,
    buyer_org_id: uuid.UUID,
    factory_org_id: uuid.UUID,
    revision_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    terms: AgreedTerms,
) -> Order:
    """O1, in the caller's award transaction (the caller holds the locks)."""
    order = Order(
        award_id=award_id,
        rfq_id=rfq_id,
        buyer_org_id=buyer_org_id,
        factory_org_id=factory_org_id,
        revision_id=revision_id,
        awarded_by=actor_user_id,
        rfq_number=terms.rfq_number,
        rfq_title=terms.rfq_title,
        buyer_name=terms.buyer_name,
        factory_name=terms.factory_name,
        currency=terms.currency,
        items_subtotal=terms.items_subtotal,
        charges_total=terms.charges_total,
        vat_treatment=terms.vat_treatment,
        tax_rate_percent=terms.tax_rate_percent,
        tax_amount=terms.tax_amount,
        total=terms.total,
        payment_terms=terms.payment_terms,
        deposit_percent=terms.deposit_percent,
        net_days=terms.net_days,
        payment_note=terms.payment_note,
        delivery_method=terms.delivery_method,
        delivery_days=terms.delivery_days,
        delivery_governorate_label=terms.delivery_governorate_label,
        delivery_address=terms.delivery_address,
        target_delivery_date=terms.target_delivery_date,
        valid_until=terms.valid_until,
        commercial_notes=terms.commercial_notes,
        rfq_item_count=terms.rfq_item_count,
        excluded_items=terms.excluded_json(),
        snapshot_version=SNAPSHOT_VERSION,
        snapshot_sha256=snapshot_sha256(terms),
    )
    db.add(order)
    await db.flush()
    for item in terms.items:
        db.add(
            OrderItem(
                order_id=order.id,
                position=item.position,
                rfq_item_id=item.rfq_item_id,
                name=item.name,
                packaging_type_label=item.packaging_type_label,
                product_type_label=item.product_type_label,
                material_label=item.material_label,
                printing_method_label=item.printing_method_label,
                finish_labels=list(item.finish_labels),
                length_mm=item.length_mm,
                width_mm=item.width_mm,
                height_mm=item.height_mm,
                colors_count=item.colors_count,
                quality_requirements=item.quality_requirements,
                item_notes=item.item_notes,
                attributes=item.attributes_json(),
                requested_quantity=item.requested_quantity,
                requested_unit=item.requested_unit,
                offered_quantity=item.offered_quantity,
                offered_unit=item.offered_unit,
                unit_price=item.unit_price,
                line_total=item.line_total,
                moq=item.moq,
                lead_days=item.lead_days,
                deviates=item.deviates,
                deviation_note=item.deviation_note,
                line_notes=item.line_notes,
            )
        )
    for charge in terms.charges:
        db.add(
            OrderCharge(
                order_id=order.id,
                position=charge.position,
                kind=charge.kind,
                description=charge.description,
                amount=charge.amount,
            )
        )
    for document in terms.documents:
        db.add(
            OrderDocument(
                order_id=order.id,
                file_id=document.file_id,
                owner_org_id=document.owner_org_id,
                source=document.source,
                position=document.position,
            )
        )
    db.add(
        OrderEvent(
            order_id=order.id,
            seq=1,
            kind="transition",
            from_status=None,
            to_status="pending_confirmation",
            actor_user_id=actor_user_id,
            actor_org_id=buyer_org_id,
        )
    )
    await db.flush()
    return order


# ───────────────────────── snapshot from the stored rows ─────────────────────────


async def stored_terms(db: AsyncSession, order: Order) -> AgreedTerms:
    """The agreed terms rebuilt from the stored rows (U-07: the hash of this
    equals ``order.snapshot_sha256`` for as long as the rows are intact)."""
    items = list(
        await db.scalars(
            select(OrderItem)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.position)
        )
    )
    charges = list(
        await db.scalars(
            select(OrderCharge)
            .where(OrderCharge.order_id == order.id)
            .order_by(OrderCharge.position)
        )
    )
    documents = list(
        await db.scalars(
            select(OrderDocument)
            .where(OrderDocument.order_id == order.id)
            .order_by(OrderDocument.position)
        )
    )
    return AgreedTerms(
        rfq_number=order.rfq_number,
        rfq_title=order.rfq_title,
        buyer_name=order.buyer_name,
        factory_name=order.factory_name,
        currency=order.currency,
        items_subtotal=order.items_subtotal,
        charges_total=order.charges_total,
        vat_treatment=order.vat_treatment,
        tax_rate_percent=order.tax_rate_percent,
        tax_amount=order.tax_amount,
        total=order.total,
        payment_terms=order.payment_terms,
        deposit_percent=order.deposit_percent,
        net_days=order.net_days,
        payment_note=order.payment_note,
        delivery_method=order.delivery_method,
        delivery_days=order.delivery_days,
        delivery_governorate_label=order.delivery_governorate_label,
        delivery_address=order.delivery_address,
        target_delivery_date=order.target_delivery_date,
        valid_until=order.valid_until,
        commercial_notes=order.commercial_notes,
        rfq_item_count=order.rfq_item_count,
        items=tuple(
            AgreedItem(
                position=i.position,
                rfq_item_id=i.rfq_item_id,
                name=i.name,
                packaging_type_label=i.packaging_type_label,
                product_type_label=i.product_type_label,
                material_label=i.material_label,
                printing_method_label=i.printing_method_label,
                finish_labels=tuple(i.finish_labels),
                length_mm=i.length_mm,
                width_mm=i.width_mm,
                height_mm=i.height_mm,
                colors_count=i.colors_count,
                quality_requirements=i.quality_requirements,
                item_notes=i.item_notes,
                attributes=tuple((a["name"], a["value"]) for a in i.attributes),
                requested_quantity=i.requested_quantity,
                requested_unit=i.requested_unit,
                offered_quantity=i.offered_quantity,
                offered_unit=i.offered_unit,
                unit_price=i.unit_price,
                line_total=i.line_total,
                moq=i.moq,
                lead_days=i.lead_days,
                deviates=i.deviates,
                deviation_note=i.deviation_note,
                line_notes=i.line_notes,
            )
            for i in items
        ),
        charges=tuple(
            AgreedCharge(
                position=c.position,
                kind=c.kind,
                description=c.description,
                amount=c.amount,
            )
            for c in charges
        ),
        documents=tuple(
            AgreedDocument(
                position=d.position,
                file_id=d.file_id,
                owner_org_id=d.owner_org_id,
                source=d.source,
            )
            for d in documents
        ),
        excluded_items=tuple(
            ExcludedItem(
                rfq_item_id=uuid.UUID(e["rfq_item_id"]),
                position=int(e["position"]),
                name=e["name"],
                quantity=_decimal(e["quantity"]),
                unit=e["unit"],
            )
            for e in order.excluded_items
        ),
    )


def _decimal(value: str) -> Decimal:
    return Decimal(value)


async def db_clock(db: AsyncSession) -> datetime:
    """The database clock (the order view's ``server_time``)."""
    value = await db.scalar(text("SELECT clock_timestamp()"))
    assert value is not None
    return value


# ───────────────────────── reads (E34, E35, E41) ─────────────────────────


def _party(org_id: uuid.UUID):
    return or_(Order.buyer_org_id == org_id, Order.factory_org_id == org_id)


def _role(order: Order, org_id: uuid.UUID) -> str:
    return "buyer" if order.buyer_org_id == org_id else "factory"


async def get_for_party(
    db: AsyncSession, org_id: uuid.UUID, order_id: uuid.UUID
) -> Order:
    order = await db.scalar(select(Order).where(Order.id == order_id, _party(org_id)))
    if order is None:
        raise order_not_found()
    return order


def actions_for(
    order: Order, role: str, member_role: MembershipType
) -> list[OrderAction]:
    """The transitions this caller may perform now (Step 5.4)."""
    from packly.modules.orders import transitions

    return transitions.allowed(order, role, member_role)


async def read(
    db: AsyncSession,
    order: Order,
    org_id: uuid.UUID,
    member_role: MembershipType,
) -> OrderRead:
    await db.refresh(order)
    now = await db_clock(db)
    role = _role(order, org_id)
    items = list(
        await db.scalars(
            select(OrderItem)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.position)
        )
    )
    charges = list(
        await db.scalars(
            select(OrderCharge)
            .where(OrderCharge.order_id == order.id)
            .order_by(OrderCharge.position)
        )
    )
    documents = (
        await db.execute(
            select(OrderDocument, Files)
            .join(Files, Files.id == OrderDocument.file_id)
            .where(OrderDocument.order_id == order.id)
            .order_by(OrderDocument.position)
        )
    ).all()
    events = (
        await db.execute(
            select(OrderEvent, Users.name)
            .outerjoin(Users, Users.id == OrderEvent.actor_user_id)
            .where(OrderEvent.order_id == order.id)
            .order_by(OrderEvent.seq)
        )
    ).all()
    return OrderRead(
        id=order.id,
        number=order.number,
        status=order.status,  # type: ignore[arg-type]
        version=order.version,
        role=role,  # type: ignore[arg-type]
        rfq_id=order.rfq_id if role == "buyer" else None,
        rfq_number=order.rfq_number,
        rfq_title=order.rfq_title,
        buyer_name=order.buyer_name,
        factory_name=order.factory_name,
        currency=order.currency,
        items=[
            OrderItemRead(
                position=i.position,
                rfq_item_id=i.rfq_item_id,
                name=i.name,
                packaging_type_label=i.packaging_type_label,
                product_type_label=i.product_type_label,
                material_label=i.material_label,
                printing_method_label=i.printing_method_label,
                finish_labels=list(i.finish_labels),
                length_mm=i.length_mm,
                width_mm=i.width_mm,
                height_mm=i.height_mm,
                colors_count=i.colors_count,
                quality_requirements=i.quality_requirements,
                item_notes=i.item_notes,
                attributes=list(i.attributes),
                requested_quantity=i.requested_quantity,
                requested_unit=i.requested_unit,
                offered_quantity=i.offered_quantity,
                offered_unit=i.offered_unit,
                unit_price=i.unit_price,
                line_total=i.line_total,
                moq=i.moq,
                lead_days=i.lead_days,
                deviates=i.deviates,
                deviation_note=i.deviation_note,
                line_notes=i.line_notes,
            )
            for i in items
        ],
        excluded_items=[
            OrderExcludedItemRead(
                rfq_item_id=uuid.UUID(e["rfq_item_id"]),
                position=int(e["position"]),
                name=e["name"],
                quantity=_decimal(e["quantity"]),
                unit=e["unit"],
            )
            for e in order.excluded_items
        ],
        charges=[
            OrderChargeRead(
                position=c.position,
                kind=c.kind,
                description=c.description,
                amount=c.amount,
            )
            for c in charges
        ],
        items_subtotal=order.items_subtotal,
        charges_total=order.charges_total,
        total_excluding_vat=order.items_subtotal + order.charges_total,
        vat_treatment=order.vat_treatment,  # type: ignore[arg-type]
        tax_rate_percent=order.tax_rate_percent,
        tax_amount=order.tax_amount,
        total=order.total,
        payment_terms=order.payment_terms,  # type: ignore[arg-type]
        deposit_percent=order.deposit_percent,
        net_days=order.net_days,
        payment_note=order.payment_note,
        delivery_method=order.delivery_method,  # type: ignore[arg-type]
        delivery_days=order.delivery_days,
        delivery_governorate_label=order.delivery_governorate_label,
        delivery_address=order.delivery_address,
        target_delivery_date=order.target_delivery_date,
        valid_until=order.valid_until,
        commercial_notes=order.commercial_notes,
        rfq_item_count=order.rfq_item_count,
        documents=[
            OrderDocumentRead(
                file_id=f.id,
                source=d.source,  # type: ignore[arg-type]
                filename=f.filename,
                content_type=f.content_type,
                size_bytes=f.size_bytes,
                position=d.position,
            )
            for d, f in documents
        ],
        events=[
            OrderEventRead(
                seq=e.seq,
                kind=e.kind,  # type: ignore[arg-type]
                from_status=e.from_status,  # type: ignore[arg-type]
                to_status=e.to_status,  # type: ignore[arg-type]
                at=e.occurred_at,
                actor_name=name,
                actor_side=None
                if e.actor_org_id is None
                else ("buyer" if e.actor_org_id == order.buyer_org_id else "factory"),
                reason=e.reason,
                note=e.note,
            )
            for e, name in events
        ],
        created_at=order.created_at,
        confirmed_at=order.confirmed_at,
        started_at=order.started_at,
        completed_at=order.completed_at,
        completion_requested_at=order.completion_requested_at,
        ended_at=order.ended_at,
        ended_from=order.ended_from,
        end_reason=order.end_reason,
        end_note=order.end_note,
        snapshot_sha256=order.snapshot_sha256,
        server_time=now,
        actions=actions_for(order, role, member_role),
        factory_org_id=order.factory_org_id if role == "buyer" else None,
        factory_logo_file_id=await db.scalar(
            select(Organizations.logo_file_id).where(
                Organizations.id == order.factory_org_id
            )
        )
        if role == "buyer"
        else None,
        buyer_contact=await _contact(db, order, role),
    )


async def _contact(db: AsyncSession, order: Order, role: str) -> BuyerContact | None:
    """The contact on the RFQ. The factory gets it while it works on an order
    it confirmed: not before, and not after the order ended without it."""
    from packly.modules.sourcing.models import Rfq

    if role != "buyer" and order.status not in {
        "confirmed",
        "in_progress",
        "completed",
    }:
        return None
    row = (
        await db.execute(
            select(Rfq.contact_name, Rfq.contact_phone).where(Rfq.id == order.rfq_id)
        )
    ).one_or_none()
    if row is None or not any(row):
        return None
    return BuyerContact(name=row.contact_name, phone=row.contact_phone)


async def list_page(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    status: str | None,
    after: str | None,
    limit: int,
    member_role: MembershipType,
) -> tuple[list[OrderSummary], str | None]:
    count = (
        select(func.count())
        .select_from(OrderItem)
        .where(OrderItem.order_id == Order.id)
        .scalar_subquery()
    )
    query = (
        select(Order, count, Organizations.logo_file_id)
        .join(Organizations, Organizations.id == Order.factory_org_id)
        .where(_party(org_id))
    )
    if status:
        query = query.where(Order.status == status)
    if after:
        created_at, last_id = decode_cursor(after)
        query = query.where(
            or_(
                Order.created_at < created_at,
                and_(Order.created_at == created_at, Order.id < last_id),
            )
        )
    rows = (
        await db.execute(
            query.order_by(Order.created_at.desc(), Order.id.desc()).limit(limit + 1)
        )
    ).all()
    page = rows[:limit]
    items = []
    for order, n, logo in page:
        role = _role(order, org_id)
        items.append(
            OrderSummary(
                id=order.id,
                number=order.number,
                status=order.status,  # type: ignore[arg-type]
                role=role,  # type: ignore[arg-type]
                rfq_number=order.rfq_number,
                rfq_title=order.rfq_title,
                counterparty_name=order.factory_name
                if role == "buyer"
                else order.buyer_name,
                currency=order.currency,
                total=order.total,
                item_count=int(n or 0),
                excluded_count=len(order.excluded_items),
                created_at=order.created_at,
                actions=actions_for(order, role, member_role),
                factory_org_id=order.factory_org_id if role == "buyer" else None,
                factory_logo_file_id=logo if role == "buyer" else None,
            )
        )
    cursor = encode_cursor(page[-1][0]) if len(rows) > limit else None
    return items, cursor


async def document_file(
    db: AsyncSession, org_id: uuid.UUID, order_id: uuid.UUID, file_id: uuid.UUID
) -> tuple[Order, Files]:
    """E41: a document of an order naming the path organization (one query);
    the file must still be active."""
    row = (
        await db.execute(
            select(Order, Files)
            .join(OrderDocument, OrderDocument.order_id == Order.id)
            .join(
                Files,
                and_(
                    Files.id == OrderDocument.file_id,
                    Files.organization_id == OrderDocument.owner_org_id,
                ),
            )
            .where(
                Order.id == order_id,
                _party(org_id),
                OrderDocument.file_id == file_id,
                Files.status == "active",
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound("file")
    return row[0], row[1]


def record_document_view(
    db: AsyncSession, order: Order, user_id: uuid.UUID, org_id: uuid.UUID
) -> None:
    audit.record(
        db,
        action="order.document_viewed",
        target_type="order",
        target_id=order.id,
        actor_user_id=user_id,
        organization_id=org_id,
    )


async def refuse_attached_file_delete(db: AsyncSession, file_id: uuid.UUID) -> None:
    """INV-18: a file that is an order document cannot be deleted."""
    attached = await db.scalar(
        select(OrderDocument.file_id).where(OrderDocument.file_id == file_id).limit(1)
    )
    if attached is not None:
        raise AppError("file_in_use", "This file is an order document.", 409)
