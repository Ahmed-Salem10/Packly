"""Phase 5, Step 5.3 (M5.3): awards and orders.

Data model section 2.3:
- ``rfq_awards``: one active award per RFQ and one award per quotation ever
  (INV-12); the awarded revision belongs to the same RFQ, factory and
  quotation (composite foreign keys); trigger ``rfq_award_checks`` requires a
  submitted revision of a submitted quotation on a ``closed`` RFQ (INV-13);
  trigger ``rfq_award_status`` allows only ``active`` → ``declined |
  withdrawn | cancelled`` with ``ended_at`` and no other change.
- ``rfqs.active_award_id`` and the generated ``active_award_flag``; CHECK
  ``(status = 'awarded') = (active_award_id IS NOT NULL)`` and the composite
  foreign key to the award's ``(id, rfq_id, active)`` (INV-19): the pointer
  names an active award of the same RFQ.
- ``orders`` (one per award, INV-14) with the typed snapshot of the agreed
  values (INV-15), per-status CHECKs (INV-17) and trigger
  ``orders_agreed_immutable``; ``order_items``, ``order_charges`` and
  ``order_documents`` (inserted once in the award transaction, then
  immutable: ``order_children_immutable``); ``order_events`` (append-only,
  INV-16). The Step 5.4 columns (transitions, completion request) are created
  here and stay unused until then.
- The M5.3 audit actions.

Beyond the data model table (recorded here): ``rfq_awards`` also references
``(revision_id, quotation_id)`` so an award cannot pair a quotation with
another quotation's revision, and ``rfq_award_checks`` also requires the
quotation to be ``submitted`` (a withdrawn quotation keeps its last revision
``submitted``). Both back service rules the workflow already states
(workflows section 5, preconditions 4 and 5).

Forward-only once used: the downgrade refuses while any award exists
(an order needs an award); otherwise it drops in reverse.

Revision ID: b7d3f5a9c2e8
Revises: f2a6c8e4b1d7
Create Date: 2026-12-10
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "b7d3f5a9c2e8"
down_revision: str | Sequence[str] | None = "f2a6c8e4b1d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_awards")
_M51 = _load("e7b3d9f1a2c5_rfqs.py", "_m51_for_awards")
_M52 = _load("f2a6c8e4b1d7_quotations.py", "_m52_for_awards")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M52.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "award.created": ("quotation_id", "revision_id", "order_id"),
    "quotation.attachment_viewed": (),
    "order.document_viewed": (),
}

AWARD_STATUSES = ("active", "declined", "withdrawn", "cancelled")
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
DOCUMENT_SOURCES = ("rfq", "quotation")
EVENT_KINDS = ("transition", "completion_requested")
UNITS = _M51.UNITS


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose awards or orders."""


_in = _M51._in
_ts = _M51._ts
_user = _M51._user


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


AMOUNT = sa.Numeric(14, 2)
UNIT_PRICE = sa.Numeric(14, 4)
QUANTITY = sa.Numeric(14, 3)
RATE = sa.Numeric(5, 2)

