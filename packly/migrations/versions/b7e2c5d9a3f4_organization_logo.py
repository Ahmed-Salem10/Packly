"""Organization logo: one of the organization's own image files.

``files.purpose`` gains ``logo``. The composite key means an organization can
only ever point at a file of its own.

Forward-only once used: the downgrade refuses while a logo file exists.

Revision ID: b7e2c5d9a3f4
Revises: a9d4c7e2b6f1
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "b7e2c5d9a3f4"
down_revision: str | Sequence[str] | None = "a9d4c7e2b6f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIOUS_PURPOSES = ("general", "gallery", "verification", "rfq", "quotation")
PURPOSES = (*PREVIOUS_PURPOSES, "logo")
FK = "fk_organizations_logo_file"


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose logos."""


DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM files WHERE purpose = 'logo') THEN
        RAISE EXCEPTION 'b7e2c5d9a3f4 downgrade refused: logo files exist';
    END IF;
END $$;
"""


def _purposes(values: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_files_purpose_known"), "files", type_="check")
    op.create_check_constraint(
        op.f("ck_files_purpose_known"),
        "files",
        f"purpose IN ({', '.join(repr(v) for v in values)})",
    )


def upgrade() -> None:
    _purposes(PURPOSES)
    op.add_column("organizations", sa.Column("logo_file_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        FK,
        "organizations",
        "files",
        ["logo_file_id", "id"],
        ["id", "organization_id"],
    )


def downgrade() -> None:
    if not op.get_context().as_sql:
        found = op.get_bind().execute(
            text("SELECT EXISTS (SELECT 1 FROM files WHERE purpose = 'logo')")
        )
        if found.scalar():
            raise MigrationBlockedError("logo files exist; restore from backup")
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    op.drop_constraint(FK, "organizations", type_="foreignkey")
    op.drop_column("organizations", "logo_file_id")
    _purposes(PREVIOUS_PURPOSES)
