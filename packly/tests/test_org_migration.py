"""Step 2.3 migration (8c4f2d6e9a71), against the TEST database.

As in test_sessions_migration.py: the real ``upgrade()`` / ``downgrade()``
run inside the test's outer transaction, which is always rolled back, so the
database ends at head as it started. The full Alembic round trip runs through
scripts/migrate_test_db.py.
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from packly.core.audit import ALLOWED_METADATA, AuditAction

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "8c4f2d6e9a71_organizations_invitations_audit.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("org_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mig = _load()


async def _migrate(db_session, step) -> None:
    def run(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            step()

    conn = await db_session.connection()
    await conn.run_sync(run)


async def _exec(db_session, sql: str, **params):
    return await db_session.execute(sa.text(sql), params)


async def _tables(db_session) -> set[str]:
    conn = await db_session.connection()
    return await conn.run_sync(lambda c: set(sa.inspect(c).get_table_names()))


async def _org(db_session, name="Org", address: str | None = "Cairo", type_="buyer"):
    org_id = uuid.uuid4()
    await _exec(
        db_session,
        "INSERT INTO organizations (id, name, type, verified, address, created_at, "
        "updated_at) VALUES (:i, :n, :t, false, :a, now(), now())",
        i=org_id,
        n=name,
        t=type_,
        a=address,
    )
    return org_id


LATEST_AUDIT_MIGRATION = (
    "migrations/versions/e9b3d7a5c2f8_staff_support_idempotency_tombstone.py"
)


def test_metadata_rules_match_the_application():
    """The newest migration that defines the audit CHECKs matches the
    application exactly; this one is a subset of it."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / LATEST_AUDIT_MIGRATION
    spec = importlib.util.spec_from_file_location("_audit_jobs_migration", path)
    assert spec and spec.loader
    latest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(latest)
    assert {
        a: frozenset(k) for a, k in latest.AUDIT_METADATA.items()
    } == ALLOWED_METADATA
    assert set(mig.AUDIT_METADATA.items()) <= set(latest.AUDIT_METADATA.items())
    assert set(AuditAction.__args__) == set(ALLOWED_METADATA)


async def test_downgrade_then_upgrade_restores_every_object(db_session):
    await _migrate(db_session, mig.downgrade)
    assert {"audit_events", "organization_invitations"}.isdisjoint(
        await _tables(db_session)
    )
    # Names unique again, address required again.
    await _org(db_session, "Same")
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError):
            await _org(db_session, "Same")
        await nested.rollback()

    await _migrate(db_session, mig.upgrade)
    assert {"audit_events", "organization_invitations"} <= await _tables(db_session)
    await _org(db_session, "Same")  # duplicate names allowed
    await _org(db_session, "No address", address=None)


async def test_upgrade_refuses_unknown_types_roles_and_two_staff_orgs(
    db_session, make_user
):
    user = await make_user()
    await _migrate(db_session, mig.downgrade)
    org = await _org(db_session, type_="buyer")
    await _org(db_session, "S1", type_="staff")
    await _org(db_session, "S2", type_="staff")
    await _exec(
        db_session, "UPDATE organizations SET type = 'pirate' WHERE id = :i", i=org
    )
    await _exec(
        db_session,
        "INSERT INTO memberships (id, user_id, organization_id, role, created_at, "
        "updated_at) VALUES (gen_random_uuid(), :u, :o, 'admin', now(), now())",
        u=user.id,
        o=org,
    )
    with pytest.raises(mig.MigrationBlockedError) as exc:
        await _migrate(db_session, mig.upgrade)
    message = str(exc.value)
    assert "1 organization(s) have an unknown type" in message
    assert "1 membership(s) have an unknown role" in message
    assert "2 staff organizations exist" in message
    assert "No data was changed" in message
    # Refused before any change: still the downgraded schema.
    assert "audit_events" not in await _tables(db_session)


