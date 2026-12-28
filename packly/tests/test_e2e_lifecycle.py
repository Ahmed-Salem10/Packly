"""End-to-end database lifecycle (approved 2026-12-05; supersedes design 14.7).

``scripts/e2e_server.py prepare`` drops and recreates exactly ``packly_e2e``
and upgrades it to head. These tests check its guards and its real effect:

* pure checks (no I/O; an engine trap proves no connection is opened): the
  target is exactly ``packly_e2e``, never the validated test database, never
  a pattern or another name;
* the test guard refuses unsafe TEST targets before any I/O (subprocess with
  fabricated targets, as in ``test_migration_safety.py``);
* against the real test PostgreSQL server, touching only ``packly_e2e``: a
  connected session makes ``prepare`` refuse and nothing is dropped; two
  consecutive preparations each leave an empty database at head, the second
  keeps nothing from data written after the first, the audit trail is
  append-only in the new database, and ``packly_test`` is unchanged.

The two real-server tests drop and recreate ``packly_e2e``, so they are marked
``e2e_db``: an ordinary ``pytest`` run deselects them (tests/conftest.py) and
never touches that database. Run them explicitly, with no end-to-end backend
running::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_e2e_lifecycle.py

CI runs them in their own step after the main suite.
"""

import importlib.util
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
import sqlalchemy.ext.asyncio as sa_asyncio
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core import audit
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests import GUARD

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "scripts" / "e2e_server.py"

_spec = importlib.util.spec_from_file_location("e2e_server", SCRIPT)
assert _spec is not None and _spec.loader is not None
e2e = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(e2e)  # stdlib imports only at module level

FAB_PASSWORD = "FABe2ePW"
FAB_TEST_DB = f"postgresql+asyncpg://fab_user:{FAB_PASSWORD}@127.0.0.1:5999/fab_test"


@pytest.fixture
def engine_trap(monkeypatch):
    """Fails the test if any database engine is created."""

    def trap(*args, **kwargs):
        raise AssertionError("a database engine was created")

    monkeypatch.setattr(sa_asyncio, "create_async_engine", trap)


# ───────────────────────── Target derivation (pure) ─────────────────────────
@pytest.mark.parametrize("source", [FAB_TEST_DB, GUARD.database_url])
def test_target_is_exactly_packly_e2e_and_never_the_test_database(source):
    target = make_url(e2e.e2e_database_url(source))
    original = make_url(source)
    assert target.database == "packly_e2e"
    assert target.database != original.database
    assert make_url(GUARD.database_url).database != "packly_e2e"
    # Only the name changes: same server, same credentials.
    assert (target.host, target.port, target.username) == (
        original.host,
        original.port,
        original.username,
    )


@pytest.mark.parametrize(
    "source",
    [
        "postgresql+asyncpg://u:p@127.0.0.1:5999/packly",
        "postgresql+asyncpg://u:p@127.0.0.1:5999/packly_e2e",
        "postgresql+asyncpg://u:p@127.0.0.1:5999/",
    ],
)
def test_target_derivation_refuses_a_source_that_is_not_a_test_database(source):
    with pytest.raises(e2e.E2ERefused):
        e2e.e2e_database_url(source)


# ───────────────────── Recreate guards (before any I/O) ─────────────────────
@pytest.mark.parametrize(
    "target",
    [
        "packly_test",
        make_url(GUARD.database_url).database,
        "fab_test",
        "postgres",
        "packly",
        "packly_e2e_old",
        "PACKLY_E2E",
        "packly_e2e ",
        "packly_%",
        "%",
        "",
    ],
)
async def test_recreate_refuses_any_name_but_packly_e2e(engine_trap, target):
    with pytest.raises(e2e.E2ERefused, match="exactly packly_e2e"):
        await e2e.recreate_e2e_database(GUARD.database_url, target)


@pytest.mark.parametrize(
    "maintenance",
    [
        "postgresql+asyncpg://u:p@127.0.0.1:5999/packly_e2e",  # the target itself
        "postgresql+asyncpg://u:p@127.0.0.1:5999/postgres",  # not a test database
        "postgresql+asyncpg://u:p@127.0.0.1:5999/packly",
    ],
)
async def test_recreate_refuses_a_maintenance_connection_that_is_not_the_test_database(
    engine_trap, maintenance
):
    with pytest.raises(e2e.E2ERefused, match="maintenance connection"):
        await e2e.recreate_e2e_database(maintenance, "packly_e2e")


