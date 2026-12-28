"""Sourcing tables (Phase 5; data model section 2).

Step 5.1 (M5.1): ``rfqs`` and their children. Every child carries the
buyer organization through a composite foreign key, so a row can never name
another tenant's RFQ, item or file (INV-02, INV-18). The lifecycle rules the
database proves itself (INV-01, INV-03) are CHECKs here and triggers in the
migration: a published RFQ is frozen except for a later deadline, only drafts
are deleted, and a cancelled RFQ never changes.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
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
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin, TimestampMixin

RFQ_STATUSES = ("draft", "published", "closed", "awarded", "cancelled")
CLOSE_REASONS = ("manual", "deadline")
CANCEL_REASONS = (
    "requirements_changed",
    "no_longer_needed",
    "budget",
    "no_suitable_offers",
    "other",
)
UNITS = ("piece", "sheet", "kg", "carton")
CURRENCIES = ("EGP",)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _vocab_fk(table: str, column: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        [f"{column}_id", f"{column}_list"],
        ["vocabulary_values.id", "vocabulary_values.list"],
        name=f"fk_{table}_{column}",
        ondelete="RESTRICT",
    )


class Rfq(Base, IdMixin, TimestampMixin):
    __tablename__ = "rfqs"
    __table_args__ = (
        CheckConstraint("buyer_org_type = 'buyer'", name="buyer_org_type_fixed"),
        CheckConstraint(
            "packaging_type_list = 'packaging_type'", name="packaging_type_list_fixed"
        ),
        CheckConstraint(
            "delivery_governorate_list = 'governorate'",
            name="delivery_governorate_list_fixed",
        ),
        CheckConstraint(
            "char_length(btrim(title)) BETWEEN 3 AND 150", name="title_length"
        ),
        CheckConstraint(_in("currency", CURRENCIES), name="currency_known"),
        CheckConstraint(_in("status", RFQ_STATUSES), name="status_known"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "close_reason IS NULL OR " + _in("close_reason", CLOSE_REASONS),
            name="close_reason_known",
        ),
        CheckConstraint(
            "cancel_reason IS NULL OR " + _in("cancel_reason", CANCEL_REASONS),
            name="cancel_reason_known",
        ),
        CheckConstraint(
            "status = 'draft' OR (published_at IS NOT NULL AND packaging_type_id "
            "IS NOT NULL AND delivery_governorate_id IS NOT NULL AND "
            "target_delivery_date IS NOT NULL AND quote_deadline IS NOT NULL)",
            name="published_complete",
        ),
        CheckConstraint(
            "status <> 'draft' OR published_at IS NULL", name="draft_unpublished"
        ),
        CheckConstraint(
            "published_at IS NULL OR quote_deadline > published_at",
            name="deadline_after_publish",
        ),
        CheckConstraint(
            "(closed_at IS NULL) = (close_reason IS NULL)", name="close_fields"
        ),
        CheckConstraint(
            "status NOT IN ('closed', 'awarded') OR closed_at IS NOT NULL",
            name="closed_has_closed_at",
        ),
        CheckConstraint(
            "close_reason IS DISTINCT FROM 'deadline' OR closed_at = quote_deadline",
            name="deadline_close_at_deadline",
        ),
        CheckConstraint(
            "(status = 'cancelled') = "
            "(cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)",
            name="cancel_fields",
        ),
        CheckConstraint(
            "cancel_reason IS DISTINCT FROM 'other' OR cancel_note IS NOT NULL",
            name="cancel_note_for_other",
        ),
        # Step 5.3 (M5.3, INV-19): awarded iff the RFQ points to its own
        # active award. No referential actions; created after rfq_awards.
        CheckConstraint(
            "(status = 'awarded') = (active_award_id IS NOT NULL)",
            name="awarded_iff_pointer",
        ),
        ForeignKeyConstraint(
            ["active_award_id", "id", "active_award_flag"],
            ["rfq_awards.id", "rfq_awards.rfq_id", "rfq_awards.active"],
            name="fk_rfqs_active_award",
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["buyer_org_id", "buyer_org_type"],
            ["organizations.id", "organizations.type"],
            name="fk_rfqs_buyer_org",
            ondelete="RESTRICT",
        ),
        _vocab_fk("rfqs", "packaging_type"),
        _vocab_fk("rfqs", "delivery_governorate"),
        UniqueConstraint("number", name="uq_rfqs_number"),
        UniqueConstraint("id", "buyer_org_id", name="uq_rfqs_id_buyer_org_id"),
        UniqueConstraint("id", "currency", name="uq_rfqs_id_currency"),
        Index(
            "ix_rfqs_buyer_created",
            "buyer_org_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index("ix_rfqs_buyer_status", "buyer_org_id", "status"),
        Index(
            "ix_rfqs_published_deadline",
            "quote_deadline",
            postgresql_where=text("status = 'published'"),
        ),
    )

    number: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), nullable=False
    )
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="buyer", server_default=text("'buyer'")
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str] = mapped_column(
        String(4000), nullable=False, default="", server_default=text("''")
    )
    packaging_type_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    packaging_type_list: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="packaging_type",
        server_default=text("'packaging_type'"),
    )
    delivery_governorate_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, nullable=True
    )
    delivery_governorate_list: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="governorate",
        server_default=text("'governorate'"),
    )
    delivery_address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Who the factory talks to; it sees them on an order it confirmed.
    contact_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    quote_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    currency: Mapped[str] = mapped_column(
        CHAR(3), nullable=False, default="EGP", server_default=text("'EGP'")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default=text("'draft'")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    awarded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    close_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cancel_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    active_award_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    active_award_flag: Mapped[bool | None] = mapped_column(
        Boolean,
        Computed(
            "CASE WHEN active_award_id IS NULL THEN NULL ELSE true END",
            persisted=True,
        ),
        nullable=True,
    )


class RfqItem(Base, IdMixin):
    __tablename__ = "rfq_items"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 50", name="position_range"),
        CheckConstraint("char_length(btrim(name)) > 0", name="name_present"),
        CheckConstraint(
            "packaging_type_list = 'packaging_type'", name="packaging_type_list_fixed"
        ),
        CheckConstraint("material_list = 'material'", name="material_list_fixed"),
        CheckConstraint(
            "printing_method_list = 'printing_method'",
            name="printing_method_list_fixed",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(_in("unit", UNITS), name="unit_known"),
        CheckConstraint(
            "length_mm IS NULL OR length_mm BETWEEN 1 AND 100000", name="length_range"
        ),
        CheckConstraint(
            "width_mm IS NULL OR width_mm BETWEEN 1 AND 100000", name="width_range"
        ),
        CheckConstraint(
            "height_mm IS NULL OR height_mm BETWEEN 1 AND 100000", name="height_range"
        ),
        CheckConstraint(
            "colors_count IS NULL OR colors_count BETWEEN 0 AND 12",
            name="colors_count_range",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_items_rfq",
            ondelete="CASCADE",
        ),
        _vocab_fk("rfq_items", "packaging_type"),
        ForeignKeyConstraint(
            ["product_type_id", "packaging_type_id"],
            ["vocabulary_values.id", "vocabulary_values.parent_id"],
            name="fk_rfq_items_product_type",
            ondelete="RESTRICT",
        ),
        _vocab_fk("rfq_items", "material"),
        _vocab_fk("rfq_items", "printing_method"),
        UniqueConstraint("rfq_id", "position", name="uq_rfq_items_rfq_id_position"),
        UniqueConstraint("id", "rfq_id", name="uq_rfq_items_id_rfq_id"),
    )

    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    packaging_type_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    packaging_type_list: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="packaging_type",
        server_default=text("'packaging_type'"),
    )
    product_type_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    length_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    material_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    material_list: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="material",
        server_default=text("'material'"),
    )
    printing_method_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    printing_method_list: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="printing_method",
        server_default=text("'printing_method'"),
    )
    colors_count: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    quality_requirements: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class RfqItemFinish(Base):
    __tablename__ = "rfq_item_finishes"
    __table_args__ = (
        CheckConstraint("finish_list = 'finish'", name="finish_list_fixed"),
        _vocab_fk("rfq_item_finishes", "finish"),
        Index("ix_rfq_item_finishes_finish_id", "finish_id"),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rfq_items.id", ondelete="CASCADE"), primary_key=True
    )
    finish_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    finish_list: Mapped[str] = mapped_column(
        String(20), nullable=False, default="finish", server_default=text("'finish'")
    )


class RfqItemAttribute(Base):
    __tablename__ = "rfq_item_attributes"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 20", name="position_range"),
        CheckConstraint("char_length(btrim(name)) > 0", name="name_present"),
        CheckConstraint("char_length(btrim(value)) > 0", name="value_present"),
        Index(
            "uq_rfq_item_attributes_item_name",
            "item_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rfq_items.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[str] = mapped_column(String(200), nullable=False)


class RfqAttachment(Base):
    __tablename__ = "rfq_attachments"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_attachments_rfq",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["item_id", "rfq_id"],
            ["rfq_items.id", "rfq_items.rfq_id"],
            name="fk_rfq_attachments_item",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["file_id", "buyer_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_rfq_attachments_file",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "rfq_id", "position", name="uq_rfq_attachments_rfq_id_position"
        ),
        Index("ix_rfq_attachments_file_id", "file_id"),
    )

    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


# --- Step 5.2 (M5.2): invitations and quotations (data model section 2.2) ---

INVITATION_STATUSES = ("pending", "accepted", "declined", "revoked")
DECLINE_REASONS = ("capacity", "not_our_products", "deadline_too_short", "other")
REVOKE_REASONS = (
    "factory_unsuitable",
    "invited_by_mistake",
    "requirements_changed",
    "other",
)
QUOTATION_STATUSES = ("draft", "submitted", "withdrawn")
WITHDRAW_REASONS = ("pricing_error", "capacity", "terms_changed", "other")
REVISION_STATUSES = ("draft", "submitted", "superseded")
PAYMENT_TERMS = ("advance", "deposit_balance", "on_delivery", "net_days", "other")
DELIVERY_METHODS = ("delivered", "ex_works")
VAT_TREATMENTS = ("vat_added", "no_vat")
CHARGE_KINDS = ("tooling", "mold", "setup", "sample", "shipping", "other")
AMOUNT = Numeric(14, 2)
UNIT_PRICE = Numeric(14, 4)
QUANTITY = Numeric(14, 3)
RATE = Numeric(5, 2)


class RfqInvitation(Base, IdMixin, TimestampMixin):
    __tablename__ = "rfq_invitations"
    __table_args__ = (
        CheckConstraint("factory_org_type = 'factory'", name="factory_org_type_fixed"),
        CheckConstraint(_in("status", INVITATION_STATUSES), name="status_known"),
        CheckConstraint("buyer_org_id <> factory_org_id", name="distinct_parties"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "status NOT IN ('accepted', 'declined') OR responded_at IS NOT NULL",
            name="responded_when_answered",
        ),
        CheckConstraint(
            "status <> 'pending' OR responded_at IS NULL", name="pending_unanswered"
        ),
        CheckConstraint(
            "(status = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_fields"
        ),
        CheckConstraint(
            "decline_reason IS NULL OR " + _in("decline_reason", DECLINE_REASONS),
            name="decline_reason_known",
        ),
        CheckConstraint(
            "(status = 'declined') = (decline_reason IS NOT NULL)",
            name="decline_reason_iff_declined",
        ),
        CheckConstraint(
            "decline_reason IS DISTINCT FROM 'other' OR decline_note IS NOT NULL",
            name="decline_note_for_other",
        ),
        CheckConstraint(
            "revoke_reason IS NULL OR " + _in("revoke_reason", REVOKE_REASONS),
            name="revoke_reason_known",
        ),
        CheckConstraint(
            "(status = 'revoked') = (revoke_reason IS NOT NULL)",
            name="revoke_reason_iff_revoked",
        ),
        CheckConstraint(
            "revoke_reason IS DISTINCT FROM 'other' OR revoke_note IS NOT NULL",
            name="revoke_note_for_other",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_invitations_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["factory_org_id", "factory_org_type"],
            ["organizations.id", "organizations.type"],
            name="fk_rfq_invitations_factory_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id", "rfq_id", "factory_org_id", name="uq_rfq_invitations_id_rfq_factory"
        ),
        Index(
            "uq_rfq_invitations_active",
            "rfq_id",
            "factory_org_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'accepted')"),
        ),
        Index(
            "ix_rfq_invitations_factory_invited",
            "factory_org_id",
            text("invited_at DESC"),
            text("id DESC"),
        ),
        Index("ix_rfq_invitations_rfq_status", "rfq_id", "status"),
    )

    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="factory", server_default=text("'factory'")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default=text("'pending'")
    )
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    invited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    viewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    responded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    not_selected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decline_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decline_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    revoke_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class Quotation(Base, IdMixin, TimestampMixin):
    __tablename__ = "quotations"
    __table_args__ = (
        CheckConstraint(_in("status", QUOTATION_STATUSES), name="status_known"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "status = 'draft' OR current_revision_id IS NOT NULL",
            name="sent_has_revision",
        ),
        CheckConstraint(
            "status <> 'draft' OR current_revision_id IS NULL",
            name="draft_has_no_revision",
        ),
        CheckConstraint(
            "withdraw_reason IS NULL OR " + _in("withdraw_reason", WITHDRAW_REASONS),
            name="withdraw_reason_known",
        ),
        CheckConstraint(
            "(status = 'withdrawn') = (withdraw_reason IS NOT NULL)",
            name="withdraw_reason_iff_withdrawn",
        ),
        CheckConstraint(
            "(status = 'withdrawn') = (withdrawn_at IS NOT NULL)",
            name="withdrawn_at_iff_withdrawn",
        ),
        CheckConstraint(
            "withdraw_reason IS DISTINCT FROM 'other' OR withdraw_note IS NOT NULL",
            name="withdraw_note_for_other",
        ),
        ForeignKeyConstraint(
            ["invitation_id", "rfq_id", "factory_org_id"],
            [
                "rfq_invitations.id",
                "rfq_invitations.rfq_id",
                "rfq_invitations.factory_org_id",
            ],
            name="fk_quotations_invitation",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_quotations_rfq",
            ondelete="RESTRICT",
        ),
        # Not deferrable: the revision exists before the pointer is set.
        ForeignKeyConstraint(
            ["current_revision_id", "id"],
            ["quotation_revisions.id", "quotation_revisions.quotation_id"],
            name="fk_quotations_current_revision",
            use_alter=True,
        ),
        UniqueConstraint("invitation_id", name="uq_quotations_invitation_id"),
        UniqueConstraint(
            "id", "rfq_id", "factory_org_id", name="uq_quotations_id_rfq_factory"
        ),
        Index("ix_quotations_rfq_status", "rfq_id", "status"),
    )

    invitation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default=text("'draft'")
    )
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    withdraw_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    withdraw_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


class QuotationRevision(Base, IdMixin, TimestampMixin):
    __tablename__ = "quotation_revisions"
    __table_args__ = (
        CheckConstraint("revision_no >= 1", name="revision_no_positive"),
        CheckConstraint(_in("status", REVISION_STATUSES), name="status_known"),
        CheckConstraint(
            _in("payment_terms", PAYMENT_TERMS), name="payment_terms_known"
        ),
        CheckConstraint(
            "(payment_terms = 'deposit_balance') = (deposit_percent IS NOT NULL)",
            name="deposit_iff_deposit_balance",
        ),
        CheckConstraint(
            "deposit_percent IS NULL OR deposit_percent BETWEEN 1 AND 99",
            name="deposit_range",
        ),
        CheckConstraint(
            "(payment_terms = 'net_days') = (net_days IS NOT NULL)",
            name="net_days_iff_net_days",
        ),
        CheckConstraint(
            "net_days IS NULL OR net_days BETWEEN 1 AND 180", name="net_days_range"
        ),
        CheckConstraint(
            "(payment_terms = 'other') = (payment_note IS NOT NULL)",
            name="payment_note_iff_other",
        ),
        CheckConstraint(
            _in("delivery_method", DELIVERY_METHODS), name="delivery_method_known"
        ),
        CheckConstraint("delivery_days BETWEEN 0 AND 365", name="delivery_days_range"),
        CheckConstraint(_in("vat_treatment", VAT_TREATMENTS), name="vat_known"),
        CheckConstraint("tax_rate_percent BETWEEN 0 AND 100", name="tax_rate_range"),
        CheckConstraint(
            "(vat_treatment = 'no_vat' AND tax_rate_percent = 0) OR "
            "(vat_treatment = 'vat_added' AND tax_rate_percent > 0)",
            name="vat_rate_consistent",
        ),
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
            "(status = 'draft') = (submitted_at IS NULL)", name="submitted_at_iff_sent"
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)",
            name="superseded_at_iff_superseded",
        ),
        ForeignKeyConstraint(
            ["quotation_id", "rfq_id", "factory_org_id"],
            ["quotations.id", "quotations.rfq_id", "quotations.factory_org_id"],
            name="fk_quotation_revisions_quotation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "currency"],
            ["rfqs.id", "rfqs.currency"],
            name="fk_quotation_revisions_currency",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "quotation_id", "revision_no", name="uq_quotation_revisions_number"
        ),
        UniqueConstraint(
            "id", "quotation_id", name="uq_quotation_revisions_id_quotation_id"
        ),
        UniqueConstraint("id", "rfq_id", name="uq_quotation_revisions_id_rfq_id"),
        UniqueConstraint(
            "id",
            "rfq_id",
            "factory_org_id",
            name="uq_quotation_revisions_id_rfq_factory",
        ),
        Index(
            "uq_quotation_revisions_one_draft",
            "quotation_id",
            unique=True,
            postgresql_where=text("status = 'draft'"),
        ),
        Index(
            "uq_quotation_revisions_one_submitted",
            "quotation_id",
            unique=True,
            postgresql_where=text("status = 'submitted'"),
        ),
    )

    quotation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    revision_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default=text("'draft'")
    )
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    payment_terms: Mapped[str] = mapped_column(String(16), nullable=False)
    deposit_percent: Mapped[Decimal | None] = mapped_column(RATE, nullable=True)
    net_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    payment_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    delivery_method: Mapped[str] = mapped_column(String(16), nullable=False)
    delivery_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    vat_treatment: Mapped[str] = mapped_column(String(16), nullable=False)
    tax_rate_percent: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    items_subtotal: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    charges_total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    commercial_notes: Mapped[str] = mapped_column(
        String(2000), nullable=False, default="", server_default=text("''")
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class QuotationItem(Base):
    __tablename__ = "quotation_items"
    __table_args__ = (
        CheckConstraint("offered_quantity > 0", name="quantity_positive"),
        CheckConstraint(_in("unit", UNITS), name="unit_known"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint(
            "line_total = round(offered_quantity * unit_price, 2)",
            name="line_total_rule",
        ),
        CheckConstraint("moq IS NULL OR moq > 0", name="moq_positive"),
        CheckConstraint(
            "moq IS NULL OR offered_quantity >= moq", name="quantity_covers_moq"
        ),
        CheckConstraint("lead_days BETWEEN 1 AND 365", name="lead_days_range"),
        CheckConstraint(
            "deviates = (deviation_note IS NOT NULL)", name="deviation_note_iff"
        ),
        ForeignKeyConstraint(
            ["revision_id", "rfq_id"],
            ["quotation_revisions.id", "quotation_revisions.rfq_id"],
            name="fk_quotation_items_revision",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["rfq_item_id", "rfq_id"],
            ["rfq_items.id", "rfq_items.rfq_id"],
            name="fk_quotation_items_rfq_item",
            ondelete="RESTRICT",
        ),
        Index("ix_quotation_items_rfq_item_id", "rfq_item_id"),
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    rfq_item_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    offered_quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(UNIT_PRICE, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)
    moq: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    lead_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    deviates: Mapped[bool] = mapped_column(nullable=False, default=False)
    deviation_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class QuotationCharge(Base, IdMixin):
    __tablename__ = "quotation_charges"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        CheckConstraint(_in("kind", CHARGE_KINDS), name="kind_known"),
        CheckConstraint(
            "(kind = 'other') = (description IS NOT NULL)",
            name="description_iff_other",
        ),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
        UniqueConstraint(
            "revision_id", "position", name="uq_quotation_charges_revision_position"
        ),
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("quotation_revisions.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    amount: Mapped[Decimal] = mapped_column(AMOUNT, nullable=False)


class QuotationAttachment(Base):
    __tablename__ = "quotation_attachments"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_quotation_attachments_revision",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["file_id", "factory_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_quotation_attachments_file",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "revision_id",
            "position",
            name="uq_quotation_attachments_revision_position",
        ),
        Index("ix_quotation_attachments_file_id", "file_id"),
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


# ───────────────────────── Step 5.3 (M5.3) ─────────────────────────

AWARD_STATUSES = ("active", "declined", "withdrawn", "cancelled")


class RfqAward(Base, IdMixin):
    """One active award per RFQ, one award per quotation ever (INV-12). The
    revision belongs to the same RFQ, factory and quotation (composite FKs);
    the insert trigger requires a submitted offer on a closed RFQ (INV-13)."""

    __tablename__ = "rfq_awards"
    __table_args__ = (
        CheckConstraint(_in("status", AWARD_STATUSES), name="status_known"),
        CheckConstraint(
            "(status = 'active') = (ended_at IS NULL)", name="ended_at_iff_ended"
        ),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_awards_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_rfq_awards_revision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["revision_id", "quotation_id"],
            ["quotation_revisions.id", "quotation_revisions.quotation_id"],
            name="fk_rfq_awards_revision_quotation",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("quotation_id", name="uq_rfq_awards_quotation_id"),
        UniqueConstraint("id", "rfq_id", "active", name="uq_rfq_awards_id_rfq_active"),
        UniqueConstraint(
            "id",
            "rfq_id",
            "buyer_org_id",
            "factory_org_id",
            name="uq_rfq_awards_id_rfq_parties",
        ),
        Index(
            "uq_rfq_awards_one_active",
            "rfq_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    quotation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    factory_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default=text("'active'")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, Computed("status = 'active'", persisted=True), nullable=False
    )
    awarded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    awarded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class RfqReminderDelivery(Base):
    """Deadline reminder ledger (Phase 5, reminder correctness fix): one row
    per invitation and deadline value reminded, written in the transaction
    that creates the reminder's notifications and email messages, so a re-run
    of the send job (at-least-once delivery) finds it and creates nothing.
    Deleted with its invitation; never updated."""

    __tablename__ = "rfq_reminder_deliveries"

    invitation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rfq_invitations.id", ondelete="CASCADE"), primary_key=True
    )
    deadline: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    # The send job that delivered it (diagnostics only: jobs are purged, so
    # no foreign key).
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
