"""Packly Studio: frozen design versions, RFQ links, templates, brand kits.

* ``design_versions``: copies of a design. A trigger refuses every change
  except losing the reference to a deleted design or user.
* ``rfq_designs``: the version and file an RFQ asks to have priced. A trigger
  refuses changes once the RFQ is no longer a draft.
* ``packaging_designs.kind``: a saved design or a reusable template.
* ``brand_kits``: one per organization.

Additive: existing rows are untouched, and the previous release keeps working
on this schema. The downgrade refuses while any of the new data exists.

Revision ID: c1f7a4d9e3b8
Revises: b7e2c5d9a3f4
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "c1f7a4d9e3b8"
down_revision: str | Sequence[str] | None = "b7e2c5d9a3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose versions, templates or brand kits."""


IN_USE = """
SELECT EXISTS (SELECT 1 FROM design_versions)
    OR EXISTS (SELECT 1 FROM brand_kits)
    OR EXISTS (SELECT 1 FROM packaging_designs WHERE kind <> 'design'
                  OR document->>'product' = 'custom_dieline')
"""
DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF ({IN_USE}) THEN
        RAISE EXCEPTION 'c1f7a4d9e3b8 downgrade refused: Studio data exists';
    END IF;
END $$;
"""

# One statement each: the driver runs them as prepared statements.
TRIGGER_SQL = (
    """
CREATE FUNCTION design_versions_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (to_jsonb(NEW) - 'design_id' - 'created_by')
         IS DISTINCT FROM (to_jsonb(OLD) - 'design_id' - 'created_by')
       OR (NEW.design_id IS DISTINCT FROM OLD.design_id
           AND NEW.design_id IS NOT NULL)
       OR (NEW.created_by IS DISTINCT FROM OLD.created_by
           AND NEW.created_by IS NOT NULL)
    THEN
        RAISE EXCEPTION 'design_versions: version % never changes', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
""",
    """
CREATE TRIGGER design_versions_immutable BEFORE UPDATE ON design_versions
    FOR EACH ROW EXECUTE FUNCTION design_versions_immutable();
""",
    """
CREATE FUNCTION rfq_designs_draft_only() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    old_status text;
    new_status text;
BEGIN
    -- No status: the RFQ itself is being deleted and takes its links along.
    IF TG_OP <> 'INSERT' THEN
        SELECT status INTO old_status FROM rfqs WHERE id = OLD.rfq_id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        SELECT status INTO new_status FROM rfqs WHERE id = NEW.rfq_id;
    END IF;
    IF COALESCE(old_status, 'draft') <> 'draft'
       OR COALESCE(new_status, 'draft') <> 'draft' THEN
        RAISE EXCEPTION 'rfq_designs: a sent RFQ keeps its designs'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END $$;
""",
    """
CREATE TRIGGER rfq_designs_draft_only
    BEFORE INSERT OR UPDATE OR DELETE ON rfq_designs
    FOR EACH ROW EXECUTE FUNCTION rfq_designs_draft_only();
""",
)


def upgrade() -> None:
    op.add_column(
        "packaging_designs",
        sa.Column("kind", sa.String(20), server_default="design", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_packaging_designs_kind_known"),
        "packaging_designs",
        "kind IN ('design', 'template')",
    )
    op.create_unique_constraint(
        "uq_packaging_designs_id_organization_id",
        "packaging_designs",
        ["id", "organization_id"],
    )
    op.create_table(
        "design_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("design_id", sa.Uuid(), nullable=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("label", sa.String(100), nullable=True),
        sa.Column("document", postgresql.JSONB(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "number > 0", name=op.f("ck_design_versions_number_positive")
        ),
        sa.CheckConstraint(
            "kind IN ('auto', 'manual', 'submitted')",
            name=op.f("ck_design_versions_kind_known"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_design_versions_sha256_hex")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_design_versions_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["design_id"],
            ["packaging_designs.id"],
            name=op.f("fk_design_versions_design_id_packaging_designs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_design_versions_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_design_versions")),
        sa.UniqueConstraint(
            "design_id", "number", name="uq_design_versions_design_id_number"
        ),
        sa.UniqueConstraint(
            "id", "organization_id", name="uq_design_versions_id_organization_id"
        ),
    )
    op.create_index(
        "ix_design_versions_organization_id", "design_versions", ["organization_id"]
    )
    op.create_table(
        "rfq_designs",
        sa.Column("rfq_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_org_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 10", name=op.f("ck_rfq_designs_position_range")
        ),
        sa.ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_designs_rfq",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["version_id", "buyer_org_id"],
            ["design_versions.id", "design_versions.organization_id"],
            name="fk_rfq_designs_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "buyer_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_rfq_designs_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("rfq_id", "version_id", name=op.f("pk_rfq_designs")),
    )
    op.create_index("ix_rfq_designs_version_id", "rfq_designs", ["version_id"])
    op.create_index("ix_rfq_designs_file_id", "rfq_designs", ["file_id"])
    op.create_table(
        "brand_kits",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kit", postgresql.JSONB(), nullable=False),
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
        sa.CheckConstraint("version > 0", name=op.f("ck_brand_kits_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_brand_kits_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", name=op.f("pk_brand_kits")),
    )
    for statement in TRIGGER_SQL:
        op.execute(statement)


def downgrade() -> None:
    if not op.get_context().as_sql and op.get_bind().execute(text(IN_USE)).scalar():
        raise MigrationBlockedError("Studio data exists; restore from backup")
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    op.execute("DROP TRIGGER rfq_designs_draft_only ON rfq_designs")
    op.execute("DROP FUNCTION rfq_designs_draft_only()")
    op.execute("DROP TRIGGER design_versions_immutable ON design_versions")
    op.execute("DROP FUNCTION design_versions_immutable()")
    op.drop_table("brand_kits")
    op.drop_table("rfq_designs")
    op.drop_table("design_versions")
    op.drop_constraint(
        "uq_packaging_designs_id_organization_id", "packaging_designs", type_="unique"
    )
    op.drop_constraint(
        op.f("ck_packaging_designs_kind_known"), "packaging_designs", type_="check"
    )
    op.drop_column("packaging_designs", "kind")