@pytest.mark.parametrize("blocker", ["no_address", "duplicate", "invitation", "audit"])
async def test_downgrade_refuses_when_it_would_lose_data(
    db_session, make_user, blocker
):
    user = await make_user()
    org = await _org(db_session, "Dup")
    if blocker == "no_address":
        await _org(db_session, "Elsewhere", address=None)
    elif blocker == "duplicate":
        await _org(db_session, "Dup")
    elif blocker == "invitation":
        await _exec(
            db_session,
            "INSERT INTO organization_invitations (id, organization_id, email, role, "
            "expires_at) VALUES (gen_random_uuid(), :o, 'x@example.com', 'member', "
            "now() + interval '7 days')",
            o=org,
        )
    else:
        await _exec(
            db_session,
            "INSERT INTO audit_events (id, actor_type, actor_user_id, organization_id, "
            "action, target_type, target_id, metadata) VALUES (gen_random_uuid(), "
            "'user', :u, :o, 'organization.created', 'organization', :o, "
            '\'{"type": "buyer"}\')',
            u=user.id,
            o=org,
        )
    with pytest.raises(mig.MigrationBlockedError, match="No data was changed"):
        await _migrate(db_session, mig.downgrade)
    assert "audit_events" in await _tables(db_session)


async def test_only_one_staff_organization(db_session):
    await _org(db_session, "Packly", type_="staff")
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="uq_organizations_one_staff"):
            await _org(db_session, "Packly 2", type_="staff")
        await nested.rollback()


@pytest.mark.parametrize(
    ("table", "sql"),
    [
        ("organizations", "UPDATE organizations SET type = 'pirate' WHERE id = :o"),
        (
            "memberships",
            "UPDATE memberships SET role = 'admin' WHERE organization_id = :o",
        ),
    ],
)
async def test_checks_reject_unknown_values(db_session, make_user, table, sql):
    user = await make_user()
    org = await _org(db_session)
    await _exec(
        db_session,
        "INSERT INTO memberships (id, user_id, organization_id, role, created_at, "
        "updated_at) VALUES (gen_random_uuid(), :u, :o, 'owner', now(), now())",
        u=user.id,
        o=org,
    )
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match=f"ck_{table}_"):
            await _exec(db_session, sql, o=org)
        await nested.rollback()


async def test_verified_defaults_to_false_in_the_database(db_session):
    org_id = uuid.uuid4()
    await _exec(
        db_session,
        "INSERT INTO organizations (id, name, type, created_at, updated_at) "
        "VALUES (:i, 'D', 'buyer', now(), now())",
        i=org_id,
    )
    verified = (
        await _exec(
            db_session, "SELECT verified FROM organizations WHERE id = :i", i=org_id
        )
    ).scalar_one()
    assert verified is False


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ("'X@Example.com', 'member', 'pending', NULL, NULL", "email_normalized"),
        ("'x@example.com', 'owner', 'pending', NULL, NULL", "role_known"),
        ("'x@example.com', 'member', 'lost', now(), NULL", "status_known"),
        (
            "'x@example.com', 'member', 'pending', now(), NULL",
            "responded_when_not_pending",
        ),
        (
            "'x@example.com', 'member', 'declined', NULL, NULL",
            "responded_when_not_pending",
        ),
        (
            "'x@example.com', 'member', 'declined', now(), :u",
            "accepted_user_only_when_accepted",
        ),
    ],
)
async def test_invitation_checks(db_session, make_user, values, constraint):
    user = await make_user()
    org = await _org(db_session)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match=constraint):
            await _exec(
                db_session,
                "INSERT INTO organization_invitations (id, organization_id, email, role, "
                f"status, responded_at, accepted_user_id, expires_at) VALUES "
                f"(gen_random_uuid(), :o, {values}, now() + interval '7 days')",
                o=org,
                u=user.id,
            )
        await nested.rollback()


async def test_one_pending_invitation_per_address(db_session):
    org = await _org(db_session)
    insert = (
        "INSERT INTO organization_invitations (id, organization_id, email, role, "
        "expires_at) VALUES (gen_random_uuid(), :o, 'x@example.com', 'member', "
        "now() + interval '7 days')"
    )
    await _exec(db_session, insert, o=org)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="one_pending"):
            await _exec(db_session, insert, o=org)
        await nested.rollback()
