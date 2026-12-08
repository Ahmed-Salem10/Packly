"""Phase 3, Step 3.1: allow the job.requeued / job.cancelled audit actions.

Recreates the two audit CHECK constraints from the extended action map.
The downgrade refuses to run while job audit events exist (audit_events is
append-only, so they cannot be removed).

Revision ID: b7e2a9c1d0f4
Revises: a3f1c2d4e5b6
Create Date: 2026-12-07
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision: str = "b7e2a9c1d0f4"
down_revision: str | Sequence[str] | None = "a3f1c2d4e5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _previous():
    path = Path(__file__).with_name("8c4f2d6e9a71_organizations_invitations_audit.py")
    spec = importlib.util.spec_from_file_location("_audit_base_migration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_BASE = _previous()
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_BASE.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "job.requeued": ("kind",),
    "job.cancelled": ("kind",),
}


def _quoted(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def metadata_check_sql(actions: dict[str, tuple[str, ...]]) -> str:
    cases = []
    for action, keys in actions.items():
        if keys:
            array = "ARRAY[" + _quoted(keys) + "]"
            cases.append(
                f"WHEN '{action}' THEN metadata ?& {array} "
                f"AND metadata - {array} = '{{}}'::jsonb"
            )
        else:
            cases.append(f"WHEN '{action}' THEN metadata = '{{}}'::jsonb")
    return (
        "jsonb_typeof(metadata) = 'object' AND CASE action "
        + " ".join(cases)
        + " ELSE false END"
    )


def _replace(actions: dict[str, tuple[str, ...]]) -> None:
    op.drop_constraint(
        op.f("ck_audit_events_action_known"), "audit_events", type_="check"
    )
    op.drop_constraint(
        op.f("ck_audit_events_metadata_allowed"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_action_known"),
        "audit_events",
        f"action IN ({_quoted(tuple(actions))})",
    )
    op.create_check_constraint(
        op.f("ck_audit_events_metadata_allowed"),
        "audit_events",
        metadata_check_sql(actions),
    )


def upgrade() -> None:
    _replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        count = (
            op.get_bind()
            .execute(
                text("SELECT count(*) FROM audit_events WHERE action LIKE 'job.%'")
            )
            .scalar()
        )
        if count:
            raise _BASE.MigrationBlockedError(
                "job audit events exist; audit_events is append-only"
            )
    _replace(PREVIOUS_AUDIT_METADATA)
