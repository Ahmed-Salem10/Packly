"""Phase 4, Step 4.4 (M4): factory verification requests, documents, grants.

Technical design 3.3 and 3.6:

- ``verification_requests`` (history), ``verification_request_documents``
  (bound to the request's organization and to that organization's files)
  and ``verification_grants`` (the current status; never deleted).
- ``organizations.verification_grant_id`` and ``verification_seq`` (the
  per-organization event counter).
- For every factory organization with ``verified = true``: a ``migrated``
  grant (``granted_seq = 1``) and the pointer, **then** the grant
  invariant: for factory organizations ``verified`` equals "points at an
  active grant of its own", enforced by CHECKs and a composite foreign key
  that also holds against direct SQL. Buyers keep the plain flag.
- Reason codes (PD-5) as CHECKs; ``other`` requires the factory-visible
  explanation.
- The verification audit actions.

Forward-only: the downgrade refuses once any request exists or any grant
other than a ``migrated`` one; ``migrated`` grants are removed and the flags
kept, so the pre-M4 state is restored exactly.

Revision ID: d5e1a7c3f9b4
Revises: c4d0f6b2e8a3
Create Date: 2026-12-08
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "d5e1a7c3f9b4"
down_revision: str | Sequence[str] | None = "c4d0f6b2e8a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DOCUMENT_TYPES = (
    "commercial_register",
    "tax_card",
    "industrial_license",
    "iso_certificate",
    "food_safety_certificate",
    "other",
)
CHANGE_REASONS = (
    "document_unreadable",
    "document_expired",
    "name_mismatch",
    "wrong_document_type",
    "missing_page",
    "profile_incomplete",
    "other",
)
REJECT_REASONS = (
    "not_a_manufacturer",
    "fraudulent_documents",
    "duplicate_account",
    "outside_service_area",
    "prohibited_activity",
    "other",
)
REVOKE_REASONS = (
    "licence_expired",
    "fraud",
    "quality_complaints",
    "owner_request",
    "other",
)
# A grant revoked by a rejected re-review (T9) records this reason.
SYSTEM_REVOKE_REASONS = ("re_review_rejected",)
APPROVE_REASONS = ("evidence_exception",)  # PD-22


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_verification")
_M3 = _load("c4d0f6b2e8a3_files_scan_gallery.py", "_m3_for_verification")
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M3.AUDIT_METADATA)
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "verification.submitted": ("kind", "source"),
    "verification.withdrawn": ("kind", "source"),
    "verification.documents_added": ("document_types",),
    "verification.document_reviewed": ("document_type", "review_status"),
    "verification.document_viewed": ("document_type",),
    "verification.approved": ("kind", "reasons"),
    "verification.changes_requested": ("reasons",),
    "verification.rejected": ("kind", "reasons"),
    "verification.revoked": ("reason", "source"),
    "verification.override_granted": (),
}


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose verification history."""


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _array_in(column: str, values: Sequence[str]) -> str:
    listed = ", ".join(repr(v) for v in values)
    return f"{column} <@ ARRAY[{listed}]::varchar[]"


DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM verification_requests)
        OR EXISTS (SELECT 1 FROM verification_grants WHERE kind <> 'migrated')
        OR EXISTS (SELECT 1 FROM verification_grants WHERE NOT active)
    THEN
        RAISE EXCEPTION 'd5e1a7c3f9b4 downgrade refused: verification requests '
            'or non-migrated grants exist';
    END IF;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "verification_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("submitted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reason_codes",
            postgresql.ARRAY(sa.String(40)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("staff_note", sa.String(1000), nullable=True),
        sa.Column("internal_note", sa.String(1000), nullable=True),
        sa.Column("profile_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("event_seq", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('review', 're_review')",
            name=op.f("ck_verification_requests_kind_known"),
        ),
        sa.CheckConstraint(
            "status IN ('submitted', 'approved', 'changes_requested', "
            "'rejected', 'withdrawn')",
            name=op.f("ck_verification_requests_status_known"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'changes_requested', 'rejected'))"
            " = (decided_at IS NOT NULL)",
            name=op.f("ck_verification_requests_decided_when_decided"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'changes_requested', 'rejected'))"
            " = (event_seq IS NOT NULL)",
            name=op.f("ck_verification_requests_event_when_decided"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('changes_requested', 'rejected')"
            " OR cardinality(reason_codes) > 0",
            name=op.f("ck_verification_requests_reason_required"),
        ),
        sa.CheckConstraint(
            "status <> 'changes_requested' OR "
            + _array_in("reason_codes", CHANGE_REASONS),
            name=op.f("ck_verification_requests_change_reasons_known"),
        ),
        sa.CheckConstraint(
            "status <> 'rejected' OR " + _array_in("reason_codes", REJECT_REASONS),
            name=op.f("ck_verification_requests_reject_reasons_known"),
        ),
        sa.CheckConstraint(
            "status <> 'approved' OR " + _array_in("reason_codes", APPROVE_REASONS),
            name=op.f("ck_verification_requests_approve_reasons_known"),
        ),
        sa.CheckConstraint(
            "status IN ('approved', 'changes_requested', 'rejected')"
            " OR cardinality(reason_codes) = 0",
            name=op.f("ck_verification_requests_reasons_only_when_decided"),
        ),
        sa.CheckConstraint(
            "NOT ('other' = ANY (reason_codes)) OR staff_note IS NOT NULL",
            name=op.f("ck_verification_requests_other_explained"),
        ),
        sa.CheckConstraint(
            "NOT ('evidence_exception' = ANY (reason_codes))"
            " OR internal_note IS NOT NULL",
            name=op.f("ck_verification_requests_exception_noted"),
        ),
        # PD-7: a re-review is approved or rejected, never sent back.
        sa.CheckConstraint(
            "NOT (kind = 're_review' AND status = 'changes_requested')",
            name=op.f("ck_verification_requests_re_review_no_changes"),
        ),
        sa.CheckConstraint(
            "version >= 1", name=op.f("ck_verification_requests_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_verification_requests_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verification_requests")),
        sa.UniqueConstraint(
            "id", "organization_id", name="uq_verification_requests_id_org"
        ),
    )
    op.create_index(
        "uq_verification_requests_one_open",
        "verification_requests",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("status = 'submitted'"),
    )
    op.create_index(
        "uq_verification_requests_event_seq",
        "verification_requests",
        ["organization_id", "event_seq"],
        unique=True,
        postgresql_where=sa.text("event_seq IS NOT NULL"),
    )
    op.create_index(
        "ix_verification_requests_status_submitted_at",
        "verification_requests",
        ["status", "submitted_at"],
    )

    op.create_table(
        "verification_request_documents",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("document_type", sa.String(40), nullable=False),
        sa.Column(
            "review_status",
            sa.String(20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("review_reason", sa.String(40), nullable=True),
        sa.CheckConstraint(
            _in("document_type", DOCUMENT_TYPES),
            name=op.f("ck_verification_request_documents_type_known"),
        ),
        sa.CheckConstraint(
            "review_status IN ('pending', 'accepted', 'needs_changes')",
            name=op.f("ck_verification_request_documents_status_known"),
        ),
        sa.CheckConstraint(
            "(review_status = 'needs_changes') = (review_reason IS NOT NULL)",
            name=op.f("ck_verification_request_documents_reason_when_flagged"),
        ),
        sa.CheckConstraint(
            "review_reason IS NULL OR " + _in("review_reason", CHANGE_REASONS),
            name=op.f("ck_verification_request_documents_reason_known"),
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_request_documents_request",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["file_id", "organization_id"],
            ["files.id", "files.organization_id"],
            name="fk_verification_request_documents_file",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "request_id", "file_id", name=op.f("pk_verification_request_documents")
        ),
    )
    op.create_index(
        "ix_verification_request_documents_file_id",
        "verification_request_documents",
        ["file_id"],
    )

    revoke_reasons = (*REVOKE_REASONS, *SYSTEM_REVOKE_REASONS)
    op.create_table(
        "verification_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(), nullable=True),
        sa.Column("revoke_reason", sa.String(40), nullable=True),
        sa.Column("revoke_note", sa.String(1000), nullable=True),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("granted_seq", sa.Integer(), nullable=False),
        sa.Column("revoked_seq", sa.Integer(), nullable=True),
        sa.Column("revoked_by_request_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('review', 'override', 'migrated')",
            name=op.f("ck_verification_grants_kind_known"),
        ),
        sa.CheckConstraint(
            "revoked_seq IS NULL OR revoked_by_request_id IS NULL",
            name=op.f("ck_verification_grants_one_revocation_event"),
        ),
        sa.CheckConstraint(
            "active OR revoked_seq IS NOT NULL OR revoked_by_request_id IS NOT NULL",
            name=op.f("ck_verification_grants_revocation_recorded"),
        ),
        sa.CheckConstraint(
            "revoked_by_request_id IS NULL OR NOT active",
            name=op.f("ck_verification_grants_rejection_revokes"),
        ),
        sa.CheckConstraint(
            "revoked_seq IS NULL OR revoked_seq > granted_seq",
            name=op.f("ck_verification_grants_seq_grows"),
        ),
        sa.CheckConstraint(
            "active = (revoked_at IS NULL)",
            name=op.f("ck_verification_grants_active_iff_not_revoked"),
        ),
        sa.CheckConstraint(
            "(kind = 'review') = (request_id IS NOT NULL)",
            name=op.f("ck_verification_grants_review_has_request"),
        ),
        sa.CheckConstraint(
            "kind <> 'override' OR note IS NOT NULL",
            name=op.f("ck_verification_grants_override_noted"),
        ),
        sa.CheckConstraint(
            "active OR revoke_reason IS NOT NULL",
            name=op.f("ck_verification_grants_revoke_reason_required"),
        ),
        sa.CheckConstraint(
            "revoke_reason IS NULL OR " + _in("revoke_reason", revoke_reasons),
            name=op.f("ck_verification_grants_revoke_reason_known"),
        ),
        sa.CheckConstraint(
            "revoke_reason IS DISTINCT FROM 'other' OR revoke_note IS NOT NULL",
            name=op.f("ck_verification_grants_other_explained"),
        ),
        sa.CheckConstraint(
            "granted_seq >= 1", name=op.f("ck_verification_grants_seq_positive")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_verification_grants_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_grants_request",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_grants_revoked_by_request",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verification_grants")),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "active",
            name="uq_verification_grants_id_org_active",
        ),
        sa.UniqueConstraint(
            "organization_id", "granted_seq", name="uq_verification_grants_granted_seq"
        ),
    )
    op.create_index(
        "uq_verification_grants_one_active",
        "verification_grants",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_index(
        "uq_verification_grants_revoked_seq",
        "verification_grants",
        ["organization_id", "revoked_seq"],
        unique=True,
        postgresql_where=sa.text("revoked_seq IS NOT NULL"),
    )

    op.add_column(
        "organizations", sa.Column("verification_grant_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "organizations",
        sa.Column("verification_seq", sa.Integer(), server_default="0", nullable=False),
    )

    # Existing verified factories keep their status through a migrated grant.
    op.execute(
        text(
            "INSERT INTO verification_grants"
            " (id, organization_id, kind, granted_seq, granted_at)"
            " SELECT gen_random_uuid(), id, 'migrated', 1, now()"
            " FROM organizations WHERE type = 'factory' AND verified"
        )
    )
    op.execute(
        text(
            "UPDATE organizations o SET verification_grant_id = g.id,"
            " verification_seq = 1"
            " FROM verification_grants g"
            " WHERE g.organization_id = o.id AND g.active"
        )
    )

    op.create_check_constraint(
        op.f("ck_organizations_verification_seq_non_negative"),
        "organizations",
        "verification_seq >= 0",
    )
    op.create_check_constraint(
        op.f("ck_organizations_factory_verified_iff_grant"),
        "organizations",
        "type <> 'factory' OR verified = (verification_grant_id IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_organizations_grant_only_for_factories"),
        "organizations",
        "type = 'factory' OR verification_grant_id IS NULL",
    )
    op.create_foreign_key(
        "fk_organizations_verification_grant",
        "organizations",
        "verification_grants",
        ["verification_grant_id", "id", "verified"],
        ["id", "organization_id", "active"],
    )
    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    if not op.get_context().as_sql:
        blocked = (
            op.get_bind()
            .execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM verification_requests)"
                    " OR EXISTS (SELECT 1 FROM verification_grants"
                    "   WHERE kind <> 'migrated' OR NOT active)"
                )
            )
            .scalar()
        )
        if blocked:
            raise MigrationBlockedError(
                "verification requests or non-migrated grants exist"
            )
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    op.drop_constraint(
        "fk_organizations_verification_grant", "organizations", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("ck_organizations_grant_only_for_factories"),
        "organizations",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_organizations_factory_verified_iff_grant"),
        "organizations",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_organizations_verification_seq_non_negative"),
        "organizations",
        type_="check",
    )
    op.drop_column("organizations", "verification_seq")
    op.drop_column("organizations", "verification_grant_id")
    op.drop_index("uq_verification_grants_revoked_seq", "verification_grants")
    op.drop_index("uq_verification_grants_one_active", "verification_grants")
    op.drop_table("verification_grants")
    op.drop_index(
        "ix_verification_request_documents_file_id", "verification_request_documents"
    )
    op.drop_table("verification_request_documents")
    op.drop_index(
        "ix_verification_requests_status_submitted_at", "verification_requests"
    )
    op.drop_index("uq_verification_requests_event_seq", "verification_requests")
    op.drop_index("uq_verification_requests_one_open", "verification_requests")
    op.drop_table("verification_requests")
