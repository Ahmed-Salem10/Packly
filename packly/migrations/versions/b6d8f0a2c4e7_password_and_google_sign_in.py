"""Password and Google sign-in.

* ``users.password_hash``: an Argon2id hash in PHC format, or NULL for an
  account that has not chosen a password (every account before this change;
  the owner sets one through the emailed reset code).
* ``users.google_subject``: Google's stable account id, unique, or NULL.
* A session revoke reason ``password_reset``: a reset ends every session.

Both columns are nullable without a default, so no row is rewritten and the
previous release keeps working on this schema. The CHECK is re-created
``NOT VALID`` and then validated, as in ``a8c4e6f2b9d3``.

Forward-only once used: the downgrade refuses while any account has a
password or a Google link (they could not be restored), or any session
carries ``password_reset``.

Revision ID: b6d8f0a2c4e7
Revises: a8c4e6f2b9d3
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "b6d8f0a2c4e7"
down_revision: str | Sequence[str] | None = "a8c4e6f2b9d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_REASONS = (
    "logout",
    "logout_all",
    "refresh_reuse",
    "idle_timeout",
    "email_changed",
    "email_unverified",
    "migration",
    "restore",
)
NEW_REASONS = (*OLD_REASONS, "password_reset")
NAME = "ck_sessions_revoke_reason_known"


def _replace(reasons: tuple[str, ...]) -> None:
    values = ", ".join(f"'{r}'" for r in reasons)
    op.execute(f"ALTER TABLE sessions DROP CONSTRAINT {NAME}")
    op.execute(
        f"ALTER TABLE sessions ADD CONSTRAINT {NAME} "
        f"CHECK (revoke_reason IN ({values})) NOT VALID"
    )
    op.execute(f"ALTER TABLE sessions VALIDATE CONSTRAINT {NAME}")


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("google_subject", sa.String(255), nullable=True))
    op.create_unique_constraint("uq_users_google_subject", "users", ["google_subject"])
    _replace(NEW_REASONS)


def downgrade() -> None:
    used = (
        op.get_bind()
        .execute(
            text(
                "SELECT (SELECT count(*) FROM users WHERE password_hash IS NOT NULL "
                "OR google_subject IS NOT NULL) + (SELECT count(*) FROM sessions "
                "WHERE revoke_reason = 'password_reset')"
            )
        )
        .scalar_one()
    )
    if used:
        raise RuntimeError(
            f"refusing to downgrade: {used} account(s) or session(s) use password "
            "or Google sign-in; restore from backup instead"
        )
    _replace(OLD_REASONS)
    op.drop_constraint("uq_users_google_subject", "users", type_="unique")
    op.drop_column("users", "google_subject")
    op.drop_column("users", "password_hash")