# ─────────────────── Test guard refusals (subprocess, no I/O) ───────────────────
def _guard_env() -> dict[str, str]:
    """This process's environment without the overrides the guard wrote."""
    return {
        k: v
        for k, v in os.environ.items()
        if k not in {"APP_ENV", "DATABASE_URL", "REDIS_URL", "IS_PRODUCTION"}
    }


def _run(
    args: list[str], env: dict[str, str], cwd: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        # Not local; not a *_test database; the development server; not the
        # test environment; no test database at all. (The launcher prints only
        # the exception class, never the guard's message: tests/test_safety.py
        # checks each message.)
        {
            "TEST_DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@db.example.invalid:5432/x_test"
        },
        {
            "TEST_DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@127.0.0.1:5999/packly"
        },
        {
            "DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@127.0.0.1:5999/packly"
        },
        {"APP_ENV": "production"},
        {"TEST_DATABASE_URL": ""},
    ],
)
def test_prepare_refuses_when_the_test_guard_fails(tmp_path, overrides):
    env = {k: v for k, v in _guard_env().items() if not k.startswith("TEST_")}
    env.update(
        TEST_DATABASE_URL=FAB_TEST_DB,
        TEST_REDIS_URL="redis://127.0.0.1:6999/0",
        JWT_SECRET_KEY="fake-jwt-not-a-secret-0123456789",
        OTP_SECRET_KEY="fake-otp-not-a-secret-0123456789",
    )
    env.update(overrides)
    # cwd=tmp_path: no .env in the working directory for the settings to read.
    result = _run(["prepare"], env, tmp_path)
    text = result.stdout + result.stderr
    assert result.returncode == 3
    assert (
        result.stderr == "e2e_server: refused by the test guard (UnsafeTestConfig).\n"
    )
    assert "dropped" not in text
    assert "Running upgrade" not in text
    assert FAB_PASSWORD not in text
    assert "postgresql+asyncpg://" not in text


# ───────────────────── Real PostgreSQL (packly_e2e only) ─────────────────────
E2E_URL = e2e.e2e_database_url(GUARD.database_url)


def _prepare() -> subprocess.CompletedProcess[str]:
    """``prepare`` exactly as ``frontend/e2e/prepare.mjs`` runs it.

    Destructive for ``packly_e2e``: refuses without the explicit opt-in, even
    if the conftest deselection did not apply (for example ``--noconftest``).
    """
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be recreated: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(["prepare"], _guard_env(), PROJECT_ROOT)


async def _scalar(url: str, query: str, **params):
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(sa.text(query), params)
    finally:
        await engine.dispose()


async def _oid(name: str) -> int | None:
    return await _scalar(
        GUARD.database_url, "SELECT oid FROM pg_database WHERE datname = :n", n=name
    )


