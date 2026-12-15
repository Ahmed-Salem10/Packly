"""Phase 5, reminder correctness fix: the deadline reminder delivery ledger.

One additive table, ``rfq_reminder_deliveries``: one row per invitation and
deadline value reminded (primary key ``(invitation_id, deadline)``), written
in the same transaction as the reminder's notifications and email messages.
A re-run of the send job (the job runtime delivers at least once) finds the
row and creates nothing. Rows are deleted with their invitation (``ON DELETE
CASCADE``) and never updated. No existing table, API or frontend changes.

Forward-only once used. The downgrade refuses while any delivery is
recorded: without the ledger a re-run of a send job, or a later scan, would
remind an invitation again for a deadline it was already reminded of.

Revision ID: d6a4c8e2f5b1
Revises: e9b3d7a5c2f8
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "d6a4c8e2f5b1"
down_revision: str | Sequence[str] | None = "e9b3d7a5c2f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose the record of reminders already delivered."""


_BLOCKING = "SELECT EXISTS (SELECT 1 FROM rfq_reminder_deliveries)"

DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF ({_BLOCKING}) THEN
        RAISE EXCEPTION 'd6a4c8e2f5b1 downgrade refused: reminder deliveries '
            'are recorded';
    END IF;
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "rfq_reminder_deliveries",
        sa.Column("invitation_id", sa.Uuid(), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "delivered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["invitation_id"],
            ["rfq_invitations.id"],
            name="fk_rfq_reminder_deliveries_invitation_id_rfq_invitations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "invitation_id", "deadline", name="pk_rfq_reminder_deliveries"
        ),
    )


def downgrade() -> None:
    if not op.get_context().as_sql and op.get_bind().execute(text(_BLOCKING)).scalar():
        raise MigrationBlockedError(
            "reminder deliveries are recorded; restore from backup instead"
        )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    op.drop_table("rfq_reminder_deliveries")
