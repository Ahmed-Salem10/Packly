"""Phase 7.1C-2: a session revoke reason for restores.

A restore from backup revokes every session (FD-C5; Phase 7 integration
requirement: session revocation after a restore remains enforced), so the
restored refresh tokens and access tokens stop working at once (the
per-request liveness check reads ``revoked_at``). The new reason
``restore`` records why, separately from a user's own logout.

Only the CHECK constraint ``ck_sessions_revoke_reason_known`` changes:
dropped and re-created with one more value, in one transaction. The new
constraint is added ``NOT VALID`` and then validated, so the table is not
scanned while ``ACCESS EXCLUSIVE`` is held.

Forward-only once used: the downgrade refuses while any session carries
``restore`` (rewriting it to another reason would falsify the record).

Revision ID: a8c4e6f2b9d3
Revises: d6a4c8e2f5b1
Create Date: 2026-12-18
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "a8c4e6f2b9d3"
down_revision: str | Sequence[str] | None = "d6a4c8e2f5b1"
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
)
NEW_REASONS = (*OLD_REASONS, "restore")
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
    _replace(NEW_REASONS)


def downgrade() -> None:
    used = (
        op.get_bind()
        .execute(text("SELECT count(*) FROM sessions WHERE revoke_reason = 'restore'"))
        .scalar_one()
    )
    if used:
        raise RuntimeError(
            f"refusing to downgrade: {used} session(s) were revoked by a restore; "
            "the 'restore' reason cannot be removed without falsifying them"
        )
    _replace(OLD_REASONS)
