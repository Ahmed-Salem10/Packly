"""Packaging designs: the buyer's saved artwork for the design tool.

One table. ``document`` is the drawing (validated by the API against
``packly.modules.designs.schemas.DesignDocument``); images are ordinary
private files named by id inside it, never embedded.

Forward-only once used: the downgrade refuses while a design exists.

Revision ID: a9d4c7e2b6f1
Revises: d2f6a8c1e5b3
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "a9d4c7e2b6f1"
down_revision: str | Sequence[str] | None = "d2f6a8c1e5b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose saved designs."""


DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM packaging_designs) THEN
        RAISE EXCEPTION 'a9d4c7e2b6f1 downgrade refused: saved designs exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "packaging_designs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("document", postgresql.JSONB(), nullable=False),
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
        sa.CheckConstraint(
            "char_length(btrim(name)) BETWEEN 1 AND 100",
            name=op.f("ck_packaging_designs_name_length"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_packaging_designs_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_packaging_designs_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_packaging_designs_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_packaging_designs")),
    )
    op.create_index(
        "ix_packaging_designs_organization_id_created_at",
        "packaging_designs",
        ["organization_id", "created_at", "id"],
    )


def downgrade() -> None:
    if not op.get_context().as_sql:
        found = op.get_bind().execute(
            text("SELECT EXISTS (SELECT 1 FROM packaging_designs)")
        )
        if found.scalar():
            raise MigrationBlockedError("saved designs exist; restore from backup")
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    op.drop_table("packaging_designs")
