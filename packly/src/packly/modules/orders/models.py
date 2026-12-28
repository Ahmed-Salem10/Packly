"""Order tables (Phase 5, Step 5.3, migration M5.3; data model section 2.3).

An order is created once, in the award transaction, with typed copies of
every agreed value (INV-15) and the RFQ items the awarded revision does not
cover (``excluded_items``, PD5-54). Its items, charges and documents are
inserted then and never change; its events are append-only (INV-16). The
triggers live in the migration; the CHECKs are mirrored here so ``alembic
check`` sees no difference. This module never imports ``sourcing``
(architecture section 3.1): the award and RFQ are referenced by ID only.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin, TimestampMixin

ORDER_STATUSES = (
    "pending_confirmation",
    "confirmed",
    "in_progress",
    "completed",
    "cancelled",
    "declined",
)
ENDED_FROM = ("pending_confirmation", "confirmed", "in_progress")
DECLINE_REASONS = ("capacity", "price_or_terms", "specification", "other")
CANCEL_REASONS = (
    "buyer_changed_plans",
    "factory_unable",
    "payment_not_received",
    "delivery_delayed",
    "terms_dispute",
    "duplicate",
    "other",
)
PAYMENT_TERMS = ("advance", "deposit_balance", "on_delivery", "net_days", "other")
DELIVERY_METHODS = ("delivered", "ex_works")
CHARGE_KINDS = ("tooling", "mold", "setup", "sample", "shipping", "other")
UNITS = ("piece", "sheet", "kg", "carton")
DOCUMENT_SOURCES = ("rfq", "quotation")
EVENT_KINDS = ("transition", "completion_requested")

AMOUNT = Numeric(14, 2)
UNIT_PRICE = Numeric(14, 4)
QUANTITY = Numeric(14, 3)
RATE = Numeric(5, 2)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _user_fk() -> Any:
    return ForeignKey("users.id", ondelete="SET NULL")


class Order(Base, IdMixin, TimestampMixin):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(_in("status", ORDER_STATUSES), name="status_known"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("currency IN ('EGP')", name="currency_known"),
        CheckConstraint("snapshot_version = 1", name="snapshot_version_known"),
        CheckConstraint(
            "snapshot_sha256 ~ '^[0-9a-f]{64}$'", name="snapshot_sha256_hex"
        ),
        CheckConstraint(
            "jsonb_typeof(excluded_items) = 'array'", name="excluded_items_array"
        ),
        CheckConstraint("rfq_item_count BETWEEN 1 AND 50", name="rfq_item_count_range"),
        CheckConstraint(
            "items_subtotal >= 0 AND charges_total >= 0 AND tax_amount >= 0 "
            "AND total >= 0",
            name="amounts_non_negative",
        ),
        CheckConstraint(
            "total = items_subtotal + charges_total + tax_amount", name="total_sum"
        ),
        CheckConstraint(
            "tax_amount = round((items_subtotal + charges_total) "
            "* tax_rate_percent / 100, 2)",
            name="tax_amount_rule",
        ),
        CheckConstraint(
            "(vat_treatment = 'no_vat' AND tax_rate_percent = 0) OR "
            "(vat_treatment = 'vat_added' AND tax_rate_percent > 0 "
            "AND tax_rate_percent <= 100)",
            name="vat_rate_consistent",
        ),
        CheckConstraint(
            _in("payment_terms", PAYMENT_TERMS), name="payment_terms_known"
        ),
        CheckConstraint(
            "(payment_terms = 'deposit_balance') = (deposit_percent IS NOT NULL)",
            name="deposit_iff_deposit_balance",
        ),
        CheckConstraint(
            "(payment_terms = 'net_days') = (net_days IS NOT NULL)",
            name="net_days_iff_net_days",
        ),
        CheckConstraint(
            "(payment_terms = 'other') = (payment_note IS NOT NULL)",
            name="payment_note_iff_other",
        ),
        CheckConstraint(
            _in("delivery_method", DELIVERY_METHODS), name="delivery_method_known"
        ),
        CheckConstraint(
            "(confirmed_at IS NOT NULL) = ("
            "status IN ('confirmed', 'in_progress', 'completed') "
            "OR ended_from IN ('confirmed', 'in_progress'))",
            name="confirmed_at_rule",
        ),
        CheckConstraint(
            "(started_at IS NULL OR status IN ('in_progress', 'completed') "
            "OR ended_from = 'in_progress') "
            "AND (status <> 'in_progress' OR started_at IS NOT NULL) "
            "AND (ended_from IS DISTINCT FROM 'in_progress' OR started_at IS NOT NULL)",
            name="started_at_rule",
        ),
        CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)",
            name="completed_at_iff_completed",
        ),
        CheckConstraint(
            "(status IN ('cancelled', 'declined')) = (ended_at IS NOT NULL) "
            "AND (ended_at IS NULL) = (ended_from IS NULL) "
            "AND (ended_at IS NULL) = (end_reason IS NULL)",
            name="end_fields",
        ),
        CheckConstraint(
            "ended_from IS NULL OR " + _in("ended_from", ENDED_FROM),
            name="ended_from_known",
        ),
        CheckConstraint(
            "status <> 'declined' OR ended_from = 'pending_confirmation'",
            name="declined_from_pending",
        ),
        CheckConstraint(
            "end_reason IS NULL "
            f"OR (status = 'declined' AND {_in('end_reason', DECLINE_REASONS)}) "
            f"OR (status = 'cancelled' AND {_in('end_reason', CANCEL_REASONS)})",
            name="end_reason_known",
        ),
        CheckConstraint(
            "end_note IS NOT NULL OR NOT ("
            "end_reason = 'other' OR (status = 'cancelled' "
            "AND ended_from IN ('confirmed', 'in_progress')))",
            name="end_note_required",
        ),
        CheckConstraint(
            "end_note IS NULL OR ended_at IS NOT NULL", name="end_note_only_when_ended"
        ),
        CheckConstraint(
            "completion_requested_at IS NULL OR confirmed_at IS NOT NULL",
            name="completion_request_after_confirmation",
        ),
        CheckConstraint(
            "completion_requested_by IS NULL OR completion_requested_at IS NOT NULL",
            name="completion_requested_by_with_time",
        ),
        ForeignKeyConstraint(
            ["award_id", "rfq_id", "buyer_org_id", "factory_org_id"],
            [
                "rfq_awards.id",
                "rfq_awards.rfq_id",
                "rfq_awards.buyer_org_id",
                "rfq_awards.factory_org_id",
            ],
            name="fk_orders_award",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_orders_revision",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("number", name="uq_orders_number"),
        UniqueConstraint("award_id", name="uq_orders_award_id"),
        Index(
            "ix_orders_buyer_org_created",
            "buyer_org_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_orders_factory_org_created",
            "factory_org_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index("ix_orders_status", "status"),
    )

    number: Mapped[int] = mapped_column(
        BigInteger, Identity(start=1001), nullable=False
    )
    award_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="pending_confirmation",
        server_default=text("'pending_confirmation'"),
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    awarded_by: Mapped[uuid.UUID | None] = mapped_column(_user_fk(), nullable=True)
    # Agreed values (INV-15).
    rfq_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rfq_title: Mapped[str] = mapped_column(String(150), nullable=False)
    buyer_name: Mapped[str] = mapped_column(String(100), nullable=False)
    factory_name: Mapped[str] = mapped_column(String(100), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    items_subtotal: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    charges_total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    vat_treatment: Mapped[str] = mapped_column(String(16), nullable=False)
    tax_rate_percent: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    payment_terms: Mapped[str] = mapped_column(String(16), nullable=False)
    deposit_percent: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    net_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    payment_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    delivery_method: Mapped[str] = mapped_column(String(16), nullable=False)
    delivery_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    delivery_governorate_label: Mapped[str] = mapped_column(String(80), nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    target_delivery_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    commercial_notes: Mapped[str] = mapped_column(String(2000), nullable=False)
    rfq_item_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    excluded_items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    snapshot_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default=text("1")
    )
    snapshot_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    # Lifecycle (Step 5.4).
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_from: Mapped[str | None] = mapped_column(String(24), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    end_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    ended_by: Mapped[uuid.UUID | None] = mapped_column(_user_fk(), nullable=True)
    completion_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completion_requested_by: Mapped[uuid.UUID | None] = mapped_column(
        _user_fk(), nullable=True
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 50", name="position_range"),
        CheckConstraint("jsonb_typeof(attributes) = 'array'", name="attributes_array"),
        CheckConstraint(
            "octet_length(attributes::text) <= 8192", name="attributes_size"
        ),
        CheckConstraint(_in("requested_unit", UNITS), name="requested_unit_known"),
        CheckConstraint(_in("offered_unit", UNITS), name="offered_unit_known"),
        CheckConstraint(
            "requested_quantity > 0 AND offered_quantity > 0",
            name="quantities_positive",
        ),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint(
            "line_total = round(offered_quantity * unit_price, 2)",
            name="line_total_rule",
        ),
        CheckConstraint(
            "deviates = (deviation_note IS NOT NULL)", name="deviation_note_iff"
        ),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_items_order",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", "rfq_item_id", name="uq_order_items_rfq_item"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    rfq_item_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    packaging_type_label: Mapped[str] = mapped_column(String(80), nullable=False)
    product_type_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    material_label: Mapped[str] = mapped_column(String(80), nullable=False)
    printing_method_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    finish_labels: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    length_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    colors_count: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    quality_requirements: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    item_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    attributes: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    requested_quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    requested_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    offered_quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    offered_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(UNIT_PRICE, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    moq: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    lead_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    deviates: Mapped[bool] = mapped_column(Boolean, nullable=False)
    deviation_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    line_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class OrderCharge(Base):
    __tablename__ = "order_charges"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        CheckConstraint(_in("kind", CHARGE_KINDS), name="kind_known"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_charges_order",
            ondelete="RESTRICT",
        ),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    amount: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)


class OrderDocument(Base):
    __tablename__ = "order_documents"
    __table_args__ = (
        CheckConstraint(_in("source", DOCUMENT_SOURCES), name="source_known"),
        CheckConstraint("position BETWEEN 1 AND 20", name="position_range"),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_documents_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["file_id", "owner_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_order_documents_file",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "order_id", "position", name="uq_order_documents_order_position"
        ),
        Index("ix_order_documents_file_id", "file_id"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    owner_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class OrderEvent(Base, IdMixin):
    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="seq_positive"),
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind_known"),
        CheckConstraint(
            f"(from_status IS NULL OR {_in('from_status', ORDER_STATUSES)}) "
            f"AND {_in('to_status', ORDER_STATUSES)}",
            name="statuses_known",
        ),
        CheckConstraint(
            "kind = 'transition' OR from_status = to_status",
            name="completion_keeps_status",
        ),
        CheckConstraint(
            "(seq = 1) = (from_status IS NULL) "
            "AND (seq <> 1 OR to_status = 'pending_confirmation')",
            name="creation_first",
        ),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_events_order",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", "seq", name="uq_order_events_order_seq"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    # No foreign keys (as audit_events): history outlives the users it names.
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor_org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp()"),
    )


class OrderMessage(Base, IdMixin):
    """One message between the two parties of a confirmed order. Append-only,
    like ``order_events``: neither side can change what was said."""

    __tablename__ = "order_messages"
    __table_args__ = (
        CheckConstraint("body IS NOT NULL OR file_id IS NOT NULL", name="body_or_file"),
        CheckConstraint("body IS NULL OR body <> ''", name="body_not_empty"),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_messages_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["file_id", "sender_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_order_messages_file",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", "seq", name="uq_order_messages_order_seq"),
        Index("ix_order_messages_file_id", "file_id"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    sender_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # No foreign key (as order_events): the message outlives its writer.
    sender_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    body: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    file_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp()"),
    )


class OrderMessageReader(Base):
    """How far one person has read an order's messages, and what they were
    last told about: one notification for each stretch they have not read."""

    __tablename__ = "order_message_readers"
    __table_args__ = (
        CheckConstraint("read_seq >= 0 AND notified_seq >= 0", name="seqs_positive"),
        ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_message_readers_order",
            ondelete="RESTRICT",
        ),
        Index("ix_order_message_readers_user_id", "user_id"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    read_seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # When they last had the conversation open.
    seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notified_seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    emailed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
