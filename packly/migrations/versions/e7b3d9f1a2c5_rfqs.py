"""Phase 5, Step 5.1 (M5.1): RFQs.

Data model section 2.1:
- ``organizations UNIQUE (id, type)``: target of the typed references that
  prove an RFQ's side is a buyer organization (INV-05).
- ``files.purpose`` accepts ``rfq``.
- ``rfqs``, ``rfq_items``, ``rfq_item_finishes``, ``rfq_item_attributes``,
  ``rfq_attachments`` with tenant-carrying composite foreign keys (INV-02,
  INV-18) and the lifecycle CHECKs (INV-01).
- Triggers (INV-03): ``rfqs_freeze`` (a published RFQ keeps its
  specification; its deadline may only grow; a cancelled RFQ never changes;
  never back to draft), ``rfq_children_freeze`` (children of a non-draft
  RFQ never change; a parent that is no longer visible, as during the
  cascade of a draft deletion, is allowed: PD5-49) and
  ``rfqs_delete_draft_only``.
- The M5.1 audit actions.

Forward-only once used: the downgrade refuses while any RFQ, ``rfq`` file or
RFQ audit event exists; otherwise everything is dropped in reverse.

Revision ID: e7b3d9f1a2c5
Revises: d5e1a7c3f9b4
Create Date: 2026-12-09
"""

import importlib.util
import re
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "e7b3d9f1a2c5"
down_revision: str | Sequence[str] | None = "d5e1a7c3f9b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_rfqs")
_M4 = _load("d5e1a7c3f9b4_verification.py", "_m4_for_rfqs")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M4.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "rfq.created": (),
    "rfq.published": (),
    "rfq.deadline_extended": (),
    "rfq.closed": ("reason",),
    "rfq.cancelled": ("reason",),
}

PREVIOUS_PURPOSES = ("general", "gallery", "verification")
PURPOSES = (*PREVIOUS_PURPOSES, "rfq")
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


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose RFQ data."""


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _purposes(values: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_files_purpose_known"), "files", type_="check")
    op.create_check_constraint(
        op.f("ck_files_purpose_known"), "files", _in("purpose", values)
    )


def _vocab_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [f"{column}_id", f"{column}_list"],
        ["vocabulary_values.id", "vocabulary_values.list"],
        name=f"fk_{table}_{column}",
        ondelete="RESTRICT",
    )


def _list_column(column: str, value: str) -> sa.Column:
    return sa.Column(
        f"{column}_list",
        sa.String(20),
        server_default=sa.text(f"'{value}'"),
        nullable=False,
    )


def _ts(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


FREEZE_SQL = """
CREATE FUNCTION rfqs_freeze() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'cancelled' THEN
        RAISE EXCEPTION 'rfqs: RFQ % is cancelled and cannot change', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.status = 'draft'
        OR NEW.number IS DISTINCT FROM OLD.number
        OR NEW.buyer_org_id IS DISTINCT FROM OLD.buyer_org_id
        OR NEW.buyer_org_type IS DISTINCT FROM OLD.buyer_org_type
        OR NEW.title IS DISTINCT FROM OLD.title
        OR NEW.description IS DISTINCT FROM OLD.description
        OR NEW.packaging_type_id IS DISTINCT FROM OLD.packaging_type_id
        OR NEW.packaging_type_list IS DISTINCT FROM OLD.packaging_type_list
        OR NEW.delivery_governorate_id IS DISTINCT FROM OLD.delivery_governorate_id
        OR NEW.delivery_governorate_list IS DISTINCT FROM OLD.delivery_governorate_list
        OR NEW.delivery_address IS DISTINCT FROM OLD.delivery_address
        OR NEW.target_delivery_date IS DISTINCT FROM OLD.target_delivery_date
        OR NEW.currency IS DISTINCT FROM OLD.currency
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR NEW.published_at IS DISTINCT FROM OLD.published_at
        OR NEW.quote_deadline IS NULL
        OR NEW.quote_deadline < OLD.quote_deadline
    ) THEN
        RAISE EXCEPTION 'rfqs: RFQ % is published; its specification is frozen', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER rfqs_freeze BEFORE UPDATE ON rfqs
    FOR EACH ROW EXECUTE FUNCTION rfqs_freeze();

CREATE FUNCTION rfqs_delete_draft_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status <> 'draft' THEN
        RAISE EXCEPTION 'rfqs: only a draft can be deleted (RFQ % is %)',
            OLD.id, OLD.status USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
