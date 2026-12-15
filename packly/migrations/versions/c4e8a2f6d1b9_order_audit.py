"""Phase 5, Step 5.4 (M5.4): order transition audit actions.

No new tables (data model section 2.4). Extends the audit CHECKs (the
database mirrors ``packly.core.audit.ALLOWED_METADATA``) with
``order.confirmed``, ``order.declined`` (``reason``), ``order.started``,
``order.completed``, ``order.cancelled`` (``reason``, ``from``) and
``order.completion_requested``.

``rfq.closed`` with reason ``award_ended`` (R10) needs no schema change: the
metadata CHECK constrains keys, not values, and ``reason`` is already
allowed for ``rfq.closed``. The RFQ's own ``close_reason`` column keeps the
first close's reason (``manual`` or ``deadline``); ``award_ended`` exists
only in the audit event (workflows section 2).

Forward-only once used: the downgrade refuses while any of these audit rows
(or an ``award_ended`` close) exists, because ``audit_events`` is
append-only.

Revision ID: c4e8a2f6d1b9
Revises: b7d3f5a9c2e8
Create Date: 2026-12-10
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision: str = "c4e8a2f6d1b9"
down_revision: str | Sequence[str] | None = "b7d3f5a9c2e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_order_audit")
_M53 = _load("b7d3f5a9c2e8_awards_orders.py", "_m53_for_order_audit")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M53.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "order.confirmed": (),
    "order.declined": ("reason",),
    "order.started": (),
    "order.completed": (),
    "order.cancelled": ("reason", "from"),
    "order.completion_requested": (),
}
NEW_ACTIONS = tuple(a for a in AUDIT_METADATA if a not in PREVIOUS_AUDIT_METADATA)


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose append-only audit history."""


_BLOCKING = (
    "SELECT EXISTS (SELECT 1 FROM audit_events WHERE action IN ("
    + ", ".join(f"'{a}'" for a in NEW_ACTIONS)
    + ") OR (action = 'rfq.closed' AND metadata->>'reason' = 'award_ended'))"
)

DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF ({_BLOCKING}) THEN
        RAISE EXCEPTION 'c4e8a2f6d1b9 downgrade refused: order transition audit '
            'events exist; audit_events is append-only';
    END IF;
END $$;
"""


def upgrade() -> None:
    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        if op.get_bind().execute(text(_BLOCKING)).scalar():
            raise MigrationBlockedError(
                "order transition audit events exist; restore from backup instead"
            )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
