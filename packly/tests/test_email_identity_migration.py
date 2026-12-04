"""Safety checks of the Phase 1 migration (5f1c2a9e7d40), against the TEST DB.

Helper checks run on TEMPORARY tables. The migration's own ``upgrade()`` and
``downgrade()`` run on the real test ``users`` table, but inside the test's
outer transaction, which is always rolled back (PostgreSQL DDL is
transactional): the test DB ends exactly as it started, at head. The full
upgrade/downgrade round trip through Alembic runs in CI
(scripts/migrate_test_db.py).
"""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from packly.modules.identity.repository import UserRepository

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "5f1c2a9e7d40_email_identity.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("email_identity_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mig = _load()


async def _temp_users(db_session, rows: list[tuple[str, str | None]]) -> None:
    await db_session.execute(
        sa.text(
            "CREATE TEMPORARY TABLE tmp_users (email varchar(100), phone varchar(15))"
            " ON COMMIT DROP"
        )
    )
    for email, phone in rows:
        await db_session.execute(
            sa.text("INSERT INTO tmp_users (email, phone) VALUES (:e, :p)"),
            {"e": email, "p": phone},
        )


async def _run(db_session, func):
    conn = await db_session.connection()
    return await conn.run_sync(lambda sync_conn: func(sync_conn, "tmp_users"))


async def test_upgrade_refuses_case_insensitive_duplicates(db_session):
    await _temp_users(
        db_session,
        [
            ("Secret.Person@Example.com", "+201000000001"),
            ("secret.person@example.com", "+201000000002"),
            ("other@example.com", "+201000000003"),
        ],
    )

    assert await _run(db_session, mig.count_case_insensitive_email_conflicts) == 1
    with pytest.raises(mig.MigrationBlockedError) as excinfo:
        await _run(db_session, mig.assert_no_email_conflicts)

    message = str(excinfo.value)
    assert "1 email value(s)" in message
    assert "No data was changed" in message
    assert "secret.person" not in message.lower()  # never prints an address


async def test_upgrade_check_passes_without_duplicates(db_session):
    await _temp_users(
        db_session, [("a@example.com", "+201000000001"), ("b@example.com", None)]
    )
    await _run(db_session, mig.assert_no_email_conflicts)


async def test_downgrade_refuses_users_without_phone(db_session):
    await _temp_users(
        db_session, [("a@example.com", "+201000000001"), ("b@example.com", None)]
    )

    with pytest.raises(mig.MigrationBlockedError, match="1 user\\(s\\) have no phone"):
        await _run(db_session, mig.assert_all_users_have_phone)


async def test_downgrade_check_passes_when_every_user_has_a_phone(db_session):
    await _temp_users(db_session, [("a@example.com", "+201000000001")])
    await _run(db_session, mig.assert_all_users_have_phone)


async def test_upgrade_refuses_emails_with_surrounding_whitespace(db_session):
    await _temp_users(
        db_session,
        [(" padded@example.com", "+201000000001"), ("ok@example.com", None)],
    )

    assert await _run(db_session, mig.count_untrimmed_emails) == 1
    with pytest.raises(mig.MigrationBlockedError, match="1 user\\(s\\) have an email"):
        await _run(db_session, mig.assert_no_email_conflicts)


async def test_downgrade_refuses_verified_users(db_session):
    await db_session.execute(
        sa.text(
            "CREATE TEMPORARY TABLE tmp_users (email varchar(100), phone varchar(15),"
            " email_verified_at timestamptz) ON COMMIT DROP"
        )
    )
    await db_session.execute(
        sa.text(
            "INSERT INTO tmp_users VALUES ('a@example.com', '+201000000001', now()),"
            " ('b@example.com', '+201000000002', NULL)"
        )
    )

    with pytest.raises(
        mig.MigrationBlockedError, match="1 user\\(s\\) have a verified"
    ):
        await _run(db_session, mig.assert_no_verified_users)


async def test_real_users_table_has_no_conflicts_at_head(db_session):
    conn = await db_session.connection()
    conflicts = await conn.run_sync(mig.count_case_insensitive_email_conflicts)
    assert conflicts == 0


async def test_database_rejects_case_insensitive_duplicate_emails(db_session):
    """The index itself, bypassing the application's normalization."""
    await UserRepository(db_session).create_user(None, "First", "dup@example.com")
    with pytest.raises(IntegrityError, match="ix_users_lower_email"):
        async with db_session.begin_nested():
            await db_session.execute(
                sa.text(
                    "INSERT INTO users (id, name, email, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), 'Second', 'DUP@example.com', now(), now())"
                )
            )


async def test_phone_is_optional_but_still_unique(db_session):
    repo = UserRepository(db_session)
    await repo.create_user(None, "No Phone 1", "np1@example.com")
    await repo.create_user(None, "No Phone 2", "np2@example.com")  # NULLs allowed
    await repo.create_user("+201055555555", "Phone 1", "p1@example.com")
    with pytest.raises(IntegrityError, match="uq_users_phone"):
        async with db_session.begin_nested():
            await repo.create_user("+201055555555", "Phone 2", "p2@example.com")


# ───────────────── Registration race (real commits, own cleanup) ─────────────────
RACE_PREFIX = "pgtest-race-"


async def _delete_race_users() -> None:
    from sqlalchemy import delete

    from packly.core.db import sessionlocal
    from packly.modules.identity.models import Users

    async with sessionlocal() as s:
        await s.execute(delete(Users).where(Users.email.like(f"{RACE_PREFIX}%")))
        await s.commit()


