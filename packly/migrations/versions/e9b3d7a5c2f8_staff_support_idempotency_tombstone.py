"""Phase 5, Step 5.5 (M5.5): staff support audit and the idempotency tombstone.

No new tables (data model section 2.5).

* Extends the audit CHECKs (mirroring ``packly.core.audit.ALLOWED_METADATA``)
  with ``staff.sourcing_viewed`` (``view``, ``reason``) and
  ``staff.sourcing_file_downloaded`` (``reason``): identifiers and enums
  only (PD5-14, PD5-56).
* Adds ``idempotency_keys.response_purged_at`` (nullable): the daily cleanup
  sets ``response_body = NULL`` and this column instead of deleting the row,
  leaving a permanent minimal tombstone that refuses re-execution (PD5-55).

Forward-only once used. The downgrade refuses while staff support audit rows
exist (``audit_events`` is append-only) or while any key has been purged:
without the column, a purged key would replay an empty body instead of
answering ``idempotency_key_expired``.

Revision ID: e9b3d7a5c2f8
Revises: c4e8a2f6d1b9
Create Date: 2026-12-10
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "e9b3d7a5c2f8"
down_revision: str | Sequence[str] | None = "c4e8a2f6d1b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_staff_support")
_M54 = _load("c4e8a2f6d1b9_order_audit.py", "_m54_for_staff_support")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M54.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "staff.sourcing_viewed": ("view", "reason"),
    "staff.sourcing_file_downloaded": ("reason",),
}
NEW_ACTIONS = tuple(a for a in AUDIT_METADATA if a not in PREVIOUS_AUDIT_METADATA)


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose audit history or tombstone semantics."""


_BLOCKING = (
    "SELECT EXISTS (SELECT 1 FROM audit_events WHERE action IN ("
    + ", ".join(f"'{a}'" for a in NEW_ACTIONS)
    + ")) OR EXISTS (SELECT 1 FROM idempotency_keys "
    "WHERE response_purged_at IS NOT NULL)"
)

DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF ({_BLOCKING}) THEN
        RAISE EXCEPTION 'e9b3d7a5c2f8 downgrade refused: staff support audit '
            'events or purged idempotency keys exist';
    END IF;
END $$;
"""


def upgrade() -> None:
    _M1._replace(AUDIT_METADATA)
    op.add_column(
        "idempotency_keys",
        sa.Column("response_purged_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    if not op.get_context().as_sql:
        if op.get_bind().execute(text(_BLOCKING)).scalar():
            raise MigrationBlockedError(
                "staff support audit events or purged idempotency keys exist; "
                "restore from backup instead"
            )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    op.drop_column("idempotency_keys", "response_purged_at")
    _M1._replace(PREVIOUS_AUDIT_METADATA)
