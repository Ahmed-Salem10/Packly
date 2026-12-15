"""Phase 5, Step 5.2 (M5.2): invitations and quotations.

Data model section 2.2:
- ``files.purpose`` accepts ``quotation``.
- ``factories.rfq_listing`` (default false) and ``rfq_listing_changed_at``
  (PD5-02, PD5-40).
- ``rfq_invitations`` (typed factory reference, INV-05; one active invitation
  per RFQ and factory, INV-04), ``quotations`` (one per invitation, INV-06),
  ``quotation_revisions`` (at most one draft and one submitted, INV-07),
  ``quotation_items``, ``quotation_charges``, ``quotation_attachments``.
- Triggers: ``quotation_revision_immutable`` (INV-08: a sent revision only
  becomes superseded), ``quotation_children_immutable`` (children of a sent
  revision never change; a parent that is no longer visible, as during a
  draft's cascade, is allowed) and ``quotation_revision_submit`` (INV-09,
  INV-11, INV-21: the submission time is the database clock, before the
  deadline of a published RFQ, with consistent sums, at least one line,
  deviations flagged and no shipping on ex works).
- The M5.2 audit actions.

Forward-only once used: the downgrade refuses while any invitation,
``quotation`` file or listed factory exists; otherwise it drops in reverse.

Revision ID: f2a6c8e4b1d7
Revises: e7b3d9f1a2c5
Create Date: 2026-12-09
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "f2a6c8e4b1d7"
down_revision: str | Sequence[str] | None = "e7b3d9f1a2c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_quotations")
_M51 = _load("e7b3d9f1a2c5_rfqs.py", "_m51_for_quotations")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M51.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "factory.rfq_listing_changed": ("listed",),
    "rfq.invitation_created": (),
    "rfq.invitation_accepted": (),
    "rfq.invitation_declined": ("reason",),
    "rfq.invitation_revoked": ("reason",),
    "rfq.attachment_viewed": (),
    "quotation.submitted": ("revision_no",),
    "quotation.withdrawn": ("reason",),
}

PREVIOUS_PURPOSES = _M51.PURPOSES
PURPOSES = (*PREVIOUS_PURPOSES, "quotation")
UNITS = _M51.UNITS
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


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose invitation or quotation data."""


_in = _M51._in
_ts = _M51._ts
_user = _M51._user


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


AMOUNT = sa.Numeric(14, 2)

TRIGGER_SQL = """
CREATE FUNCTION quotation_revision_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'draft' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE'
       AND OLD.status = 'submitted' AND NEW.status = 'superseded'
       AND NEW.superseded_at IS NOT NULL
       AND (to_jsonb(NEW) - 'status' - 'superseded_at' - 'updated_at')
           = (to_jsonb(OLD) - 'status' - 'superseded_at' - 'updated_at') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'quotation_revisions: revision % is % and cannot change',
        OLD.id, OLD.status USING ERRCODE = 'check_violation';
END $$;

CREATE TRIGGER quotation_revision_immutable BEFORE UPDATE OR DELETE
    ON quotation_revisions FOR EACH ROW
    EXECUTE FUNCTION quotation_revision_immutable();

CREATE FUNCTION quotation_children_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    s text;
    r uuid;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        r := OLD.revision_id;
        SELECT status INTO s FROM quotation_revisions WHERE id = r FOR SHARE;
        IF FOUND AND s <> 'draft' THEN
            RAISE EXCEPTION 'quotations: revision % is % and cannot change', r, s
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        r := NEW.revision_id;
        SELECT status INTO s FROM quotation_revisions WHERE id = r FOR SHARE;
        IF FOUND AND s <> 'draft' THEN
            RAISE EXCEPTION 'quotations: revision % is % and cannot change', r, s
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION quotation_revision_submit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    rfq_status text;
    deadline timestamptz;
    lines integer;
    line_sum numeric;
    charge_sum numeric;
BEGIN
    NEW.submitted_at := clock_timestamp();
    SELECT status, quote_deadline INTO rfq_status, deadline
        FROM rfqs WHERE id = NEW.rfq_id;
    IF rfq_status IS DISTINCT FROM 'published' OR NEW.submitted_at >= deadline THEN
        RAISE EXCEPTION 'quotation_revisions: RFQ % is not open for quotations',
            NEW.rfq_id USING ERRCODE = 'check_violation';
    END IF;
    SELECT count(*), coalesce(sum(line_total), 0) INTO lines, line_sum
        FROM quotation_items WHERE revision_id = NEW.id;
    IF lines = 0 THEN
        RAISE EXCEPTION 'quotation_revisions: revision % has no line', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT coalesce(sum(amount), 0) INTO charge_sum
        FROM quotation_charges WHERE revision_id = NEW.id;
    IF NEW.items_subtotal <> line_sum OR NEW.charges_total <> charge_sum THEN
        RAISE EXCEPTION 'quotation_revisions: revision % sums do not match', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM quotation_items q JOIN rfq_items i ON i.id = q.rfq_item_id
        WHERE q.revision_id = NEW.id AND NOT q.deviates
          AND (q.offered_quantity <> i.quantity OR q.unit <> i.unit)
    ) THEN
        RAISE EXCEPTION 'quotation_revisions: revision % has unflagged deviations',
            NEW.id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.delivery_method = 'ex_works' AND EXISTS (
        SELECT 1 FROM quotation_charges
        WHERE revision_id = NEW.id AND kind = 'shipping'
    ) THEN
        RAISE EXCEPTION 'quotation_revisions: revision % has a shipping charge '
            'on ex works', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER quotation_revision_submit BEFORE UPDATE OF status
    ON quotation_revisions FOR EACH ROW
    WHEN (OLD.status = 'draft' AND NEW.status = 'submitted')
    EXECUTE FUNCTION quotation_revision_submit();
"""

