"""Shared test fixtures, with a safety guard that runs before Packly is imported.

Safety
------
1. ``tests/__init__.py`` runs ``tests._safety.run_guard()`` once, when the
   ``tests`` package is first imported: before this file and before any test
   module, also under ``pytest --noconftest``. It validates
   ``TEST_DATABASE_URL`` and ``TEST_REDIS_URL`` (mandatory, local, explicit
   port, ``*_test`` database, different server from development) and opens no
   connection. On failure pytest aborts before any test runs (exit code 4
   normally, 2 under ``--noconftest``).
2. Immediately after success it overwrites ``DATABASE_URL`` / ``REDIS_URL`` in
   the process environment. This file reuses that result (``tests.GUARD``),
   re-checks the override, and only then imports ``packly``, so the global
   engine, Redis client and rate-limiter storage are built against the test
   servers.
3. ``verified_test_targets`` (session, autouse, no I/O) re-checks those
   objects after import.
4. ``verified_test_db`` (session, first DB-backed test only) connects to the
   test database, confirms ``current_database()`` ends with ``_test`` and
   that the schema is at the Alembic head. It never migrates, truncates,
   drops or recreates anything; on mismatch it stops the run.
5. Tests marked ``e2e_db`` drop and recreate the end-to-end database
   ``packly_e2e`` (``scripts/e2e_server.py prepare``). An ordinary run
   deselects them, so it can never destroy that database; they run only when
   ``PACKLY_RUN_E2E_DB_TESTS=1`` is set explicitly (CI: its own step).

Commit / rollback behavior
--------------------------
* ``db_session`` opens one connection and one outer transaction per test and
  binds the session with ``join_transaction_mode="create_savepoint"``:
  - ``session.commit()`` in services releases a SAVEPOINT (not a real commit);
  - ``session.rollback()`` in services rolls back to the last SAVEPOINT;
  - at teardown the outer transaction is rolled back.
  ``client`` routes every request through the same ``db_session``.
* ``tests/test_errors.py`` and ``tests/test_db.py`` use the application's own
  engine and sessions (separate connections, REAL commits) because the
  idempotency concurrency test needs them. They clean up their own rows with
  narrow predicates (``pgtest-%`` organizations, ``scope='test'`` keys).

Verification and known limitations
----------------------------------
* Isolation was verified in Phase 0A against the disposable test services:
  two consecutive full-suite runs left zero application rows and zero Redis
  keys.
* All work in one ``db_session`` shares one connection: tests that need real
  concurrency, or that assert on behavior visible only after a real COMMIT,
  must use the committing pattern of ``tests/test_errors.py``.
* Code that calls ``session.close()`` or opens its own engine/session bypasses
  the outer transaction; its writes are real and need explicit cleanup.
* Redis has no rollback: tests that write to the (test) Redis delete exactly
  the keys they create.
"""

import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

# The guard already ran when the ``tests`` package was imported (tests/__init__.py),
# before this file. Reuse its result; never run it a second time.
from tests import GUARD
from tests._safety import GuardResult

# Defense in depth: the override from tests/__init__.py must still be in place.
assert os.environ.get("APP_ENV") == "test", "APP_ENV override missing"
assert os.environ.get("DATABASE_URL") == GUARD.database_url, (
    "DATABASE_URL override missing"
)
assert os.environ.get("REDIS_URL") == GUARD.redis_url, "REDIS_URL override missing"

# Imports below MUST stay after the checks above.
import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core.config import get_settings

get_settings.cache_clear()  # in case anything cached settings before the override

import packly.core.db as core_db
import packly.core.ratelimit as core_ratelimit
import packly.core.redis as core_redis
from packly.core.db import get_db
from packly.core.ratelimit import limiter
from packly.main import app
from packly.modules.identity.models import Users
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import IssuedTokens, SessionService

PROJECT_ROOT = Path(__file__).resolve().parents[1]
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _is_local(host: str | None) -> bool:
    return (host or "").strip("[]").lower() in _LOCAL_HOSTS