TRIGGER_SQL = """
CREATE FUNCTION rfq_award_checks() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    rfq_status text;
    revision_status text;
    quotation_status text;
BEGIN
    SELECT status INTO rfq_status FROM rfqs WHERE id = NEW.rfq_id;
    SELECT status INTO revision_status FROM quotation_revisions
        WHERE id = NEW.revision_id;
    SELECT status INTO quotation_status FROM quotations WHERE id = NEW.quotation_id;
    IF rfq_status IS DISTINCT FROM 'closed' THEN
        RAISE EXCEPTION 'rfq_awards: RFQ % is not closed', NEW.rfq_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF revision_status IS DISTINCT FROM 'submitted'
       OR quotation_status IS DISTINCT FROM 'submitted' THEN
        RAISE EXCEPTION 'rfq_awards: revision % is not a submitted offer',
            NEW.revision_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'active' OR NEW.ended_at IS NOT NULL THEN
        RAISE EXCEPTION 'rfq_awards: a new award is active'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER rfq_award_checks BEFORE INSERT ON rfq_awards
    FOR EACH ROW EXECUTE FUNCTION rfq_award_checks();

CREATE FUNCTION rfq_award_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND OLD.status = 'active'
       AND NEW.status IN ('declined', 'withdrawn', 'cancelled')
       AND NEW.ended_at IS NOT NULL
       AND (to_jsonb(NEW) - 'status' - 'active' - 'ended_at' - 'awarded_by')
           = (to_jsonb(OLD) - 'status' - 'active' - 'ended_at' - 'awarded_by')
       AND (NEW.awarded_by IS NULL OR NEW.awarded_by = OLD.awarded_by) THEN
        RETURN NEW;
    END IF;
    -- ON DELETE SET NULL of the awarding user: nothing else changes.
    IF TG_OP = 'UPDATE' AND NEW.awarded_by IS NULL
       AND (to_jsonb(NEW) - 'awarded_by') = (to_jsonb(OLD) - 'awarded_by') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'rfq_awards: award % is % and cannot change this way',
        OLD.id, OLD.status USING ERRCODE = 'check_violation';
END $$;

CREATE TRIGGER rfq_award_status BEFORE UPDATE OR DELETE ON rfq_awards
    FOR EACH ROW EXECUTE FUNCTION rfq_award_status();

CREATE FUNCTION orders_agreed_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    mutable text[] := ARRAY[
        'status', 'version', 'confirmed_at', 'started_at', 'completed_at',
        'ended_at', 'ended_from', 'end_reason', 'end_note', 'ended_by',
        'completion_requested_at', 'completion_requested_by', 'awarded_by',
        'updated_at'
    ];
BEGIN
    IF (to_jsonb(NEW) - mutable) <> (to_jsonb(OLD) - mutable) THEN
        RAISE EXCEPTION 'orders: the agreed values of order % never change', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> OLD.status AND NOT (
        (OLD.status = 'pending_confirmation'
            AND NEW.status IN ('confirmed', 'declined', 'cancelled'))
        OR (OLD.status = 'confirmed'
            AND NEW.status IN ('in_progress', 'completed', 'cancelled'))
        OR (OLD.status = 'in_progress' AND NEW.status IN ('completed', 'cancelled'))
    ) THEN
        RAISE EXCEPTION 'orders: order % cannot go from % to %',
            OLD.id, OLD.status, NEW.status USING ERRCODE = 'check_violation';
    END IF;
    -- Set-once fields.
    IF (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.started_at IS NOT NULL AND NEW.started_at IS DISTINCT FROM OLD.started_at)
       OR (OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at)
       OR (OLD.ended_at IS NOT NULL AND NEW.ended_at IS DISTINCT FROM OLD.ended_at)
       OR (OLD.ended_from IS NOT NULL AND NEW.ended_from IS DISTINCT FROM OLD.ended_from)
       OR (OLD.end_reason IS NOT NULL AND NEW.end_reason IS DISTINCT FROM OLD.end_reason)
       OR (OLD.end_note IS NOT NULL AND NEW.end_note IS DISTINCT FROM OLD.end_note) THEN
        RAISE EXCEPTION 'orders: recorded times and reasons of order % never change',
            OLD.id USING ERRCODE = 'check_violation';
    END IF;
    -- The completion request (O10): once, while confirmed or in progress,
    -- without a status change.
    IF NEW.completion_requested_at IS DISTINCT FROM OLD.completion_requested_at
       AND NOT (OLD.completion_requested_at IS NULL
                AND NEW.status = OLD.status
                AND OLD.status IN ('confirmed', 'in_progress')) THEN
        RAISE EXCEPTION 'orders: completion of order % can be requested once, '
            'while confirmed or in progress', OLD.id USING ERRCODE = 'check_violation';
    END IF;
    -- User references only change by ON DELETE SET NULL after they are set.
    IF (OLD.awarded_by IS NOT NULL AND NEW.awarded_by IS NOT NULL
            AND NEW.awarded_by <> OLD.awarded_by)
       OR (OLD.ended_by IS NOT NULL AND NEW.ended_by IS NOT NULL
            AND NEW.ended_by <> OLD.ended_by)
       OR (OLD.completion_requested_by IS NOT NULL
            AND NEW.completion_requested_by IS NOT NULL
            AND NEW.completion_requested_by <> OLD.completion_requested_by) THEN
        RAISE EXCEPTION 'orders: the recorded actors of order % never change', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER orders_agreed_immutable BEFORE UPDATE ON orders
    FOR EACH ROW EXECUTE FUNCTION orders_agreed_immutable();

CREATE FUNCTION order_children_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%: order rows never change (% refused)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'check_violation';
END $$;

CREATE FUNCTION order_events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'order_events is append-only (% refused)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END $$;
"""

