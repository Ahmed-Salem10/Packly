"""sessions and refresh tokens (Phase 2, Step 2.1)

Revision ID: 7a3e9c1b5d20
Revises: 5f1c2a9e7d40
Create Date: 2026-12-05 15:00:00.000000

Step 2.1 design, sections 9.1 and 14.1 (decisions D1, D11, D12, D18):

* upgrade revokes every live session (``revoke_reason = 'migration'``) before
  anything else: old refresh tokens are stored in ``sessions`` and cannot be
  carried over, so everyone signs in again (D11). Then it reshapes
  ``sessions`` (drops ``refresh_token_hash`` and ``organization_id``; adds
  ``last_refreshed_at`` and ``revoke_reason`` with their CHECKs) and creates
  ``refresh_tokens``;
* downgrade DELETES ALL SESSION DATA (D12): every ``refresh_tokens`` row (the
  table is dropped) and every ``sessions`` row, because a session of the new
  model cannot be expressed in the old one-row-per-token format. Users,
  memberships and organizations are never touched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a3e9c1b5d20"
down_revision: str | Sequence[str] | None = "5f1c2a9e7d40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVOKE_REASONS = (
    "logout",
    "logout_all",
    "refresh_reuse",
    "idle_timeout",
    "email_changed",
    "email_unverified",
    "migration",
)


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "last_refreshed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "sessions", sa.Column("revoke_reason", sa.String(length=32), nullable=True)
    )
    # D11: end every session first. Already-revoked rows get the same reason
    # so the consistency CHECK below holds for every row.
    op.execute(
        "UPDATE sessions SET revoked_at = COALESCE(revoked_at, now()), "
        "revoke_reason = 'migration'"
    )
    op.create_check_constraint(
        op.f("ck_sessions_revocation_consistent"),
        "sessions",
        "(revoked_at IS NULL) = (revoke_reason IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_sessions_revoke_reason_known"),
        "sessions",
        "revoke_reason IN (" + ", ".join(f"'{r}'" for r in REVOKE_REASONS) + ")",
    )
    op.drop_constraint(
        op.f("uq_sessions_refresh_token_hash"), "sessions", type_="unique"
    )
    op.drop_column("sessions", "refresh_token_hash")
    op.drop_constraint(
        op.f("fk_sessions_organization_id_organizations"),
        "sessions",
        type_="foreignkey",
    )
    op.drop_column("sessions", "organization_id")

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("recovery_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("recovery_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_version", sa.SmallInteger(), nullable=True),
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
            "(recovery_ciphertext IS NULL) = (recovery_nonce IS NULL)",
            name=op.f("ck_refresh_tokens_recovery_nonce_paired"),
        ),
        sa.CheckConstraint(
            "(recovery_ciphertext IS NULL) = (recovery_expires_at IS NULL)",
            name=op.f("ck_refresh_tokens_recovery_expiry_paired"),
        ),
        sa.CheckConstraint(
            "(recovery_ciphertext IS NULL) = (recovery_version IS NULL)",
            name=op.f("ck_refresh_tokens_recovery_version_paired"),
        ),
        sa.CheckConstraint(
            "used_at IS NULL OR recovery_ciphertext IS NULL",
            name=op.f("ck_refresh_tokens_no_recovery_when_used"),
        ),
        sa.CheckConstraint(
            "recovery_nonce IS NULL OR octet_length(recovery_nonce) = 12",
            name=op.f("ck_refresh_tokens_recovery_nonce_length"),
        ),
        sa.CheckConstraint(
            "recovery_version IS NULL OR recovery_version = 1",
            name=op.f("ck_refresh_tokens_recovery_version_known"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["refresh_tokens.id"],
            name=op.f("fk_refresh_tokens_parent_id_refresh_tokens"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_refresh_tokens_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
        sa.UniqueConstraint("parent_id", name=op.f("uq_refresh_tokens_parent_id")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_tokens_token_hash")),
    )
    op.create_index(
        op.f("ix_refresh_tokens_session_id"),
        "refresh_tokens",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "uq_refresh_tokens_one_active",
        "refresh_tokens",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text("used_at IS NULL"),
    )


def downgrade() -> None:
    # D12: session data does not survive a downgrade (see module docstring).
    op.drop_index("uq_refresh_tokens_one_active", table_name="refresh_tokens")
    op.drop_index(op.f("ix_refresh_tokens_session_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.execute("DELETE FROM sessions")
    op.add_column(
        "sessions", sa.Column("organization_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_sessions_organization_id_organizations"),
        "sessions",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column(
        "sessions",
        sa.Column("refresh_token_hash", sa.String(length=64), nullable=False),
    )
    op.create_unique_constraint(
        op.f("uq_sessions_refresh_token_hash"), "sessions", ["refresh_token_hash"]
    )
    op.drop_constraint(op.f("ck_sessions_revoke_reason_known"), "sessions", type_="check")
    op.drop_constraint(
        op.f("ck_sessions_revocation_consistent"), "sessions", type_="check"
    )
    op.drop_column("sessions", "revoke_reason")
    op.drop_column("sessions", "last_refreshed_at")
