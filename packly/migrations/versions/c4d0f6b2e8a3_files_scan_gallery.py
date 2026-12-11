"""Phase 4, Step 4.3 (M3): file purpose and scan columns, factory gallery.

- ``files``: ``UNIQUE (id, organization_id)`` (target of the org-bound
  references below and of the verification documents in M4), ``purpose``
  (``general``, ``gallery``, ``verification``), ``scanned_at`` and
  ``scan_engine``. Existing rows keep ``purpose = 'general'`` and stay
  unscanned (``scanned_at`` NULL): when a scanner is required they cannot
  be downloaded or used until uploaded again (``file_not_scanned``).
- ``factories``: ``UNIQUE (id, org_id)``, so a gallery row is bound to the
  factory of its own organization.
- ``factory_gallery(factory_id, organization_id, file_id, position)`` with
  ``FK (factory_id, organization_id) -> factories (id, org_id)`` and
  ``FK (file_id, organization_id) -> files (id, organization_id)``: a
  gallery can only hold files of the factory's own organization, and the
  database proves it.
- Audit action ``file.scan_rejected``.

Columns only; no data is rewritten (R-MIG: "not 4.3"). Forward-only like
the other Phase 4 revisions: the downgrade refuses once a gallery row, a
scanned or non-general file, or a scan-rejected audit event exists.

Revision ID: c4d0f6b2e8a3
Revises: b3c9e5a1d7f2
Create Date: 2026-12-08
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "c4d0f6b2e8a3"
down_revision: str | Sequence[str] | None = "b3c9e5a1d7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURPOSES = ("general", "gallery", "verification")


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_files_scan")
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M1.AUDIT_METADATA)
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "file.scan_rejected": ("type",),
}


class MigrationBlockedError(RuntimeError):
    pass


DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM factory_gallery)
        OR EXISTS (SELECT 1 FROM files
                   WHERE purpose <> 'general' OR scanned_at IS NOT NULL)
        OR EXISTS (SELECT 1 FROM audit_events WHERE action = 'file.scan_rejected')
    THEN
        RAISE EXCEPTION 'c4d0f6b2e8a3 downgrade refused: gallery rows, scanned or '
            'purpose-tagged files, or scan audit events exist';
    END IF;
END $$
"""


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_files_id_organization_id", "files", ["id", "organization_id"]
    )
    op.add_column(
        "files",
        sa.Column(
            "purpose",
            sa.String(20),
            server_default=sa.text("'general'"),
            nullable=False,
        ),
    )
    op.add_column(
        "files", sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("files", sa.Column("scan_engine", sa.String(80), nullable=True))
    purposes = ", ".join(f"'{p}'" for p in PURPOSES)
    op.create_check_constraint(
        op.f("ck_files_purpose_known"), "files", f"purpose IN ({purposes})"
    )
    op.create_check_constraint(
        op.f("ck_files_scan_engine_with_scan"),
        "files",
        "(scanned_at IS NULL) = (scan_engine IS NULL)",
    )
    op.create_unique_constraint("uq_factories_id_org_id", "factories", ["id", "org_id"])
    op.create_table(
        "factory_gallery",
        sa.Column("factory_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "position >= 0", name=op.f("ck_factory_gallery_position_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["factory_id", "organization_id"],
            ["factories.id", "factories.org_id"],
            name="fk_factory_gallery_factory",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "organization_id"],
            ["files.id", "files.organization_id"],
            name="fk_factory_gallery_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "factory_id", "file_id", name=op.f("pk_factory_gallery")
        ),
        sa.UniqueConstraint(
            "factory_id", "position", name="uq_factory_gallery_factory_id_position"
        ),
    )
    op.create_index("ix_factory_gallery_file_id", "factory_gallery", ["file_id"])
    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        bind = op.get_bind()
        blocked = bind.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM factory_gallery)"
                " OR EXISTS (SELECT 1 FROM files"
                "   WHERE purpose <> 'general' OR scanned_at IS NOT NULL)"
                " OR EXISTS (SELECT 1 FROM audit_events"
                "   WHERE action = 'file.scan_rejected')"
            )
        ).scalar()
        if blocked:
            raise MigrationBlockedError(
                "gallery rows, scanned or purpose-tagged files, or scan audit "
                "events exist"
            )
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    op.drop_index("ix_factory_gallery_file_id", table_name="factory_gallery")
    op.drop_table("factory_gallery")
    op.drop_constraint("uq_factories_id_org_id", "factories", type_="unique")
    op.drop_constraint(op.f("ck_files_scan_engine_with_scan"), "files", type_="check")
    op.drop_constraint(op.f("ck_files_purpose_known"), "files", type_="check")
    op.drop_column("files", "scan_engine")
    op.drop_column("files", "scanned_at")
    op.drop_column("files", "purpose")
    op.drop_constraint("uq_files_id_organization_id", "files", type_="unique")