def _seed_size() -> int:
    """Rows the migrations seed: M0 (Phase 4), and the material ``not_sure``
    (a4e9c2d7f5b8)."""
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "f1a7c3e9b2d4_vocabulary.py"
    )
    spec = importlib.util.spec_from_file_location("m0_for_lifecycle", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return len(module.seed_rows()) + 1


# Tables a fresh database holds rows in: only migration-seeded reference data.
SEEDED = {"vocabulary_values": _seed_size()}


def _is_clean(counts: dict[str, int]) -> bool:
    """Every table empty, except seeded tables holding exactly their seed."""
    return bool(counts) and all(
        n == SEEDED.get(table, 0) for table, n in counts.items()
    )


async def _row_counts(url: str) -> dict[str, int]:
    """Exact row counts of every table in ``public`` except alembic_version."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            tables = (
                await conn.scalars(
                    sa.text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                        " AND tablename <> 'alembic_version' ORDER BY tablename"
                    )
                )
            ).all()
            return {
                t: await conn.scalar(sa.text(f'SELECT count(*) FROM public."{t}"'))
                for t in tables
            }
    finally:
        await engine.dispose()


async def _version(url: str) -> str | None:
    return await _scalar(url, "SELECT version_num FROM alembic_version")


def _head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    assert head is not None
    return head


async def _test_db_fingerprint() -> tuple:
    name = make_url(GUARD.database_url).database
    assert name is not None
    return (
        await _oid(name),
        await _version(GUARD.database_url),
        await _row_counts(GUARD.database_url),
    )


async def _write_one_of_everything() -> None:
    """A user, an organization, a membership, a session and an audit event."""
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            n = uuid.uuid4().int % 10**8
            user = await UserRepository(db).create_user(
                phone=f"+2010{n:08d}",
                name="Lifecycle",
                email=f"life{uuid.uuid4().hex[:10]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            org = Organizations(name="Lifecycle org", type=OrgType.buyer)
            db.add(org)
            await db.flush()
            db.add(
                Memberships(
                    user_id=user.id, organization_id=org.id, role=MembershipType.owner
                )
            )
            audit.record(
                db,
                action="organization.created",
                target_type="organization",
                target_id=org.id,
                actor_user_id=user.id,
                organization_id=org.id,
                metadata={"type": "buyer"},
            )
            await db.commit()
            await SessionService(db).login(user.id)
    finally:
        await engine.dispose()


@pytest.mark.e2e_db
async def test_prepare_refuses_while_another_session_is_connected():
    first = _prepare()  # checks the opt-in before anything else
    assert first.returncode == 0, first.stderr
    oid = await _oid("packly_e2e")

    holder = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with holder.connect() as conn:
            await conn.execute(sa.text("SELECT 1"))
            # In-process call and the real command both refuse.
            with pytest.raises(e2e.E2ERefused, match="other session"):
                await e2e.recreate_e2e_database(GUARD.database_url, "packly_e2e")
            refused = _prepare()
            assert refused.returncode == 3
            assert "other session(s) connected to packly_e2e" in refused.stderr
            assert "dropped" not in refused.stderr
            # The holder's session was not terminated.
            assert await conn.scalar(sa.text("SELECT 1")) == 1
    finally:
        await holder.dispose()
    assert await _oid("packly_e2e") == oid  # nothing was dropped


@pytest.mark.e2e_db
async def test_two_consecutive_preparations_each_leave_a_clean_database_at_head():
    head = _head()
    before = await _test_db_fingerprint()

    first = _prepare()
    assert first.returncode == 0, first.stderr
    assert "packly_e2e dropped and recreated" in first.stderr
    first_oid = await _oid("packly_e2e")
    assert await _version(E2E_URL) == head
    counts = await _row_counts(E2E_URL)
    assert _is_clean(counts), counts

    await _write_one_of_everything()
    written = await _row_counts(E2E_URL)
    for table in ("users", "organizations", "memberships", "sessions", "audit_events"):
        assert written[table] >= 1, (table, written)

    second = _prepare()
    assert second.returncode == 0, second.stderr
    assert await _oid("packly_e2e") != first_oid  # a new database
    assert await _version(E2E_URL) == head
    assert _is_clean(await _row_counts(E2E_URL))

    # The append-only audit protection exists in the recreated database: with a
    # row present (row triggers do not fire on an empty table), UPDATE, DELETE
    # and TRUNCATE are refused. Each attempt is rolled back; nothing is kept.
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        for statement in (
            "UPDATE audit_events SET action = action",
            "DELETE FROM audit_events",
            "TRUNCATE audit_events",
        ):
            async with AsyncSession(engine) as db:
                audit.record(
                    db,
                    action="organization.created",
                    target_type="organization",
                    target_id=uuid.uuid4(),
                    actor_user_id=None,
                    metadata={"type": "buyer"},
                )
                await db.flush()
                with pytest.raises(DBAPIError, match="append-only"):
                    await db.execute(sa.text(statement))
                await db.rollback()
    finally:
        await engine.dispose()
    assert _is_clean(await _row_counts(E2E_URL))

    # packly_test: same database (oid), same revision, same rows.
    assert await _test_db_fingerprint() == before
    for result in (first, second):
        assert "postgresql+asyncpg://" not in result.stdout + result.stderr