END $$;

CREATE TRIGGER rfqs_delete_draft_only BEFORE DELETE ON rfqs
    FOR EACH ROW EXECUTE FUNCTION rfqs_delete_draft_only();

-- A parent that is not visible is allowed: during the cascade of a draft
-- deletion the child trigger runs after the parent row is gone (PD5-49);
-- the foreign keys make a missing parent impossible otherwise.
CREATE FUNCTION rfq_child_check(p_rfq uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    s text;
BEGIN
    IF p_rfq IS NULL THEN
        RETURN;
    END IF;
    SELECT status INTO s FROM rfqs WHERE id = p_rfq FOR SHARE;
    IF FOUND AND s <> 'draft' THEN
        RAISE EXCEPTION 'rfqs: RFQ % is not a draft; its specification is frozen',
            p_rfq USING ERRCODE = 'check_violation';
    END IF;
END $$;

CREATE FUNCTION rfq_children_freeze() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r uuid;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        IF TG_TABLE_NAME IN ('rfq_items', 'rfq_attachments') THEN
            r := OLD.rfq_id;
        ELSE
            SELECT rfq_id INTO r FROM rfq_items WHERE id = OLD.item_id;
        END IF;
        PERFORM rfq_child_check(r);
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        IF TG_TABLE_NAME IN ('rfq_items', 'rfq_attachments') THEN
            r := NEW.rfq_id;
        ELSE
            SELECT rfq_id INTO r FROM rfq_items WHERE id = NEW.item_id;
        END IF;
        PERFORM rfq_child_check(r);
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;
"""


def statements(sql: str) -> list[str]:
    """One statement per call (asyncpg refuses several in one): split before
    every top-level CREATE."""
    parts = re.split(r"\n(?=CREATE )", sql.strip())
    return [p for p in (part.strip() for part in parts) if p]


CHILD_TABLES = (
    "rfq_items",
    "rfq_item_finishes",
    "rfq_item_attributes",
    "rfq_attachments",
)

DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM rfqs)
       OR EXISTS (SELECT 1 FROM files WHERE purpose = 'rfq')
       OR EXISTS (SELECT 1 FROM audit_events WHERE action LIKE 'rfq.%') THEN
        RAISE EXCEPTION 'e7b3d9f1a2c5 downgrade refused: RFQs, rfq files or RFQ '
            'audit events exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_organizations_id_type", "organizations", ["id", "type"]
    )
    _purposes(PURPOSES)

    op.create_table(
        "rfqs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "buyer_org_type",
            sa.String(16),
            server_default=sa.text("'buyer'"),
            nullable=False,
        ),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column(
            "description",
            sa.String(4000),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("packaging_type_id", sa.Uuid(), nullable=True),
        _list_column("packaging_type", "packaging_type"),
        sa.Column("delivery_governorate_id", sa.Uuid(), nullable=True),
        _list_column("delivery_governorate", "governorate"),
        sa.Column("delivery_address", sa.String(200), nullable=True),
        sa.Column("target_delivery_date", sa.Date(), nullable=True),
        _ts("quote_deadline"),
        sa.Column(
            "currency", sa.CHAR(3), server_default=sa.text("'EGP'"), nullable=False
        ),
        sa.Column(
            "status", sa.String(16), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _user("created_by"),
        _user("published_by"),
        _user("closed_by"),
        _user("cancelled_by"),
        _ts("published_at"),
        _ts("closed_at"),
        _ts("cancelled_at"),
        _ts("awarded_at"),
        sa.Column("close_reason", sa.String(16), nullable=True),
        sa.Column("cancel_reason", sa.String(32), nullable=True),
        sa.Column("cancel_note", sa.String(500), nullable=True),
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
        sa.CheckConstraint("buyer_org_type = 'buyer'", name="buyer_org_type_fixed"),
        sa.CheckConstraint(
            "packaging_type_list = 'packaging_type'", name="packaging_type_list_fixed"
        ),
        sa.CheckConstraint(
            "delivery_governorate_list = 'governorate'",
            name="delivery_governorate_list_fixed",
        ),
        sa.CheckConstraint(
            "char_length(btrim(title)) BETWEEN 3 AND 150", name="title_length"
        ),
        sa.CheckConstraint("currency IN ('EGP')", name="currency_known"),
        sa.CheckConstraint(_in("status", RFQ_STATUSES), name="status_known"),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint(
            "close_reason IS NULL OR " + _in("close_reason", CLOSE_REASONS),
            name="close_reason_known",
        ),
        sa.CheckConstraint(
            "cancel_reason IS NULL OR " + _in("cancel_reason", CANCEL_REASONS),
            name="cancel_reason_known",
        ),
        sa.CheckConstraint(
            "status = 'draft' OR (published_at IS NOT NULL AND packaging_type_id "
            "IS NOT NULL AND delivery_governorate_id IS NOT NULL AND "
            "target_delivery_date IS NOT NULL AND quote_deadline IS NOT NULL)",
            name="published_complete",
        ),
        sa.CheckConstraint(
            "status <> 'draft' OR published_at IS NULL", name="draft_unpublished"
        ),
        sa.CheckConstraint(
            "published_at IS NULL OR quote_deadline > published_at",
            name="deadline_after_publish",
        ),
        sa.CheckConstraint(
            "(closed_at IS NULL) = (close_reason IS NULL)", name="close_fields"
        ),
        sa.CheckConstraint(
            "status NOT IN ('closed', 'awarded') OR closed_at IS NOT NULL",
            name="closed_has_closed_at",
        ),
        sa.CheckConstraint(
            "close_reason IS DISTINCT FROM 'deadline' OR closed_at = quote_deadline",
            name="deadline_close_at_deadline",
        ),
        sa.CheckConstraint(
            "(status = 'cancelled') = "
            "(cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)",
            name="cancel_fields",
        ),
        sa.CheckConstraint(
            "cancel_reason IS DISTINCT FROM 'other' OR cancel_note IS NOT NULL",
            name="cancel_note_for_other",
        ),
        sa.ForeignKeyConstraint(
            ["buyer_org_id", "buyer_org_type"],
            ["organizations.id", "organizations.type"],
            name="fk_rfqs_buyer_org",
            ondelete="RESTRICT",
        ),
        _vocab_fk("rfqs", "packaging_type"),
        _vocab_fk("rfqs", "delivery_governorate"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rfqs")),
        sa.UniqueConstraint("number", name="uq_rfqs_number"),
        sa.UniqueConstraint("id", "buyer_org_id", name="uq_rfqs_id_buyer_org_id"),
        sa.UniqueConstraint("id", "currency", name="uq_rfqs_id_currency"),
    )
    op.create_index(
        "ix_rfqs_buyer_created",
        "rfqs",
        ["buyer_org_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_rfqs_buyer_status", "rfqs", ["buyer_org_id", "status"])
    op.create_index(
        "ix_rfqs_published_deadline",
        "rfqs",
        ["quote_deadline"],
        postgresql_where=sa.text("status = 'published'"),
    )

    op.create_table(
        "rfq_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("packaging_type_id", sa.Uuid(), nullable=False),
        _list_column("packaging_type", "packaging_type"),
        sa.Column("product_type_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("length_mm", sa.Integer(), nullable=True),
        sa.Column("width_mm", sa.Integer(), nullable=True),
        sa.Column("height_mm", sa.Integer(), nullable=True),
        sa.Column("material_id", sa.Uuid(), nullable=False),
        _list_column("material", "material"),
        sa.Column("printing_method_id", sa.Uuid(), nullable=True),
        _list_column("printing_method", "printing_method"),
        sa.Column("colors_count", sa.SmallInteger(), nullable=True),
        sa.Column("quality_requirements", sa.String(1000), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.CheckConstraint("position BETWEEN 1 AND 50", name="position_range"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="name_present"),
        sa.CheckConstraint(
            "packaging_type_list = 'packaging_type'", name="packaging_type_list_fixed"
        ),
        sa.CheckConstraint("material_list = 'material'", name="material_list_fixed"),
        sa.CheckConstraint(
            "printing_method_list = 'printing_method'",
            name="printing_method_list_fixed",
        ),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(_in("unit", UNITS), name="unit_known"),
        sa.CheckConstraint(
            "length_mm IS NULL OR length_mm BETWEEN 1 AND 100000", name="length_range"
        ),
        sa.CheckConstraint(
            "width_mm IS NULL OR width_mm BETWEEN 1 AND 100000", name="width_range"
        ),
        sa.CheckConstraint(
            "height_mm IS NULL OR height_mm BETWEEN 1 AND 100000", name="height_range"
        ),
        sa.CheckConstraint(
            "colors_count IS NULL OR colors_count BETWEEN 0 AND 12",
            name="colors_count_range",
        ),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_items_rfq",
            ondelete="CASCADE",
        ),
        _vocab_fk("rfq_items", "packaging_type"),
        sa.ForeignKeyConstraint(
            ["product_type_id", "packaging_type_id"],
            ["vocabulary_values.id", "vocabulary_values.parent_id"],
            name="fk_rfq_items_product_type",
            ondelete="RESTRICT",
        ),
        _vocab_fk("rfq_items", "material"),
        _vocab_fk("rfq_items", "printing_method"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rfq_items")),
        sa.UniqueConstraint("rfq_id", "position", name="uq_rfq_items_rfq_id_position"),
        sa.UniqueConstraint("id", "rfq_id", name="uq_rfq_items_id_rfq_id"),
    )

    op.create_table(
        "rfq_item_finishes",
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("finish_id", sa.Uuid(), nullable=False),
        _list_column("finish", "finish"),
        sa.CheckConstraint("finish_list = 'finish'", name="finish_list_fixed"),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["rfq_items.id"],
            name=op.f("fk_rfq_item_finishes_item_id_rfq_items"),
            ondelete="CASCADE",
        ),
        _vocab_fk("rfq_item_finishes", "finish"),
        sa.PrimaryKeyConstraint(
            "item_id", "finish_id", name=op.f("pk_rfq_item_finishes")
        ),
    )
    op.create_index(
        "ix_rfq_item_finishes_finish_id", "rfq_item_finishes", ["finish_id"]
    )

    op.create_table(
        "rfq_item_attributes",
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("value", sa.String(200), nullable=False),
        sa.CheckConstraint("position BETWEEN 1 AND 20", name="position_range"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="name_present"),
        sa.CheckConstraint("char_length(btrim(value)) > 0", name="value_present"),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["rfq_items.id"],
            name=op.f("fk_rfq_item_attributes_item_id_rfq_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "item_id", "position", name=op.f("pk_rfq_item_attributes")
        ),
    )
    op.create_index(
        "uq_rfq_item_attributes_item_name",
        "rfq_item_attributes",
        ["item_id", sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "rfq_attachments",
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_attachments_rfq",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["item_id", "rfq_id"],
            ["rfq_items.id", "rfq_items.rfq_id"],
            name="fk_rfq_attachments_item",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "buyer_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_rfq_attachments_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("rfq_id", "file_id", name=op.f("pk_rfq_attachments")),
        sa.UniqueConstraint(
            "rfq_id", "position", name="uq_rfq_attachments_rfq_id_position"
        ),
    )
    op.create_index("ix_rfq_attachments_file_id", "rfq_attachments", ["file_id"])

    for statement in statements(FREEZE_SQL):
        op.execute(statement)
    for table in CHILD_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_freeze BEFORE INSERT OR UPDATE OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION rfq_children_freeze()"
        )

    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        blocked = (
            op.get_bind()
            .execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM rfqs)"
                    " OR EXISTS (SELECT 1 FROM files WHERE purpose = 'rfq')"
                    " OR EXISTS (SELECT 1 FROM audit_events"
                    "   WHERE action LIKE 'rfq.%')"
                )
            )
            .scalar()
        )
        if blocked:
            raise MigrationBlockedError(
                "RFQs, rfq files or RFQ audit events exist; restore from backup instead"
            )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    for table in CHILD_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_freeze ON {table}")
    op.execute("DROP TRIGGER IF EXISTS rfqs_delete_draft_only ON rfqs")
    op.execute("DROP TRIGGER IF EXISTS rfqs_freeze ON rfqs")
    op.drop_table("rfq_attachments")
    op.drop_table("rfq_item_attributes")
    op.drop_table("rfq_item_finishes")
    op.drop_table("rfq_items")
    op.drop_table("rfqs")
    op.execute(text("DROP FUNCTION IF EXISTS rfq_children_freeze()"))
    op.execute(text("DROP FUNCTION IF EXISTS rfq_child_check(uuid)"))
    op.execute(text("DROP FUNCTION IF EXISTS rfqs_delete_draft_only()"))
    op.execute(text("DROP FUNCTION IF EXISTS rfqs_freeze()"))
    _purposes(PREVIOUS_PURPOSES)
    op.drop_constraint("uq_organizations_id_type", "organizations", type_="unique")
