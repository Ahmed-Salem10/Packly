"""Account controls and factory subscriptions.

* ``organizations``: a staff suspension, a staff block on receiving RFQs
  (each a time and a reason, set together) and the end of the paid or free
  subscription period. All start NULL, so no existing account changes.
* ``subscriptions``: one row per activated period. A mistake is cancelled,
  never edited or deleted.
* ``subscription_reminders``: the ledger that sends each reminder once.
* The audit CHECKs learn the new actions.

Forward-only once used: the downgrade refuses while a subscription, a
suspension, a block or one of the new audit events exists.

Revision ID: d2f6a8c1e5b3
Revises: b6d8f0a2c4e7
Create Date: 2026-12-23
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "d2f6a8c1e5b3"
down_revision: str | Sequence[str] | None = "b6d8f0a2c4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M1 = _load("a2b8d4f0c6e1_factory_profile.py", "_m1_for_accounts")
_M55 = _load("e9b3d7a5c2f8_staff_support_idempotency_tombstone.py", "_m55_for_accounts")

PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M55.AUDIT_METADATA)
# Mirrored by packly.core.audit.ALLOWED_METADATA; tests keep the two identical.
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "organization.suspended": (),
    "organization.reactivated": (),
    "organization.rfq_blocked": (),
    "organization.rfq_unblocked": (),
    "organization.deleted": ("type",),
    "subscription.activated": ("period", "amount_egp"),
    "subscription.cancelled": ("period", "amount_egp"),
}
NEW_ACTIONS = tuple(a for a in AUDIT_METADATA if a not in PREVIOUS_AUDIT_METADATA)


class MigrationBlockedError(RuntimeError):
    """The downgrade would lose subscriptions, account controls or history."""


_BLOCKING = (
    "SELECT EXISTS (SELECT 1 FROM audit_events WHERE action IN ("
    + ", ".join(f"'{a}'" for a in NEW_ACTIONS)
    + ")) OR EXISTS (SELECT 1 FROM subscriptions) OR EXISTS (SELECT 1 FROM"
    " organizations WHERE suspended_at IS NOT NULL OR rfq_blocked_at IS NOT NULL)"
)

DOWNGRADE_GUARD_SQL = f"""
DO $$
BEGIN
    IF ({_BLOCKING}) THEN
        RAISE EXCEPTION 'd2f6a8c1e5b3 downgrade refused: subscriptions, account '
            'controls or their audit events exist';
    END IF;
END $$;
"""


def _time(name: str, **kw) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.add_column("organizations", _time("suspended_at", nullable=True))
    op.add_column(
        "organizations", sa.Column("suspension_reason", sa.String(500), nullable=True)
    )
    op.add_column("organizations", _time("rfq_blocked_at", nullable=True))
    op.add_column(
        "organizations", sa.Column("rfq_block_reason", sa.String(500), nullable=True)
    )
    op.add_column("organizations", _time("subscription_ends_at", nullable=True))
    op.create_check_constraint(
        op.f("ck_organizations_suspension_has_reason"),
        "organizations",
        "(suspended_at IS NULL) = (suspension_reason IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_organizations_rfq_block_has_reason"),
        "organizations",
        "(rfq_blocked_at IS NULL) = (rfq_block_reason IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_organizations_staff_never_suspended"),
        "organizations",
        "type <> 'staff' OR suspended_at IS NULL",
    )
    op.create_check_constraint(
        op.f("ck_organizations_factory_only_controls"),
        "organizations",
        "type = 'factory' OR (rfq_blocked_at IS NULL AND subscription_ends_at IS NULL)",
    )
    op.create_index(
        "ix_organizations_subscription_ends_at",
        "organizations",
        ["subscription_ends_at"],
        postgresql_where=sa.text("subscription_ends_at IS NOT NULL"),
    )

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("period", sa.String(10), nullable=False),
        sa.Column("amount_egp", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(200), nullable=True),
        _time("starts_at", nullable=False),
        _time("ends_at", nullable=False),
        _time("created_at", server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _time("cancelled_at", nullable=True),
        sa.Column("cancelled_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "period IN ('month', 'quarter', 'year')",
            name=op.f("ck_subscriptions_period_known"),
        ),
        sa.CheckConstraint(
            "amount_egp BETWEEN 0 AND 1000000",
            name=op.f("ck_subscriptions_amount_range"),
        ),
        sa.CheckConstraint(
            "ends_at > starts_at", name=op.f("ck_subscriptions_ends_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_subscriptions_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_subscriptions_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["users.id"],
            name=op.f("fk_subscriptions_cancelled_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscriptions")),
    )
    op.create_index(
        "ix_subscriptions_organization_id_ends_at",
        "subscriptions",
        ["organization_id", "ends_at"],
    )

    op.create_table(
        "subscription_reminders",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        _time("ends_at", nullable=False),
        sa.Column("stage", sa.String(10), nullable=False),
        _time("sent_at", server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "stage IN ('week', 'day', 'ended')",
            name=op.f("ck_subscription_reminders_stage_known"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_subscription_reminders_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "organization_id",
            "ends_at",
            "stage",
            name=op.f("pk_subscription_reminders"),
        ),
    )
    _M1._replace(AUDIT_METADATA)


def downgrade() -> None:
    offline = op.get_context().as_sql
    if not offline and op.get_bind().execute(text(_BLOCKING)).scalar():
        raise MigrationBlockedError(
            "subscriptions, account controls or their audit events exist; "
            "restore from backup instead"
        )
    # The same guard in SQL, so an offline (--sql) downgrade refuses too.
    op.execute(DOWNGRADE_GUARD_SQL)
    _M1._replace(PREVIOUS_AUDIT_METADATA)
    op.drop_table("subscription_reminders")
    op.drop_table("subscriptions")
    op.drop_index("ix_organizations_subscription_ends_at", "organizations")
    for name in (
        "factory_only_controls",
        "staff_never_suspended",
        "rfq_block_has_reason",
        "suspension_has_reason",
    ):
        op.drop_constraint(
            op.f(f"ck_organizations_{name}"), "organizations", type_="check"
        )
    for column in (
        "subscription_ends_at",
        "rfq_block_reason",
        "rfq_blocked_at",
        "suspension_reason",
        "suspended_at",
    ):
        op.drop_column("organizations", column)
