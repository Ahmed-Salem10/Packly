"""The buyer's contact on an RFQ, and a material for "not sure yet".

* ``rfqs.contact_name`` and ``rfqs.contact_phone``: who the factory talks to.
  The factory reads them only from an order it has confirmed.
* the material ``not_sure``: a buyer who does not know the material asks the
  factory for help. An item still names a material, so nothing else changes.

Additive: existing rows are untouched, and the previous release keeps working
on this schema. The downgrade refuses while any of the new data exists.

Revision ID: a4e9c2d7f5b8
Revises: c1f7a4d9e3b8
Create Date: 2026-12-28
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4e9c2d7f5b8"
down_revision: str | Sequence[str] | None = "c1f7a4d9e3b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOT_SURE = uuid.uuid5(uuid.NAMESPACE_URL, "packly:vocabulary:material:not_sure")

DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM rfqs
                WHERE contact_name IS NOT NULL OR contact_phone IS NOT NULL)
       OR EXISTS (SELECT 1 FROM rfq_items WHERE material_id = '{NOT_SURE}')
       OR EXISTS (SELECT 1 FROM capability_values WHERE value_id = '{NOT_SURE}')
    THEN
        RAISE EXCEPTION 'a4e9c2d7f5b8 downgrade refused: contacts or items use it';
    END IF;
END $$;
"""


def upgrade() -> None:
    op.add_column("rfqs", sa.Column("contact_name", sa.String(100), nullable=True))
    op.add_column("rfqs", sa.Column("contact_phone", sa.String(20), nullable=True))
    # Staff may already have added a value of this name: theirs stays.
    op.execute(
        sa.text(
            "INSERT INTO vocabulary_values (id, list, code, label_ar, label_en,"
            " sort_order) VALUES (:id, 'material', 'not_sure',"
            " 'مش متأكد، محتاج مساعدة من المصنع', 'Not sure, needs advice', 999)"
            " ON CONFLICT DO NOTHING"
        ).bindparams(sa.bindparam("id", NOT_SURE, sa.Uuid()))
    )


def downgrade() -> None:
    op.execute(DOWNGRADE_GUARD_SQL)
    op.execute(
        sa.text("DELETE FROM vocabulary_values WHERE id = :id").bindparams(
            sa.bindparam("id", NOT_SURE, sa.Uuid())
        )
    )
    op.drop_column("rfqs", "contact_phone")
    op.drop_column("rfqs", "contact_name")
