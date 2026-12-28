"""Messages between the two parties of a confirmed order.

* ``order_messages``: append-only (a trigger refuses UPDATE, DELETE and
  TRUNCATE, as for ``order_events``); a text, a file of the sender's
  organization, or both.
* ``order_message_readers``: how far each person has read, and what they were
  told about.

Additive: the previous release keeps working on this schema. The downgrade
refuses while any message exists.

Revision ID: c7b1e5a3d9f2
Revises: a4e9c2d7f5b8
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7b1e5a3d9f2"
down_revision: str | Sequence[str] | None = "a4e9c2d7f5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY_SQL = """
CREATE FUNCTION order_messages_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'order_messages is append-only (% refused)', TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END $$;
"""

DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM order_messages) THEN
        RAISE EXCEPTION 'c7b1e5a3d9f2 downgrade refused: messages exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    t = "order_messages"
    op.create_table(
        t,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("sender_org_id", sa.Uuid(), nullable=False),
        sa.Column("sender_user_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.String(2000), nullable=True),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "body IS NOT NULL OR file_id IS NOT NULL",
            name=op.f("ck_order_messages_body_or_file"),
        ),
        sa.CheckConstraint(
            "body IS NULL OR body <> ''", name=op.f("ck_order_messages_body_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_messages_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "sender_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_order_messages_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_messages")),
        sa.UniqueConstraint("order_id", "seq", name="uq_order_messages_order_seq"),
    )
    op.create_index("ix_order_messages_file_id", t, ["file_id"])
    op.execute(APPEND_ONLY_SQL)
    op.execute(
        "CREATE TRIGGER order_messages_no_update_delete BEFORE UPDATE OR DELETE "
        "ON order_messages FOR EACH ROW EXECUTE FUNCTION order_messages_append_only()"
    )
    op.execute(
        "CREATE TRIGGER order_messages_no_truncate BEFORE TRUNCATE ON order_messages "
        "FOR EACH STATEMENT EXECUTE FUNCTION order_messages_append_only()"
    )

    t = "order_message_readers"
    op.create_table(
        t,
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("read_seq", sa.Integer(), server_default="0", nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_seq", sa.Integer(), server_default="0", nullable=False),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "read_seq >= 0 AND notified_seq >= 0",
            name=op.f("ck_order_message_readers_seqs_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_message_readers_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_order_message_readers_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "order_id", "user_id", name=op.f("pk_order_message_readers")
        ),
    )
    op.create_index("ix_order_message_readers_user_id", t, ["user_id"])


def downgrade() -> None:
    op.execute(DOWNGRADE_GUARD_SQL)
    op.drop_table("order_message_readers")
    op.drop_table("order_messages")
    op.execute("DROP FUNCTION order_messages_append_only()")