# ───────────── Destructive end-to-end database tests: explicit opt-in ─────────────
E2E_DB_OPT_IN = "PACKLY_RUN_E2E_DB_TESTS"
# Step 2.8: tests that start their own throwaway Docker containers (real
# PostgreSQL/Redis over TLS, the production image). Opt-in, like e2e_db.
DOCKER_OPT_IN = "PACKLY_RUN_DOCKER_TESTS"
# Phase 7.1C-2: backup and restore rehearsal tests; they need pg_dump 16,
# pg_restore, psql and restic and create their own *_test databases. Run in
# the rehearsal container (tests/backup_rehearsal/run.sh).
BACKUP_OPT_IN = "PACKLY_RUN_BACKUP_TESTS"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"e2e_db: drops and recreates packly_e2e; runs only with {E2E_DB_OPT_IN}=1",
    )
    config.addinivalue_line(
        "markers",
        f"docker: starts throwaway containers; runs only with {DOCKER_OPT_IN}=1",
    )
    config.addinivalue_line(
        "markers",
        f"backup: backup/restore rehearsal; runs only with {BACKUP_OPT_IN}=1",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Deselect (not skip) ``e2e_db``, ``docker`` and ``backup`` tests unless opted in."""
    for marker, opt_in in (
        ("e2e_db", E2E_DB_OPT_IN),
        ("docker", DOCKER_OPT_IN),
        ("backup", BACKUP_OPT_IN),
    ):
        if os.environ.get(opt_in) == "1":
            continue
        chosen = [item for item in items if item.get_closest_marker(marker)]
        if chosen:
            config.hook.pytest_deselected(items=chosen)
            items[:] = [item for item in items if not item.get_closest_marker(marker)]


# ───────────────────────── Post-import verification (no I/O) ─────────────
@pytest.fixture(scope="session", autouse=True)
def verified_test_targets() -> GuardResult:
    """Every import-time client must point at the validated test targets."""
    url = core_db.engine.url
    assert url.database == GUARD.db.database, "app engine is not on the test DB"
    assert url.port == GUARD.db.port and _is_local(url.host)

    assert get_settings().app_env == "test"
    assert get_settings().database_url == GUARD.database_url
    assert get_settings().redis_url == GUARD.redis_url
    assert core_ratelimit.settings.redis_url == GUARD.redis_url

    kw = core_redis.redis_client.connection_pool.connection_kwargs
    assert kw.get("port") == GUARD.redis.port and _is_local(kw.get("host"))
    assert kw.get("db", 0) == GUARD.redis.db
    return GUARD


# ───────────────────────── Database verification (first DB use) ───────────
def _alembic_heads() -> set[str]:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    return set(ScriptDirectory.from_config(cfg).get_heads())


@pytest_asyncio.fixture(scope="session")
async def verified_test_db(verified_test_targets: GuardResult) -> GuardResult:
    """Read-only checks on the test DB. Never migrates or deletes anything."""
    engine = create_async_engine(GUARD.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            current = (await conn.execute(text("SELECT current_database()"))).scalar()
            if not (current and current.endswith("_test")):
                pytest.exit(
                    f"Connected database {current!r} is not a *_test database.",
                    returncode=2,
                )
            try:
                versions = {
                    row[0]
                    for row in await conn.execute(
                        text("SELECT version_num FROM alembic_version")
                    )
                }
            except DBAPIError:  # e.g. alembic_version table does not exist
                versions = set()
            await conn.rollback()
    finally:
        await engine.dispose()

    if versions != _alembic_heads():
        pytest.exit(
            f"Test database {GUARD.db.describe()} is not at the Alembic head. "
            "Migrate the TEST database explicitly before running DB tests.",
            returncode=2,
        )
    return GUARD


# ───────────────────────── Per-test session (rolled back) ─────────────────
@pytest_asyncio.fixture
async def db_session(verified_test_db: GuardResult):
    # NullPool: every test gets its own connection on the session event loop.
    engine = create_async_engine(GUARD.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            session = AsyncSession(
                bind=conn,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            try:
                yield session
            finally:
                await session.close()
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


# Browser-like defaults: every request carries an allowed Origin and the CSRF
# header, like the real frontend (design 6.5). CSRF tests use ``bare_client``.
TEST_ORIGIN = "https://test"
BROWSER_HEADERS = {"Origin": TEST_ORIGIN, "X-Packly-CSRF": "1"}


@asynccontextmanager
async def _app_client(
    db_session: AsyncSession, headers: dict[str, str], *, raise_errors: bool = True
):
    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    limiter.enabled = False  # rate limits live in Redis and would leak between runs
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=raise_errors),
            base_url=TEST_ORIGIN,
            headers=headers,
        ) as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        limiter.enabled = True


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    async with _app_client(db_session, BROWSER_HEADERS) as c:
        yield c


@pytest_asyncio.fixture
async def bare_client(db_session: AsyncSession):
    """No Origin and no CSRF header: for AuthCsrfMiddleware tests."""
    async with _app_client(db_session, {}) as c:
        yield c


@pytest_asyncio.fixture
async def internal_client(db_session: AsyncSession):
    """Like ``client``, but unhandled errors become the app's 500 response."""
    async with _app_client(db_session, BROWSER_HEADERS, raise_errors=False) as c:
        yield c


@pytest_asyncio.fixture
async def sign_in(db_session: AsyncSession):
    """Create a real session for a user (as OTP verify would) and return it."""

    async def _sign_in(user: Users) -> IssuedTokens:
        return await SessionService(db_session).login(user.id)

    return _sign_in


@pytest_asyncio.fixture
async def make_user(db_session: AsyncSession):
    """Users are 'committed' to a SAVEPOINT; the outer rollback removes them."""

    async def _make(*, email_verified: bool = True) -> Users:
        """``email_verified=False`` models a legacy (pre-Phase 1) account."""
        n = uuid.uuid4().int % 10**8
        user = await UserRepository(db_session).create_user(
            phone=f"+2010{n:08d}",
            name="Test User",
            email=f"t{uuid.uuid4().hex[:10]}@example.com",
            email_verified_at=datetime.now(UTC) if email_verified else None,
        )
        await db_session.commit()
        return user

    return _make


@pytest.fixture
def reset_email_breaker():
    """Phase 7.2: both email senders share one Redis circuit breaker, so
    injected provider failures in one test must not open it for the next.
    Synchronous (a sync Redis client on the guarded test URL), so sync and
    async tests can both use it."""
    import redis as sync_redis

    from packly.runtime.email.provider import EMAIL_BREAKER

    client = sync_redis.Redis.from_url(GUARD.redis_url)
    try:
        client.delete(*EMAIL_BREAKER._keys)
        yield
        client.delete(*EMAIL_BREAKER._keys)
    finally:
        client.close()
