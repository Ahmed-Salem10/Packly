"""File storage: tenant file records and the file audit actions.

Revision ID: e8a1b4c7d2f9
Revises: d6f9a2b3c4e7
Create Date: 2026-12-08
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "e8a1b4c7d2f9"
down_revision: str | Sequence[str] | None = "d6f9a2b3c4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_JOBS = _load("b7e2a9c1d0f4_audit_job_actions.py", "_audit_jobs_for_files")
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_JOBS.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "file.uploaded": ("type",),
    "file.deleted": ("type",),
}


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
        f"action IN ({_JOBS._quoted(tuple(actions))})",
    )
    op.create_check_constraint(
        op.f("ck_audit_events_metadata_allowed"),
        "audit_events",
        _JOBS.metadata_check_sql(actions),
    )


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'deleted')", name=op.f("ck_files_status_known")
        ),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_files_size_positive")),
        sa.CheckConstraint(
            "char_length(sha256) = 64", name=op.f("ck_files_sha256_hex")
        ),
        sa.CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)",
            name=op.f("ck_files_deleted_at_matches"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_files_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_files_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_files")),
    )
    op.create_index(
        "ix_files_org_active_created",
        "files",
        ["organization_id", sa.text("created_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_files_deleted_at",
        "files",
        ["deleted_at"],
        postgresql_where=sa.text("status = 'deleted'"),
    )
    _replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        bind = op.get_bind()
        events = bind.execute(
            text("SELECT count(*) FROM audit_events WHERE action LIKE 'file.%'")
        ).scalar()
        if events:
            raise _JOBS._BASE.MigrationBlockedError(
                "file audit events exist; audit_events is append-only"
            )
    _replace(PREVIOUS_AUDIT_METADATA)
    op.drop_index("ix_files_deleted_at", table_name="files")
    op.drop_index("ix_files_org_active_created", table_name="files")
    op.drop_table("files")
