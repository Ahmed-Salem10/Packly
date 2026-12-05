"""T20: the Step 2.1 migration (7a3e9c1b5d20), against the TEST database.

``upgrade()`` and ``downgrade()`` run on the real test tables inside the
test's outer transaction, which is always rolled back (PostgreSQL DDL is
transactional), so the database ends at head exactly as it started. The full
Alembic round trip (upgrade, downgrade base, upgrade, check) runs through
scripts/migrate_test_db.py.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "7a3e9c1b5d20_sessions_and_refresh_tokens.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("sessions_migration", MIGRATION)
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


async def _columns(db_session, table: str) -> set[str]:
    def inspect(sync_conn):
        insp = sa.inspect(sync_conn)
        if not insp.has_table(table):
            return set()
        return {c["name"] for c in insp.get_columns(table)}

    conn = await db_session.connection()
    return await conn.run_sync(inspect)


async def _scalar(db_session, sql: str, **params):
    return (await db_session.execute(sa.text(sql), params)).scalar_one()


async def test_downgrade_deletes_all_session_data(db_session, make_user, sign_in):
    user = await make_user()
    user_id = user.id
    await sign_in(user)
    await sign_in(user)
    users_before = await _scalar(db_session, "SELECT count(*) FROM users")

    await _migrate(db_session, mig.downgrade)

    assert await _columns(db_session, "refresh_tokens") == set()
    columns = await _columns(db_session, "sessions")
    assert {"refresh_token_hash", "organization_id"} <= columns
    assert not {"last_refreshed_at", "revoke_reason"} & columns
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0
    # Users are never touched (D12).
    assert await _scalar(db_session, "SELECT count(*) FROM users") == users_before
    assert (
        await _scalar(db_session, "SELECT count(*) FROM users WHERE id = :u", u=user_id)
        == 1
    )


async def test_upgrade_revokes_every_old_session(db_session, make_user):
    user_id = (await make_user()).id
    await _migrate(db_session, mig.downgrade)
    for i, revoked in enumerate([False, False, True]):
        await db_session.execute(
            sa.text(
                "INSERT INTO sessions (id, user_id, refresh_token_hash, expires_at, "
                "revoked_at, created_at, updated_at) VALUES (gen_random_uuid(), :u, "
                ":h, now() + interval '1 day', "
                + ("now() - interval '1 hour'" if revoked else "NULL")
                + ", now(), now())"
            ),
            {"u": user_id, "h": f"{i:064d}"},
        )

    await _migrate(db_session, mig.upgrade)

    rows = (
        await db_session.execute(
            sa.text(
                "SELECT revoked_at, revoke_reason FROM sessions WHERE user_id = :u"
            ),
            {"u": user_id},
        )
    ).all()
    assert len(rows) == 3
    assert all(r.revoked_at is not None for r in rows)
    assert {r.revoke_reason for r in rows} == {"migration"}
    assert {"refresh_token_hash", "organization_id"}.isdisjoint(
        await _columns(db_session, "sessions")
    )
    assert "recovery_ciphertext" in await _columns(db_session, "refresh_tokens")
    assert await _scalar(db_session, "SELECT count(*) FROM refresh_tokens") == 0