CHILD_TABLES = ("quotation_items", "quotation_charges", "quotation_attachments")

DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM rfq_invitations)
       OR EXISTS (SELECT 1 FROM files WHERE purpose = 'quotation')
       OR EXISTS (SELECT 1 FROM factories WHERE rfq_listing) THEN
        RAISE EXCEPTION 'f2a6c8e4b1d7 downgrade refused: invitations, quotation '
            'files or listed factories exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    _M51._purposes(PURPOSES)
    op.add_column(
        "factories",
        sa.Column(
            "rfq_listing", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column("factories", _ts("rfq_listing_changed_at"))

    t = "rfq_invitations"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "factory_org_type",
            sa.String(16),
            server_default=sa.text("'factory'"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(16), server_default=sa.text("'pending'"), nullable=False
        ),
        _user("invited_by"),
        _ts("invited_at", nullable=False),
        _ts("viewed_at"),
        _ts("responded_at"),
        _user("responded_by"),
        _ts("revoked_at"),
        _user("revoked_by"),
        _ts("not_selected_at"),
        sa.Column("decline_reason", sa.String(32), nullable=True),
        sa.Column("decline_note", sa.String(500), nullable=True),
        sa.Column("revoke_reason", sa.String(32), nullable=True),
        sa.Column("revoke_note", sa.String(500), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _check(t, "factory_org_type_fixed", "factory_org_type = 'factory'"),
        _check(t, "status_known", _in("status", INVITATION_STATUSES)),
        _check(t, "distinct_parties", "buyer_org_id <> factory_org_id"),
        _check(t, "version_positive", "version > 0"),
        _check(
            t,
            "responded_when_answered",
            "status NOT IN ('accepted', 'declined') OR responded_at IS NOT NULL",
        ),
        _check(t, "pending_unanswered", "status <> 'pending' OR responded_at IS NULL"),
        _check(t, "revoked_fields", "(status = 'revoked') = (revoked_at IS NOT NULL)"),
        _check(
            t,
            "decline_reason_known",
            "decline_reason IS NULL OR " + _in("decline_reason", DECLINE_REASONS),
        ),
        _check(
            t,
            "decline_reason_iff_declined",
            "(status = 'declined') = (decline_reason IS NOT NULL)",
        ),
        _check(
            t,
            "decline_note_for_other",
            "decline_reason IS DISTINCT FROM 'other' OR decline_note IS NOT NULL",
        ),
        _check(
            t,
            "revoke_reason_known",
            "revoke_reason IS NULL OR " + _in("revoke_reason", REVOKE_REASONS),
        ),
        _check(
            t,
            "revoke_reason_iff_revoked",
            "(status = 'revoked') = (revoke_reason IS NOT NULL)",
        ),
        _check(
            t,
            "revoke_note_for_other",
            "revoke_reason IS DISTINCT FROM 'other' OR revoke_note IS NOT NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_invitations_rfq",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["factory_org_id", "factory_org_type"],
            ["organizations.id", "organizations.type"],
            name="fk_rfq_invitations_factory_org",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rfq_invitations")),
        sa.UniqueConstraint(
            "id", "rfq_id", "factory_org_id", name="uq_rfq_invitations_id_rfq_factory"
        ),
    )
    op.create_index(
        "uq_rfq_invitations_active",
        t,
        ["rfq_id", "factory_org_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'accepted')"),
    )
    op.create_index(
        "ix_rfq_invitations_factory_invited",
        t,
        ["factory_org_id", sa.text("invited_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_rfq_invitations_rfq_status", t, ["rfq_id", "status"])

    t = "quotations"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("invitation_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(16), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("current_revision_id", sa.Uuid(), nullable=True),
        _ts("withdrawn_at"),
        _user("withdrawn_by"),
        sa.Column("withdraw_reason", sa.String(32), nullable=True),
        sa.Column("withdraw_note", sa.String(500), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _check(t, "status_known", _in("status", QUOTATION_STATUSES)),
        _check(t, "version_positive", "version > 0"),
        _check(
            t,
            "sent_has_revision",
            "status = 'draft' OR current_revision_id IS NOT NULL",
        ),
        _check(
            t,
            "draft_has_no_revision",
            "status <> 'draft' OR current_revision_id IS NULL",
        ),
        _check(
            t,
            "withdraw_reason_known",
            "withdraw_reason IS NULL OR " + _in("withdraw_reason", WITHDRAW_REASONS),
        ),
        _check(
            t,
            "withdraw_reason_iff_withdrawn",
            "(status = 'withdrawn') = (withdraw_reason IS NOT NULL)",
        ),
        _check(
            t,
            "withdrawn_at_iff_withdrawn",
            "(status = 'withdrawn') = (withdrawn_at IS NOT NULL)",
        ),
        _check(
            t,
            "withdraw_note_for_other",
            "withdraw_reason IS DISTINCT FROM 'other' OR withdraw_note IS NOT NULL",
        ),
        sa.ForeignKeyConstraint(
            ["invitation_id", "rfq_id", "factory_org_id"],
            [
                "rfq_invitations.id",
                "rfq_invitations.rfq_id",
                "rfq_invitations.factory_org_id",
            ],
            name="fk_quotations_invitation",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_quotations_rfq",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotations")),
        sa.UniqueConstraint("invitation_id", name="uq_quotations_invitation_id"),
        sa.UniqueConstraint(
            "id", "rfq_id", "factory_org_id", name="uq_quotations_id_rfq_factory"
        ),
    )
    op.create_index("ix_quotations_rfq_status", t, ["rfq_id", "status"])

    t = "quotation_revisions"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column("revision_no", sa.SmallInteger(), nullable=False),
        sa.Column(
            "status", sa.String(16), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("payment_terms", sa.String(16), nullable=False),
        sa.Column("deposit_percent", sa.Numeric(5, 2), nullable=True),
        sa.Column("net_days", sa.SmallInteger(), nullable=True),
        sa.Column("payment_note", sa.String(500), nullable=True),
        sa.Column("delivery_method", sa.String(16), nullable=False),
        sa.Column("delivery_days", sa.SmallInteger(), nullable=False),
        sa.Column("vat_treatment", sa.String(16), nullable=False),
        sa.Column("tax_rate_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("items_subtotal", AMOUNT, nullable=False),
        sa.Column("charges_total", AMOUNT, nullable=False),
        sa.Column("tax_amount", AMOUNT, nullable=False),
        sa.Column("total", AMOUNT, nullable=False),
        sa.Column(
            "commercial_notes",
            sa.String(2000),
            server_default=sa.text("''"),
            nullable=False,
        ),
        _ts("submitted_at"),
        _user("submitted_by"),
        _ts("superseded_at"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _check(t, "revision_no_positive", "revision_no >= 1"),
        _check(t, "status_known", _in("status", REVISION_STATUSES)),
        _check(t, "payment_terms_known", _in("payment_terms", PAYMENT_TERMS)),
        _check(
            t,
            "deposit_iff_deposit_balance",
            "(payment_terms = 'deposit_balance') = (deposit_percent IS NOT NULL)",
        ),
        _check(
            t,
            "deposit_range",
            "deposit_percent IS NULL OR deposit_percent BETWEEN 1 AND 99",
        ),
        _check(
            t,
            "net_days_iff_net_days",
            "(payment_terms = 'net_days') = (net_days IS NOT NULL)",
        ),
        _check(t, "net_days_range", "net_days IS NULL OR net_days BETWEEN 1 AND 180"),
        _check(
            t,
            "payment_note_iff_other",
            "(payment_terms = 'other') = (payment_note IS NOT NULL)",
        ),
        _check(t, "delivery_method_known", _in("delivery_method", DELIVERY_METHODS)),
        _check(t, "delivery_days_range", "delivery_days BETWEEN 0 AND 365"),
        _check(t, "vat_known", _in("vat_treatment", VAT_TREATMENTS)),
        _check(t, "tax_rate_range", "tax_rate_percent BETWEEN 0 AND 100"),
        _check(
            t,
            "vat_rate_consistent",
            "(vat_treatment = 'no_vat' AND tax_rate_percent = 0) OR "
            "(vat_treatment = 'vat_added' AND tax_rate_percent > 0)",
        ),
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
            t, "submitted_at_iff_sent", "(status = 'draft') = (submitted_at IS NULL)"
        ),
        _check(
            t,
            "superseded_at_iff_superseded",
            "(status = 'superseded') = (superseded_at IS NOT NULL)",
        ),
        sa.ForeignKeyConstraint(
            ["quotation_id", "rfq_id", "factory_org_id"],
            ["quotations.id", "quotations.rfq_id", "quotations.factory_org_id"],
            name="fk_quotation_revisions_quotation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_id", "currency"],
            ["rfqs.id", "rfqs.currency"],
            name="fk_quotation_revisions_currency",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotation_revisions")),
        sa.UniqueConstraint(
            "quotation_id", "revision_no", name="uq_quotation_revisions_number"
        ),
        sa.UniqueConstraint(
            "id", "quotation_id", name="uq_quotation_revisions_id_quotation_id"
        ),
        sa.UniqueConstraint("id", "rfq_id", name="uq_quotation_revisions_id_rfq_id"),
        sa.UniqueConstraint(
            "id",
            "rfq_id",
            "factory_org_id",
            name="uq_quotation_revisions_id_rfq_factory",
        ),
    )
    op.create_index(
        "uq_quotation_revisions_one_draft",
        t,
        ["quotation_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )
    op.create_index(
        "uq_quotation_revisions_one_submitted",
        t,
        ["quotation_id"],
        unique=True,
        postgresql_where=sa.text("status = 'submitted'"),
    )
    op.create_foreign_key(
        "fk_quotations_current_revision",
        "quotations",
        "quotation_revisions",
        ["current_revision_id", "id"],
        ["id", "quotation_id"],
    )

    t = "quotation_items"
    op.create_table(
        t,
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_item_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("offered_quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("unit_price", sa.Numeric(14, 4), nullable=False),
        sa.Column("line_total", AMOUNT, nullable=False),
        sa.Column("moq", sa.Numeric(14, 3), nullable=True),
        sa.Column("lead_days", sa.SmallInteger(), nullable=False),
        sa.Column("deviates", sa.Boolean(), nullable=False),
        sa.Column("deviation_note", sa.String(1000), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        _check(t, "quantity_positive", "offered_quantity > 0"),
        _check(t, "unit_known", _in("unit", UNITS)),
        _check(t, "unit_price_non_negative", "unit_price >= 0"),
        _check(
            t, "line_total_rule", "line_total = round(offered_quantity * unit_price, 2)"
        ),
        _check(t, "moq_positive", "moq IS NULL OR moq > 0"),
        _check(t, "quantity_covers_moq", "moq IS NULL OR offered_quantity >= moq"),
        _check(t, "lead_days_range", "lead_days BETWEEN 1 AND 365"),
        _check(t, "deviation_note_iff", "deviates = (deviation_note IS NOT NULL)"),
        sa.ForeignKeyConstraint(
            ["revision_id", "rfq_id"],
            ["quotation_revisions.id", "quotation_revisions.rfq_id"],
            name="fk_quotation_items_revision",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_item_id", "rfq_id"],
            ["rfq_items.id", "rfq_items.rfq_id"],
            name="fk_quotation_items_rfq_item",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "revision_id", "rfq_item_id", name=op.f("pk_quotation_items")
        ),
    )
    op.create_index("ix_quotation_items_rfq_item_id", t, ["rfq_item_id"])

    t = "quotation_charges"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("description", sa.String(200), nullable=True),
        sa.Column("amount", AMOUNT, nullable=False),
        _check(t, "position_range", "position BETWEEN 1 AND 10"),
        _check(t, "kind_known", _in("kind", CHARGE_KINDS)),
        _check(
            t, "description_iff_other", "(kind = 'other') = (description IS NOT NULL)"
        ),
        _check(t, "amount_non_negative", "amount >= 0"),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["quotation_revisions.id"],
            name=op.f("fk_quotation_charges_revision_id_quotation_revisions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotation_charges")),
        sa.UniqueConstraint(
            "revision_id", "position", name="uq_quotation_charges_revision_position"
        ),
    )

    t = "quotation_attachments"
    op.create_table(
        t,
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("factory_org_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        _check(t, "position_range", "position BETWEEN 1 AND 10"),
        sa.ForeignKeyConstraint(
            ["revision_id", "rfq_id", "factory_org_id"],
            [
                "quotation_revisions.id",
                "quotation_revisions.rfq_id",
                "quotation_revisions.factory_org_id",
            ],
            name="fk_quotation_attachments_revision",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "factory_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_quotation_attachments_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "revision_id", "file_id", name=op.f("pk_quotation_attachments")
        ),
        sa.UniqueConstraint(
            "revision_id",
            "position",
            name="uq_quotation_attachments_revision_position",
        ),
    )
    op.create_index("ix_quotation_attachments_file_id", t, ["file_id"])

    for statement in _M51.statements(TRIGGER_SQL):
        op.execute(statement)
    for table in CHILD_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE INSERT OR UPDATE OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION quotation_children_immutable()"
        )

    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        blocked = (
            op.get_bind()
            .execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM rfq_invitations)"
                    " OR EXISTS (SELECT 1 FROM files WHERE purpose = 'quotation')"
                    " OR EXISTS (SELECT 1 FROM factories WHERE rfq_listing)"
                )
            )
            .scalar()
        )
        if blocked:
            raise MigrationBlockedError(
                "invitations, quotation files or listed factories exist; "
                "restore from backup instead"
            )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    for table in CHILD_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table}")
    op.execute(
        "DROP TRIGGER IF EXISTS quotation_revision_submit ON quotation_revisions"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS quotation_revision_immutable ON quotation_revisions"
    )
    op.drop_table("quotation_attachments")
    op.drop_table("quotation_charges")
    op.drop_table("quotation_items")
    op.drop_constraint(
        "fk_quotations_current_revision", "quotations", type_="foreignkey"
    )
    op.drop_table("quotation_revisions")
    op.drop_table("quotations")
    op.drop_table("rfq_invitations")
    op.execute(text("DROP FUNCTION IF EXISTS quotation_revision_submit()"))
    op.execute(text("DROP FUNCTION IF EXISTS quotation_children_immutable()"))
    op.execute(text("DROP FUNCTION IF EXISTS quotation_revision_immutable()"))
    op.drop_column("factories", "rfq_listing_changed_at")
    op.drop_column("factories", "rfq_listing")
    _M51._purposes(PREVIOUS_PURPOSES)
