"""email identity: optional phone, email verification, case-insensitive email

Revision ID: 5f1c2a9e7d40
Revises: 96b6ff534314
Create Date: 2026-12-04 22:00:00.000000

Phase 1 (email sign-in). Never changes or deletes user data:

* upgrade refuses to run if two users share an email case-insensitively, or
  if a stored email has leading/trailing whitespace (the application compares
  trimmed addresses, the index does not). Only counts are reported, never an
  address;
* downgrade refuses to run if any user has no phone (the previous schema
  requires one and inventing phone numbers is not acceptable), or if any user
  has a verified email: dropping ``email_verified_at`` would lose it, and an
  upgrade afterwards would leave every account unverified and unable to sign
  in, with no re-verification flow.

Every check runs before the first schema change; a refused migration changes
nothing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "5f1c2a9e7d40"
down_revision: str | Sequence[str] | None = "96b6ff534314"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOWER_EMAIL_INDEX = "ix_users_lower_email"


class MigrationBlockedError(RuntimeError):
    """Raised before any schema change when existing data makes it unsafe."""


def count_case_insensitive_email_conflicts(
    conn: sa.Connection, table: str = "users"
) -> int:
    """Number of lower(email) values shared by more than one row."""
    return conn.execute(
        sa.text(
            f"SELECT count(*) FROM (SELECT lower(email) FROM {table} "
            "GROUP BY lower(email) HAVING count(*) > 1) AS conflicts"
        )
    ).scalar_one()


def count_untrimmed_emails(conn: sa.Connection, table: str = "users") -> int:
    return conn.execute(
        sa.text(f"SELECT count(*) FROM {table} WHERE email <> btrim(email)")
    ).scalar_one()


def count_verified_users(conn: sa.Connection, table: str = "users") -> int:
    return conn.execute(
        sa.text(f"SELECT count(*) FROM {table} WHERE email_verified_at IS NOT NULL")
    ).scalar_one()


def count_users_without_phone(conn: sa.Connection, table: str = "users") -> int:
    return conn.execute(
        sa.text(f"SELECT count(*) FROM {table} WHERE phone IS NULL")
    ).scalar_one()


def assert_no_email_conflicts(conn: sa.Connection, table: str = "users") -> None:
    untrimmed = count_untrimmed_emails(conn, table)
    if untrimmed:
        raise MigrationBlockedError(
            f"{untrimmed} user(s) have an email with leading or trailing "
            "whitespace. Resolve them manually, then rerun the migration. "
            "No data was changed."
        )
    conflicts = count_case_insensitive_email_conflicts(conn, table)
    if conflicts:
        raise MigrationBlockedError(
            f"{conflicts} email value(s) are shared case-insensitively by more "
            "than one user. Resolve them manually, then rerun the migration. "
            "No data was changed."
        )


def assert_no_verified_users(conn: sa.Connection, table: str = "users") -> None:
    verified = count_verified_users(conn, table)
    if verified:
        raise MigrationBlockedError(
            f"{verified} user(s) have a verified email; downgrading would drop "
            "email_verified_at and leave them unable to sign in after a later "
            "upgrade. Downgrade refused. No data was changed."
        )


def assert_all_users_have_phone(conn: sa.Connection, table: str = "users") -> None:
    missing = count_users_without_phone(conn, table)
    if missing:
        raise MigrationBlockedError(
            f"{missing} user(s) have no phone number; the previous schema "
            "requires one. Downgrade refused. No data was changed."
        )


def upgrade() -> None:
    # Offline (--sql) mode has no database to inspect: the generated SQL must
    # be reviewed and run only after the same check was done by hand.
    if not context.is_offline_mode():
        assert_no_email_conflicts(op.get_bind())

    op.alter_column("users", "phone", existing_type=sa.String(length=15), nullable=True)
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(LOWER_EMAIL_INDEX, "users", [sa.text("lower(email)")], unique=True)


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        assert_all_users_have_phone(bind)
        assert_no_verified_users(bind)

    op.drop_index(LOWER_EMAIL_INDEX, table_name="users")
    op.drop_column("users", "email_verified_at")
    op.alter_column(
        "users", "phone", existing_type=sa.String(length=15), nullable=False
    )
