"""Every factory is in the buyers' directory unless its owner hid it.

* ``factories.rfq_listing`` defaults to true.
* Factories whose owner never touched the switch
  (``rfq_listing_changed_at IS NULL``) are shown. One hidden by its owner
  stays hidden.

The previous release keeps working on this schema: it shows only the verified
ones among them.

Revision ID: d4f8b2a6e1c9
Revises: c7b1e5a3d9f2
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4f8b2a6e1c9"
down_revision: str | Sequence[str] | None = "c7b1e5a3d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _set(shown: str) -> None:
    op.alter_column("factories", "rfq_listing", server_default=sa.text(shown))
    op.execute(
        f"UPDATE factories SET rfq_listing = {shown}"
        " WHERE rfq_listing_changed_at IS NULL"
    )


def upgrade() -> None:
    _set("true")


def downgrade() -> None:
    _set("false")
