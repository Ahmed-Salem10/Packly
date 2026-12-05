"""organizations, invitations and the audit trail (Phase 2 plan 3.1)

Revision ID: 8c4f2d6e9a71
Revises: 7a3e9c1b5d20
Create Date: 2026-12-05 21:30:00.000000

Step 2.3. Never changes or deletes existing rows.

* ``organizations``: names are no longer unique (Q2); ``address`` becomes
  optional (Q12); CHECK on ``type``; database default ``false`` for
  ``verified``; at most one ``staff`` organization (partial unique index).
* ``memberships``: CHECK on ``role``.
* ``organization_invitations``: new (used from Step 2.6).
* ``audit_events``: new, append-only. A trigger rejects UPDATE, DELETE and
  TRUNCATE; CHECKs restrict ``action``, ``actor_type`` and, per action, the
  metadata keys (plan 3.1). No foreign keys: the record outlives what it names.

Refusals (only counts are reported; a refused migration changes nothing):

* upgrade: ``type`` or ``role`` values outside the allowed lists, or more than
  one ``staff`` organization;
* downgrade: an organization without an address, duplicated organization
  names, or any invitation or audit event (dropping them would destroy the
  audit trail).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8c4f2d6e9a71"
down_revision: str | Sequence[str] | None = "7a3e9c1b5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORG_TYPES = ("buyer", "factory", "staff")
ROLES = ("owner", "member", "viewer")
INVITATION_ROLES = ("member", "viewer")
INVITATION_STATUSES = ("pending", "accepted", "declined", "revoked", "expired")

# Action → the only metadata keys it may store (plan 3.1). Mirrored by
# packly.core.audit.ALLOWED_METADATA; a test keeps the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    "organization.created": ("type",),
    "organization.updated": ("fields",),
    "organization.verification_changed": ("verified",),
    "invitation.created": ("invitation_id", "role"),
    "invitation.revoked": ("invitation_id", "role"),
    "invitation.accepted": ("invitation_id", "role"),
    "invitation.declined": ("invitation_id", "role"),
    "membership.role_changed": ("from_role", "to_role"),
    "membership.removed": ("role",),
    "membership.left": ("role",),
    "ownership.transferred": ("previous_owner_role",),
    "staff.bootstrapped": ("os_user",),
    "admin.organization.viewed": (),
    "admin.organization.members_viewed": (),
}

STAFF_INDEX = "uq_organizations_one_staff"
APPEND_ONLY_FUNCTION = "audit_events_append_only"


class MigrationBlockedError(RuntimeError):
    """Raised before any schema change when existing data makes it unsafe."""


def _offline() -> bool:
    """True when Alembic is only generating SQL (``--sql``): no data to check."""
    return bool(op.get_context().as_sql)


def _quoted(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _count(conn: sa.Connection, sql: str) -> int:
    return int(conn.execute(sa.text(sql)).scalar_one())


def upgrade_blockers(conn: sa.Connection) -> list[str]:
    problems = []
    bad_types = _count(
        conn,
        f"SELECT count(*) FROM organizations WHERE type NOT IN ({_quoted(ORG_TYPES)})",
    )
    if bad_types:
        problems.append(f"{bad_types} organization(s) have an unknown type")
    bad_roles = _count(
        conn, f"SELECT count(*) FROM memberships WHERE role NOT IN ({_quoted(ROLES)})"
    )
    if bad_roles:
        problems.append(f"{bad_roles} membership(s) have an unknown role")
    staff = _count(conn, "SELECT count(*) FROM organizations WHERE type = 'staff'")
    if staff > 1:
        problems.append(f"{staff} staff organizations exist (at most one is allowed)")
    return problems


def downgrade_blockers(conn: sa.Connection) -> list[str]:
    problems = []
    no_address = _count(
        conn, "SELECT count(*) FROM organizations WHERE address IS NULL"
    )
    if no_address:
        problems.append(f"{no_address} organization(s) have no address")
    duplicates = _count(
        conn,
        "SELECT count(*) FROM (SELECT name FROM organizations GROUP BY name "
        "HAVING count(*) > 1) AS d",
    )
    if duplicates:
        problems.append(f"{duplicates} organization name(s) are used more than once")
    invitations = _count(conn, "SELECT count(*) FROM organization_invitations")
    if invitations:
        problems.append(f"{invitations} invitation(s) exist")
    events = _count(conn, "SELECT count(*) FROM audit_events")
    if events:
        problems.append(f"{events} audit event(s) exist")
    return problems


def _refuse(direction: str, problems: list[str]) -> None:
    if problems:
        raise MigrationBlockedError(
            f"{direction} refused: " + "; ".join(problems) + ". No data was changed."
        )


def metadata_check_sql() -> str:
    """CHECK: per action, ``metadata`` has exactly the allowed keys."""
    cases = []
    for action, keys in AUDIT_METADATA.items():
        if keys:
            array = "ARRAY[" + _quoted(keys) + "]"
            cases.append(
                f"WHEN '{action}' THEN metadata ?& {array} AND metadata - {array} = '{{}}'::jsonb"
            )
        else:
            cases.append(f"WHEN '{action}' THEN metadata = '{{}}'::jsonb")
    return (
        "jsonb_typeof(metadata) = 'object' AND CASE action "
        + " ".join(cases)
        + " ELSE false END"
    )


def upgrade() -> None:
    if not _offline():
        _refuse("upgrade", upgrade_blockers(op.get_bind()))

    # organizations
    op.drop_constraint("uq_organizations_name", "organizations", type_="unique")
    op.alter_column(
        "organizations", "address", existing_type=sa.String(200), nullable=True
    )
    op.alter_column(
        "organizations",
        "verified",
        existing_type=sa.Boolean(),
        server_default=sa.false(),
    )
    op.create_check_constraint(
        "type_known", "organizations", f"type IN ({_quoted(ORG_TYPES)})"
    )
    op.create_index(
        STAFF_INDEX,
        "organizations",
        ["type"],
        unique=True,
        postgresql_where=sa.text("type = 'staff'"),
    )

    # memberships
    op.create_check_constraint(
        "role_known", "memberships", f"role IN ({_quoted(ROLES)})"
    )

    # organization_invitations (Step 2.6 uses it)
    op.create_table(
        "organization_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(100), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("accepted_user_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_organization_invitations"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_organization_invitations_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"],
            ["users.id"],
            name="fk_organization_invitations_invited_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["accepted_user_id"],
            ["users.id"],
            name="fk_organization_invitations_accepted_user_id_users",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("email = lower(btrim(email))", name="email_normalized"),
        sa.CheckConstraint(f"role IN ({_quoted(INVITATION_ROLES)})", name="role_known"),
        sa.CheckConstraint(
            f"status IN ({_quoted(INVITATION_STATUSES)})", name="status_known"
        ),
        sa.CheckConstraint(
            "(responded_at IS NULL) = (status = 'pending')",
            name="responded_when_not_pending",
        ),
        sa.CheckConstraint(
            "accepted_user_id IS NULL OR status = 'accepted'",
            name="accepted_user_only_when_accepted",
        ),
    )
    op.create_index(
        "uq_organization_invitations_one_pending",
        "organization_invitations",
        ["organization_id", "email"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_organization_invitations_pending_email",
        "organization_invitations",
        ["email"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_organization_invitations_organization_id_status",
        "organization_invitations",
        ["organization_id", "status"],
    )

    # audit_events (append-only)
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("target_user_id", sa.Uuid(), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
        sa.CheckConstraint("actor_type IN ('user', 'system')", name="actor_type_known"),
        sa.CheckConstraint(
            "(actor_type = 'user') = (actor_user_id IS NOT NULL)",
            name="actor_user_matches_type",
        ),
        sa.CheckConstraint(
            f"action IN ({_quoted(tuple(AUDIT_METADATA))})", name="action_known"
        ),
        sa.CheckConstraint(metadata_check_sql(), name="metadata_allowed"),
    )
    op.create_index(
        "ix_audit_events_organization_id_occurred_at",
        "audit_events",
        ["organization_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_events_actor_user_id_occurred_at",
        "audit_events",
        ["actor_user_id", sa.text("occurred_at DESC")],
    )
    op.create_index("ix_audit_events_target_id", "audit_events", ["target_id"])
    op.execute(
        f"""
        CREATE FUNCTION {APPEND_ONLY_FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only (% refused)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        f"CREATE TRIGGER audit_events_no_update_delete BEFORE UPDATE OR DELETE ON audit_events "
        f"FOR EACH ROW EXECUTE FUNCTION {APPEND_ONLY_FUNCTION}()"
    )
    op.execute(
        f"CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {APPEND_ONLY_FUNCTION}()"
    )


def downgrade() -> None:
    if not _offline():
        _refuse("downgrade", downgrade_blockers(op.get_bind()))

    # Both tables are empty (checked above): dropping them loses nothing.
    op.execute("DROP TRIGGER audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER audit_events_no_update_delete ON audit_events")
    op.execute(f"DROP FUNCTION {APPEND_ONLY_FUNCTION}()")
    op.drop_table("audit_events")
    op.drop_table("organization_invitations")

    op.drop_constraint(op.f("ck_memberships_role_known"), "memberships", type_="check")
    op.drop_index(STAFF_INDEX, table_name="organizations")
    op.drop_constraint(
        op.f("ck_organizations_type_known"), "organizations", type_="check"
    )
    op.alter_column(
        "organizations", "verified", existing_type=sa.Boolean(), server_default=None
    )
    op.alter_column(
        "organizations", "address", existing_type=sa.String(200), nullable=False
    )
    op.create_unique_constraint("uq_organizations_name", "organizations", ["name"])