CHILD_TABLES = ("order_items", "order_charges", "order_documents")

DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM rfq_awards) THEN
        RAISE EXCEPTION 'b7d3f5a9c2e8 downgrade refused: awards exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    t = "rfq_awards"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(16),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "active",
            sa.Boolean(),
            sa.Computed("status = 'active'", persisted=True),
            nullable=False,
        ),
        _user("awarded_by"),
        _ts("awarded_at", nullable=False),
        _ts("ended_at"),
        sa.Column("note", sa.String(500), nullable=True),
        _check(t, "status_known", _in("status", AWARD_STATUSES)),
        _check(t, "ended_at_iff_ended", "(status = 'active') = (ended_at IS NULL)"),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_awards_rfq",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_rfq_awards_revision",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "quotation_id"],
            ["quotation_revisions.id", "quotation_revisions.quotation_id"],
            name="fk_rfq_awards_revision_quotation",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rfq_awards")),
        sa.UniqueConstraint("quotation_id", name="uq_rfq_awards_quotation_id"),
        sa.UniqueConstraint(
            "id", "rfq_id", "active", name="uq_rfq_awards_id_rfq_active"
        ),
        sa.UniqueConstraint(
            "id",
            "rfq_id",
            "buyer_org_id",
            "factory_org_id",
            name="uq_rfq_awards_id_rfq_parties",
        ),
    )
    op.create_index(
        "uq_rfq_awards_one_active",
        t,
        ["rfq_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.add_column("rfqs", sa.Column("active_award_id", sa.Uuid(), nullable=True))
    op.add_column(
        "rfqs",
        sa.Column(
            "active_award_flag",
            sa.Boolean(),
            sa.Computed(
                "CASE WHEN active_award_id IS NULL THEN NULL ELSE true END",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        op.f("ck_rfqs_awarded_iff_pointer"),
        "rfqs",
        "(status = 'awarded') = (active_award_id IS NOT NULL)",
    )
    # No referential actions (MATCH SIMPLE: unchecked while the pointer is
    # NULL). Ending an award still pointed to is refused; clear it first.
    op.create_foreign_key(
        "fk_rfqs_active_award",
        "rfqs",
        "rfq_awards",
        ["active_award_id", "id", "active_award_flag"],
        ["id", "rfq_id", "active"],
    )

    t = "orders"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.BigInteger(), sa.Identity(start=1001), nullable=False),
        sa.Column("award_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(24),
            server_default=sa.text("'pending_confirmation'"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _user("awarded_by"),
        # Agreed values (INV-15): typed copies taken at award time.
        sa.Column("rfq_number", sa.BigInteger(), nullable=False),
        sa.Column("rfq_title", sa.String(150), nullable=False),
        sa.Column("buyer_name", sa.String(100), nullable=False),
        sa.Column("factory_name", sa.String(100), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("items_subtotal", AMOUNT, nullable=False),
        sa.Column("charges_total", AMOUNT, nullable=False),
        sa.Column("vat_treatment", sa.String(16), nullable=False),
        sa.Column("tax_rate_percent", RATE, nullable=False),
        sa.Column("tax_amount", AMOUNT, nullable=False),
        sa.Column("total", AMOUNT, nullable=False),
        sa.Column("payment_terms", sa.String(16), nullable=False),
        sa.Column("deposit_percent", RATE, nullable=True),
        sa.Column("net_days", sa.SmallInteger(), nullable=True),
        sa.Column("payment_note", sa.String(500), nullable=True),
        sa.Column("delivery_method", sa.String(16), nullable=False),
        sa.Column("delivery_days", sa.SmallInteger(), nullable=False),
        sa.Column("delivery_governorate_label", sa.String(80), nullable=False),
        sa.Column("delivery_address", sa.String(200), nullable=True),
        sa.Column("target_delivery_date", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("commercial_notes", sa.String(2000), nullable=False),
        sa.Column("rfq_item_count", sa.SmallInteger(), nullable=False),
        sa.Column(
            "excluded_items",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "snapshot_version",
            sa.SmallInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("snapshot_sha256", sa.CHAR(64), nullable=False),
        # Lifecycle (Step 5.4).
        _ts("confirmed_at"),
        _ts("started_at"),
        _ts("completed_at"),
        _ts("ended_at"),
        sa.Column("ended_from", sa.String(24), nullable=True),
        sa.Column("end_reason", sa.String(32), nullable=True),
        sa.Column("end_note", sa.String(1000), nullable=True),
        _user("ended_by"),
        _ts("completion_requested_at"),
        _user("completion_requested_by"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        _check(t, "status_known", _in("status", ORDER_STATUSES)),
        _check(t, "version_positive", "version > 0"),
        _check(t, "currency_known", "currency IN ('EGP')"),
        _check(t, "snapshot_version_known", "snapshot_version = 1"),
        _check(t, "snapshot_sha256_hex", "snapshot_sha256 ~ '^[0-9a-f]{64}$'"),
        _check(t, "excluded_items_array", "jsonb_typeof(excluded_items) = 'array'"),
        _check(t, "rfq_item_count_range", "rfq_item_count BETWEEN 1 AND 50"),
        _check(
            t,
            "amounts_non_negative",
            "items_subtotal >= 0 AND charges_total >= 0 AND tax_amount >= 0 "
            "AND total >= 0",
        ),
        _check(t, "total_sum", "total = items_subtotal + charges_total + tax_amount"),
        _check(
            t,
            "tax_amount_rule",
            "tax_amount = round((items_subtotal + charges_total) "
            "* tax_rate_percent / 100, 2)",
        ),
        _check(
            t,
            "vat_rate_consistent",
            "(vat_treatment = 'no_vat' AND tax_rate_percent = 0) OR "
            "(vat_treatment = 'vat_added' AND tax_rate_percent > 0 "
            "AND tax_rate_percent <= 100)",
        ),
        _check(
            t,
            "payment_terms_known",
            _in("payment_terms", _M52.PAYMENT_TERMS),
        ),
        _check(
            t,
            "deposit_iff_deposit_balance",
            "(payment_terms = 'deposit_balance') = (deposit_percent IS NOT NULL)",
        ),
        _check(
            t,
            "net_days_iff_net_days",
            "(payment_terms = 'net_days') = (net_days IS NOT NULL)",
        ),
        _check(
            t,
            "payment_note_iff_other",
            "(payment_terms = 'other') = (payment_note IS NOT NULL)",
        ),
        _check(
            t,
            "delivery_method_known",
            _in("delivery_method", _M52.DELIVERY_METHODS),
        ),
        # INV-17: per-status fields.
        _check(
            t,
            "confirmed_at_rule",
            "(confirmed_at IS NOT NULL) = ("
            "status IN ('confirmed', 'in_progress', 'completed') "
            "OR ended_from IN ('confirmed', 'in_progress'))",
        ),
        _check(
            t,
            "started_at_rule",
            "(started_at IS NULL OR status IN ('in_progress', 'completed') "
            "OR ended_from = 'in_progress') "
            "AND (status <> 'in_progress' OR started_at IS NOT NULL) "
            "AND (ended_from IS DISTINCT FROM 'in_progress' OR started_at IS NOT NULL)",
        ),
        _check(
            t,
            "completed_at_iff_completed",
            "(status = 'completed') = (completed_at IS NOT NULL)",
        ),
        _check(
            t,
            "end_fields",
            "(status IN ('cancelled', 'declined')) = (ended_at IS NOT NULL) "
            "AND (ended_at IS NULL) = (ended_from IS NULL) "
            "AND (ended_at IS NULL) = (end_reason IS NULL)",
        ),
        _check(
            t,
            "ended_from_known",
            "ended_from IS NULL OR " + _in("ended_from", ENDED_FROM),
        ),
        _check(
            t,
            "declined_from_pending",
            "status <> 'declined' OR ended_from = 'pending_confirmation'",
        ),
        _check(
            t,
            "end_reason_known",
            "end_reason IS NULL "
            f"OR (status = 'declined' AND {_in('end_reason', DECLINE_REASONS)}) "
            f"OR (status = 'cancelled' AND {_in('end_reason', CANCEL_REASONS)})",
        ),
        _check(
            t,
            "end_note_required",
            "end_note IS NOT NULL OR NOT ("
            "end_reason = 'other' OR (status = 'cancelled' "
            "AND ended_from IN ('confirmed', 'in_progress')))",
        ),
        _check(
            t,
            "end_note_only_when_ended",
            "end_note IS NULL OR ended_at IS NOT NULL",
        ),
        _check(
            t,
            "completion_request_after_confirmation",
            "completion_requested_at IS NULL OR confirmed_at IS NOT NULL",
        ),
        _check(
            t,
            "completion_requested_by_with_time",
            "completion_requested_by IS NULL OR completion_requested_at IS NOT NULL",
        ),
        sa.ForeignKeyConstraint(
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
        sa.ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_orders_revision",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("number", name="uq_orders_number"),
        sa.UniqueConstraint("award_id", name="uq_orders_award_id"),
    )
    op.create_index(
        "ix_orders_buyer_org_created",
        t,
        ["buyer_org_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_orders_factory_org_created",
        t,
        ["factory_org_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_orders_status", t, ["status"])

    t = "order_items"
    op.create_table(
        t,
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("rfq_item_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("packaging_type_label", sa.String(80), nullable=False),
        sa.Column("product_type_label", sa.String(80), nullable=True),
        sa.Column("material_label", sa.String(80), nullable=False),
        sa.Column("printing_method_label", sa.String(80), nullable=True),
        sa.Column(
            "finish_labels",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("length_mm", sa.Integer(), nullable=True),
        sa.Column("width_mm", sa.Integer(), nullable=True),
        sa.Column("height_mm", sa.Integer(), nullable=True),
        sa.Column("colors_count", sa.SmallInteger(), nullable=True),
        sa.Column("quality_requirements", sa.String(1000), nullable=True),
        sa.Column("item_notes", sa.String(1000), nullable=True),
        sa.Column(
            "attributes",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("requested_quantity", QUANTITY, nullable=False),
        sa.Column("requested_unit", sa.String(16), nullable=False),
        sa.Column("offered_quantity", QUANTITY, nullable=False),
        sa.Column("offered_unit", sa.String(16), nullable=False),
        sa.Column("unit_price", UNIT_PRICE, nullable=False),
        sa.Column("line_total", AMOUNT, nullable=False),
        sa.Column("moq", QUANTITY, nullable=True),
        sa.Column("lead_days", sa.SmallInteger(), nullable=False),
        sa.Column("deviates", sa.Boolean(), nullable=False),
        sa.Column("deviation_note", sa.String(1000), nullable=True),
        sa.Column("line_notes", sa.String(1000), nullable=True),
        _check(t, "position_range", "position BETWEEN 1 AND 50"),
        _check(t, "attributes_array", "jsonb_typeof(attributes) = 'array'"),
        _check(t, "attributes_size", "octet_length(attributes::text) <= 8192"),
        _check(t, "requested_unit_known", _in("requested_unit", UNITS)),
        _check(t, "offered_unit_known", _in("offered_unit", UNITS)),
        _check(
            t, "quantities_positive", "requested_quantity > 0 AND offered_quantity > 0"
        ),
        _check(t, "unit_price_non_negative", "unit_price >= 0"),
        _check(
            t,
            "line_total_rule",
            "line_total = round(offered_quantity * unit_price, 2)",
        ),
        _check(t, "deviation_note_iff", "deviates = (deviation_note IS NOT NULL)"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_items_order",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("order_id", "position", name=op.f("pk_order_items")),
        sa.UniqueConstraint("order_id", "rfq_item_id", name="uq_order_items_rfq_item"),
    )

    t = "order_charges"
    op.create_table(
        t,
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("description", sa.String(200), nullable=True),
        sa.Column("amount", AMOUNT, nullable=False),
        _check(t, "position_range", "position BETWEEN 1 AND 10"),
        _check(t, "kind_known", _in("kind", _M52.CHARGE_KINDS)),
        _check(t, "amount_non_negative", "amount >= 0"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_charges_order",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("order_id", "position", name=op.f("pk_order_charges")),
    )

    t = "order_documents"
    op.create_table(
        t,
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("owner_org_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        _check(t, "source_known", _in("source", DOCUMENT_SOURCES)),
        _check(t, "position_range", "position BETWEEN 1 AND 20"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_documents_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "owner_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_order_documents_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("order_id", "file_id", name=op.f("pk_order_documents")),
        sa.UniqueConstraint(
            "order_id", "position", name="uq_order_documents_order_position"
        ),
    )
    op.create_index("ix_order_documents_file_id", t, ["file_id"])

    t = "order_events"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.SmallInteger(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("from_status", sa.String(24), nullable=True),
        sa.Column("to_status", sa.String(24), nullable=False),
        # No foreign keys: the history outlives the users it names (as
        # audit_events), so no ON DELETE action ever updates a row.
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_org_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        _check(t, "seq_positive", "seq >= 1"),
        _check(t, "kind_known", _in("kind", EVENT_KINDS)),
        _check(
            t,
            "statuses_known",
            f"(from_status IS NULL OR {_in('from_status', ORDER_STATUSES)}) "
            f"AND {_in('to_status', ORDER_STATUSES)}",
        ),
        _check(
            t,
            "completion_keeps_status",
            "kind = 'transition' OR from_status = to_status",
        ),
        _check(
            t,
            "creation_first",
            "(seq = 1) = (from_status IS NULL) "
            "AND (seq <> 1 OR to_status = 'pending_confirmation')",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_events_order",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_events")),
        sa.UniqueConstraint("order_id", "seq", name="uq_order_events_order_seq"),
    )

    for statement in _M51.statements(TRIGGER_SQL):
        op.execute(statement)
    for table in CHILD_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION order_children_immutable()"
        )
    op.execute(
        "CREATE TRIGGER order_events_no_update_delete BEFORE UPDATE OR DELETE "
        "ON order_events FOR EACH ROW EXECUTE FUNCTION order_events_append_only()"
    )
    op.execute(
        "CREATE TRIGGER order_events_no_truncate BEFORE TRUNCATE ON order_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION order_events_append_only()"
    )

    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        blocked = (
            op.get_bind()
            .execute(text("SELECT EXISTS (SELECT 1 FROM rfq_awards)"))
            .scalar()
        )
        if blocked:
            raise MigrationBlockedError("awards exist; restore from backup instead")
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    op.execute("DROP TRIGGER IF EXISTS order_events_no_truncate ON order_events")
    op.execute("DROP TRIGGER IF EXISTS order_events_no_update_delete ON order_events")
    for table in CHILD_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table}")
    op.execute("DROP TRIGGER IF EXISTS orders_agreed_immutable ON orders")
    op.execute("DROP TRIGGER IF EXISTS rfq_award_status ON rfq_awards")
    op.execute("DROP TRIGGER IF EXISTS rfq_award_checks ON rfq_awards")
    op.drop_table("order_events")
    op.drop_table("order_documents")
    op.drop_table("order_charges")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_constraint("fk_rfqs_active_award", "rfqs", type_="foreignkey")
    op.drop_constraint(op.f("ck_rfqs_awarded_iff_pointer"), "rfqs", type_="check")
    op.drop_column("rfqs", "active_award_flag")
    op.drop_column("rfqs", "active_award_id")
    op.drop_table("rfq_awards")
    for fn in (
        "order_events_append_only",
        "order_children_immutable",
        "orders_agreed_immutable",
        "rfq_award_status",
        "rfq_award_checks",
    ):
        op.execute(text(f"DROP FUNCTION IF EXISTS {fn}()"))