async def test_concurrent_registrations_of_one_email_create_one_user():
    """Two sessions, two committed transactions: the index decides the winner."""
    import asyncio
    import uuid

    from sqlalchemy import func, select

    from packly.core.db import sessionlocal
    from packly.modules.identity.models import Users
    from packly.modules.identity.schemas import UserCreate
    from packly.modules.identity.service import IdentityService, UserAlreadyExistsError

    email = f"{RACE_PREFIX}{uuid.uuid4().hex[:10]}@example.com"
    await _delete_race_users()

    async def register(address: str):
        async with sessionlocal() as s:
            try:
                return await IdentityService(s).register_user(
                    UserCreate(name="Racer", email=address), email_verified=True
                )
            except UserAlreadyExistsError as exc:
                return exc

    try:
        results = await asyncio.gather(register(email), register(email.upper()))
        created = [r for r in results if isinstance(r, Users)]
        refused = [r for r in results if isinstance(r, UserAlreadyExistsError)]
        assert len(created) == 1 and len(refused) == 1, results

        async with sessionlocal() as s:
            count = (
                await s.execute(
                    select(func.count())
                    .select_from(Users)
                    .where(func.lower(Users.email) == email)
                )
            ).scalar_one()
        assert count == 1
    finally:
        await _delete_race_users()


# ───────────── The migration functions themselves (rolled back) ─────────────
HEAD_STATE = {"email_verified_at": True, "phone_nullable": True, "lower_index": True}
BASE_STATE = {"email_verified_at": False, "phone_nullable": False, "lower_index": False}


def _schema_state(sync_conn) -> dict[str, bool]:
    inspector = sa.inspect(sync_conn)
    columns = {c["name"]: c for c in inspector.get_columns("users")}
    indexes = {i["name"] for i in inspector.get_indexes("users")}
    return {
        "email_verified_at": "email_verified_at" in columns,
        "phone_nullable": bool(columns["phone"]["nullable"]),
        "lower_index": mig.LOWER_EMAIL_INDEX in indexes,
    }


@pytest.fixture
def online(monkeypatch):
    """The migration module asks Alembic whether it runs offline; it does not."""
    monkeypatch.setattr(mig, "context", SimpleNamespace(is_offline_mode=lambda: False))


async def _migrate(db_session, step) -> None:
    def run(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            step()

    conn = await db_session.connection()
    await conn.run_sync(run)


async def _state(db_session) -> dict[str, bool]:
    conn = await db_session.connection()
    return await conn.run_sync(_schema_state)


async def _user_count(db_session) -> int:
    return (
        await db_session.execute(sa.text("SELECT count(*) FROM users"))
    ).scalar_one()


async def _insert_raw_user(db_session, email: str, phone: str | None = None) -> None:
    await db_session.execute(
        sa.text(
            "INSERT INTO users (id, name, email, phone, created_at, updated_at) "
            "VALUES (gen_random_uuid(), 'Raw', :e, :p, now(), now())"
        ),
        {"e": email, "p": phone},
    )


async def test_downgrade_with_a_phoneless_user_changes_nothing(db_session, online):
    await UserRepository(db_session).create_user(
        None, "No Phone", "nophone@example.com"
    )
    users = await _user_count(db_session)

    with pytest.raises(mig.MigrationBlockedError, match="no phone"):
        await _migrate(db_session, mig.downgrade)

    assert await _state(db_session) == HEAD_STATE
    assert await _user_count(db_session) == users


async def test_downgrade_with_a_verified_user_changes_nothing(db_session, online):
    await UserRepository(db_session).create_user(
        "+201066666666", "Verified", "verified@example.com", datetime.now(UTC)
    )
    users = await _user_count(db_session)

    with pytest.raises(mig.MigrationBlockedError, match="verified email"):
        await _migrate(db_session, mig.downgrade)

    assert await _state(db_session) == HEAD_STATE
    assert await _user_count(db_session) == users
    verified = await db_session.execute(
        sa.text("SELECT count(*) FROM users WHERE email_verified_at IS NOT NULL")
    )
    assert verified.scalar_one() == 1


async def test_upgrade_with_case_duplicates_changes_nothing(db_session, online):
    await _migrate(db_session, mig.downgrade)  # rolled back with the test
    assert await _state(db_session) == BASE_STATE
    await _insert_raw_user(db_session, "Dup.User@example.com", "+201077777771")
    await _insert_raw_user(db_session, "dup.user@example.com", "+201077777772")

    with pytest.raises(mig.MigrationBlockedError, match="shared case-insensitively"):
        await _migrate(db_session, mig.upgrade)

    assert await _state(db_session) == BASE_STATE
    assert await _user_count(db_session) == 2


async def test_upgrade_with_an_untrimmed_email_changes_nothing(db_session, online):
    await _migrate(db_session, mig.downgrade)
    await _insert_raw_user(db_session, "spaced@example.com ", "+201077777773")

    with pytest.raises(mig.MigrationBlockedError, match="whitespace"):
        await _migrate(db_session, mig.upgrade)

    assert await _state(db_session) == BASE_STATE
    assert await _user_count(db_session) == 1


async def test_downgrade_then_upgrade_keeps_users_and_ids(db_session, online):
    await _migrate(db_session, mig.downgrade)
    await _insert_raw_user(db_session, "Mixed.Case@example.com", "+201077777774")
    before = (await db_session.execute(sa.text("SELECT id, email FROM users"))).all()

    await _migrate(db_session, mig.upgrade)

    assert await _state(db_session) == HEAD_STATE
    after = (
        await db_session.execute(
            sa.text("SELECT id, email, email_verified_at FROM users")
        )
    ).all()
    assert [(r.id, r.email) for r in after] == [(r.id, r.email) for r in before]
    # Existing rows are never marked verified by the migration.
    assert all(r.email_verified_at is None for r in after)
