"""Backend for the browser end-to-end tests (Step 2.2; design 14.7, D27).

Targets are derived from the TEST targets validated by the test-safety guard
(``import tests`` runs it exactly as pytest does), changing only:

* the database name, to ``packly_e2e`` on the same (test) PostgreSQL server;
* the Redis logical database number, to ``E2E_REDIS_DB`` on the same (test)
  Redis server.

``prepare`` gives every run a clean database (approved 2026-12-05, replacing
the downgrade-based reset of design 14.7, which the append-only audit trail
and the Phase 1 migration refuse once data exists): it drops and recreates
exactly ``packly_e2e`` and upgrades it to head. Guards, each failing closed:

* the test guard validates the TEST targets (local host, explicit port, name
  ending in ``_test``, not the development server);
* the target name must be exactly ``packly_e2e`` (a constant, never input or a
  pattern), and is never the validated test database;
* the DROP and CREATE are issued over a connection to the validated test
  database (the maintenance connection), never to the target itself; that
  database is only connected to, never changed;
* if any other session is connected to ``packly_e2e`` the run is refused: no
  session is terminated and ``WITH (FORCE)`` is never used (PostgreSQL's own
  DROP also refuses while a session is connected).

The Redis database ``E2E_REDIS_DB`` is not cleared: it holds only expiring
limit counters keyed by per-email hashes and user ids, and every run uses
fresh addresses and, after the recreate, fresh user ids.

No other database is created, modified or dropped. Nothing here prints a URL,
a password or a setting value: only ``host:port/db`` descriptions.

Usage (from ``packly/``)::

    uv run python scripts/e2e_server.py prepare    # drop and recreate packly_e2e; upgrade head
    uv run python scripts/e2e_server.py serve --port 8100 --origin https://localhost:5443 \\
        --outbox DIR --log-file FILE [--access-ttl SECONDS] \\
        [--rfq-min-deadline-seconds SECONDS]
    uv run python scripts/e2e_server.py seed-membership --org-id UUID \\
        --email ADDRESS --role member|viewer
    uv run python scripts/e2e_server.py seed-staff --email ADDRESS --role member|viewer
    uv run python scripts/e2e_server.py seed-verified-factory --org-id UUID

``seed-membership`` (Step 2.5 design 15.6, U1) is TEST-ONLY: it adds one
member or viewer to an existing buyer or factory organization in
``packly_e2e``, for browser tests that need a second member before
invitations exist (Step 2.6). It runs the same ``_targets()`` guard, then
requires ``current_database()`` to be exactly ``packly_e2e`` at the migration
head, and in ONE transaction, in the application's lock order: locks the
organization row, refuses a staff organization or one without an owner,
requires an existing verified user, refuses an existing membership, and
inserts exactly one row. It never creates users or organizations, never
changes a role, never grants ``owner``, writes no audit event and prints only
two fixed lines. Every refusal exits with status 3 and changes nothing. No
HTTP route exists for it and nothing under ``src/packly`` imports it.

``seed-staff`` (Step 2.7 design 8, S8) is TEST-ONLY as well, for E8: with
the same guards, in ONE transaction, it makes an existing verified user a
staff ``member`` or ``viewer`` of ``packly_e2e``'s staff organization,
creating that organization (named "Packly e2e") if it does not exist yet. It
never grants ``owner``, never changes a role, refuses an existing membership,
writes no audit event and prints two fixed lines; refusals exit 3. Nothing
under ``src/packly`` imports it; the production path is the audited
``packly.cli.bootstrap_staff`` plus the staff organization's endpoints.

``serve`` runs uvicorn with APP_ENV=test, the outbox email sender (O8), the
secure ``__Host-`` cookie, and the IP rate limiters switched off (the e2e
suite signs in many fresh users from 127.0.0.1; the limits themselves are
covered by pytest). Application logs go to ``--log-file`` so tests can check
for security events such as ``auth.refresh_reuse``.
"""

import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
E2E_DATABASE = "packly_e2e"
E2E_REDIS_DB = 14
EXPECTED_URL_ATTRIBUTE = "packly_expected_database_url"  # migrations/env.py


def _fail(message: str) -> "SystemExit":
    sys.stderr.write(f"e2e_server: {message}\n")
    return SystemExit(3)


class E2ERefused(Exception):
    """A lifecycle guard refused; ``main`` exits with status 3, nothing changed."""


def _targets() -> tuple[str, str, str]:
    """Run the test guard; return (e2e database URL, e2e Redis URL, description)."""
    if any(n == "packly" or n.startswith("packly.") for n in sys.modules):
        raise _fail("packly imported before the guard; refusing.")
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        import tests  # runs the guard (validates TEST_* targets, sets APP_ENV=test)
    except Exception as exc:  # noqa: BLE001
        raise _fail(f"refused by the test guard ({type(exc).__name__}).") from None

    from sqlalchemy.engine import make_url

    test_db = make_url(tests.GUARD.database_url)
    try:
        e2e_db = make_url(e2e_database_url(tests.GUARD.database_url))
    except E2ERefused as exc:
        raise _fail(str(exc)) from None

    redis = urlsplit(tests.GUARD.redis_url)
    current = (redis.path or "/0").lstrip("/") or "0"
    if not current.isdigit() or int(current) == E2E_REDIS_DB:
        raise _fail("the test Redis already uses the end-to-end database number.")
    e2e_redis = urlunsplit(redis._replace(path=f"/{E2E_REDIS_DB}"))

    where = f"{test_db.host}:{test_db.port}/{E2E_DATABASE}, redis db {E2E_REDIS_DB}"
    return e2e_db.render_as_string(hide_password=False), e2e_redis, where


def _point_settings_at(db_url: str, redis_url: str, extra: dict[str, str]) -> None:
    os.environ["DATABASE_URL"] = db_url
    os.environ["REDIS_URL"] = redis_url
    os.environ.update(extra)
    from packly.core.config import get_settings

    settings = get_settings()
    if settings.app_env != "test" or settings.database_url != db_url:
        raise _fail("settings do not resolve to the end-to-end targets; refusing.")
    if settings.redis_url != redis_url:
        raise _fail("Redis target differs from the end-to-end one; refusing.")


def e2e_database_url(validated_test_db_url: str) -> str:
    """The end-to-end URL: the validated test URL with only the name changed.

    Pure (no I/O). Refuses unless the source is a ``*_test`` database and the
    result is exactly ``packly_e2e``, a different database from the source.
    """
    from sqlalchemy.engine import make_url

    source = make_url(validated_test_db_url)
    if not (source.database or "").endswith("_test"):
        raise E2ERefused("the validated test database name does not end with _test.")
    target = source.set(database=E2E_DATABASE)
    if target.database != "packly_e2e" or target.database == source.database:
        raise E2ERefused(
            "the end-to-end database must be exactly packly_e2e; refusing."
        )
    return target.render_as_string(hide_password=False)


async def recreate_e2e_database(maintenance_url: str, target: str) -> None:
    """Drop and recreate exactly ``packly_e2e`` over the maintenance connection.

    ``maintenance_url`` is the validated test database: connected to, never
    changed. Refuses (``E2ERefused``, nothing dropped) if ``target`` is not
    exactly ``packly_e2e``, if the maintenance database is not a ``*_test``
    database or is the target, or if any other session is connected to the
    target. Never terminates a session; never uses ``WITH (FORCE)``.
    """
    import sqlalchemy as sa
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.ext.asyncio import create_async_engine

    if target != E2E_DATABASE or target != "packly_e2e":
        raise E2ERefused(
            "the end-to-end database must be exactly packly_e2e; refusing."
        )
    maintenance = make_url(maintenance_url).database or ""
    if maintenance == target or not maintenance.endswith("_test"):
        raise E2ERefused(
            "the maintenance connection must be the validated test database."
        )

    engine = create_async_engine(maintenance_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            others = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = :n AND pid <> pg_backend_pid()"
                ),
                {"n": target},
            )
            if others:
                raise E2ERefused(
                    f"{others} other session(s) connected to {target}; refusing "
                    "(stop the end-to-end server or client and retry)."
                )
            # Fixed identifier (checked above); never built from input.
            try:
                await conn.execute(sa.text('DROP DATABASE IF EXISTS "packly_e2e"'))
            except DBAPIError as exc:
                # 55006 object_in_use: a session connected between the check
                # and the DROP. PostgreSQL refused; nothing was dropped.
                if getattr(exc.orig, "sqlstate", None) != "55006":
                    raise
                raise E2ERefused(
                    f"{target} is in use by another session; refusing."
                ) from None
            await conn.execute(sa.text('CREATE DATABASE "packly_e2e"'))
    finally:
        await engine.dispose()


SEED_ROLES = ("member", "viewer")  # never owner: the owner set never changes


def seed_arguments(org_id: str, email: str, role: str) -> tuple[uuid.UUID, str, str]:
    """Validate ``seed-membership`` arguments (pure; raises ``E2ERefused``).

    Call only after ``_targets()``: the email rule is the application's own
    (``_EmailMixin``: ASCII only, trimmed, lower case).
    """
    if role not in SEED_ROLES:
        raise E2ERefused("--role must be member or viewer; refusing.")
    try:
        org_uuid = uuid.UUID(org_id)
    except ValueError:
        raise E2ERefused("--org-id must be a UUID; refusing.") from None

    from pydantic import ValidationError

    from packly.modules.identity.schemas import _EmailMixin

    try:
        normalized = _EmailMixin(email=email).email
    except ValidationError:
        raise E2ERefused("--email is not a valid ASCII address; refusing.") from None
    return org_uuid, normalized, role


def _migration_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    if head is None:
        raise E2ERefused("no migration head found; refusing.")
    return head


async def seed_membership(
    db_url: str, org_id: uuid.UUID, email: str, role: str
) -> None:
    """Insert one membership in ``packly_e2e`` (design 15.6); refuses with
    ``E2ERefused`` (rolled back, nothing written) on any failed guard."""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from packly.modules.identity.models import Memberships, MembershipType

    head = _migration_head()
    engine = create_async_engine(db_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            current = await conn.scalar(sa.text("SELECT current_database()"))
            if current != "packly_e2e":
                raise E2ERefused("connected database is not packly_e2e; refusing.")
            version = await conn.scalar(
                sa.text("SELECT version_num FROM alembic_version")
            )
            if version != head:
                raise E2ERefused("packly_e2e is not at the migration head; refusing.")
            await conn.rollback()

            async with conn.begin():
                # The application's lock order: the organization row first.
                org_type = await conn.scalar(
                    sa.text("SELECT type FROM organizations WHERE id = :o FOR UPDATE"),
                    {"o": org_id},
                )
                if org_type is None:
                    raise E2ERefused("organization not found; refusing.")
                if org_type not in ("buyer", "factory"):
                    raise E2ERefused(
                        "organization is not a buyer or factory; refusing."
                    )
                owners = await conn.scalar(
                    sa.text(
                        "SELECT count(*) FROM memberships"
                        " WHERE organization_id = :o AND role = 'owner'"
                    ),
                    {"o": org_id},
                )
                if not owners:
                    raise E2ERefused("organization has no owner; refusing.")
                user_id = await conn.scalar(
                    sa.text(
                        "SELECT id FROM users WHERE lower(email) = :e"
                        " AND email_verified_at IS NOT NULL"
                    ),
                    {"e": email},
                )
                if user_id is None:
                    raise E2ERefused("no verified user with that email; refusing.")
                existing = await conn.scalar(
                    sa.text(
                        "SELECT 1 FROM memberships"
                        " WHERE organization_id = :o AND user_id = :u"
                    ),
                    {"o": org_id, "u": user_id},
                )
                if existing:
                    raise E2ERefused("user is already a member; refusing.")
                inserted = await conn.execute(
                    sa.insert(Memberships.__table__)
                    .values(
                        user_id=user_id,
                        organization_id=org_id,
                        role=MembershipType(role),
                    )
                    .returning(Memberships.__table__.c.id)
                )
                if len(inserted.all()) != 1:
                    raise E2ERefused("membership was not inserted; refusing.")
    finally:
        await engine.dispose()


async def seed_staff(db_url: str, email: str, role: str) -> None:
    """Make a verified user staff member/viewer in ``packly_e2e`` (S8), or
    owner through the separate ``seed-staff-owner`` command (Step 4.7)."""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from packly.modules.identity.models import (
        Memberships,
        MembershipType,
        Organizations,
        OrgType,
    )

    head = _migration_head()
    engine = create_async_engine(db_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            current = await conn.scalar(sa.text("SELECT current_database()"))
            if current != "packly_e2e":
                raise E2ERefused("connected database is not packly_e2e; refusing.")
            version = await conn.scalar(
                sa.text("SELECT version_num FROM alembic_version")
            )
            if version != head:
                raise E2ERefused("packly_e2e is not at the migration head; refusing.")
            await conn.rollback()

            async with conn.begin():
                user_id = await conn.scalar(
                    sa.text(
                        "SELECT id FROM users WHERE lower(email) = :e"
                        " AND email_verified_at IS NOT NULL"
                    ),
                    {"e": email},
                )
                if user_id is None:
                    raise E2ERefused("no verified user with that email; refusing.")
                org_id = await conn.scalar(
                    sa.text(
                        "SELECT id FROM organizations WHERE type = 'staff' FOR UPDATE"
                    )
                )
                if org_id is None:
                    org_id = await conn.scalar(
                        sa.insert(Organizations.__table__)
                        .values(id=uuid.uuid4(), name="Packly e2e", type=OrgType.staff)
                        .returning(Organizations.__table__.c.id)
                    )
                existing = await conn.scalar(
                    sa.text(
                        "SELECT 1 FROM memberships"
                        " WHERE organization_id = :o AND user_id = :u"
                    ),
                    {"o": org_id, "u": user_id},
                )
                if existing:
                    raise E2ERefused("user is already staff; refusing.")
                await conn.execute(
                    sa.insert(Memberships.__table__).values(
                        user_id=user_id,
                        organization_id=org_id,
                        role=MembershipType(role),
                    )
                )
    finally:
        await engine.dispose()


async def seed_unmapped(db_url: str, text: str) -> None:
    """Insert one unclaimed legacy factory (no organization, no governorate)
    and its unmatched governorate text in ``packly_e2e`` (Step 4.7: staff map
    an unmapped value, as after the M2 migration)."""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from packly.modules.catalog.models import Factory, FactoryKind
    from packly.modules.catalog.vocabulary.models import LegacyValue

    head = _migration_head()
    engine = create_async_engine(db_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            current = await conn.scalar(sa.text("SELECT current_database()"))
            if current != "packly_e2e":
                raise E2ERefused("connected database is not packly_e2e; refusing.")
            version = await conn.scalar(
                sa.text("SELECT version_num FROM alembic_version")
            )
            if version != head:
                raise E2ERefused("packly_e2e is not at the migration head; refusing.")
            await conn.rollback()

            async with conn.begin():
                factory_id = uuid.uuid4()
                await conn.execute(
                    sa.insert(Factory).values(
                        id=factory_id,
                        name="مصنع قديم بلا منشأة",
                        # Unique per seed: factory phones are unique.
                        wa_phone=f"+2010{factory_id.int % 10**8:08d}",
                        kind=FactoryKind.factory,
                    )
                )
                await conn.execute(
                    sa.insert(LegacyValue).values(
                        id=uuid.uuid4(),
                        source_table="factories",
                        source_column="governorate",
                        row_id=factory_id,
                        original_text=text,
                        result="unmatched",
                    )
                )
    finally:
        await engine.dispose()


async def seed_verified_factory(db_url: str, org_id: uuid.UUID) -> None:
    """Verify and list one factory organization of ``packly_e2e`` with a
    ``migrated`` grant (Phase 5, Step 5.2: browser tests invite a verified factory without
    walking the whole staff review, which Phase 4's specs already cover). The
    organization must be a factory with a profile and not verified yet."""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    head = _migration_head()
    engine = create_async_engine(db_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            current = await conn.scalar(sa.text("SELECT current_database()"))
            if current != "packly_e2e":
                raise E2ERefused("connected database is not packly_e2e; refusing.")
            version = await conn.scalar(
                sa.text("SELECT version_num FROM alembic_version")
            )
            if version != head:
                raise E2ERefused("packly_e2e is not at the migration head; refusing.")
            await conn.rollback()

            async with conn.begin():
                row = (
                    await conn.execute(
                        sa.text(
                            "SELECT o.type, o.verified, f.id AS profile"
                            " FROM organizations o LEFT JOIN factories f"
                            " ON f.org_id = o.id WHERE o.id = :o FOR UPDATE OF o"
                        ),
                        {"o": org_id},
                    )
                ).one_or_none()
                if row is None or row.type != "factory" or row.profile is None:
                    raise E2ERefused("not a factory with a profile; refusing.")
                if row.verified:
                    raise E2ERefused("the factory is already verified; refusing.")
                grant_id = uuid.uuid4()
                await conn.execute(
                    sa.text(
                        "INSERT INTO verification_grants (id, organization_id, kind,"
                        " granted_seq, active) VALUES (:g, :o, 'migrated',"
                        " (SELECT verification_seq + 1 FROM organizations"
                        "  WHERE id = :o), true)"
                    ),
                    {"g": grant_id, "o": org_id},
                )
                await conn.execute(
                    sa.text(
                        "UPDATE organizations SET verified = true,"
                        " verification_grant_id = :g,"
                        " verification_seq = verification_seq + 1 WHERE id = :o"
                    ),
                    {"g": grant_id, "o": org_id},
                )
                # Listed as well (implementation plan, Step 5.2), so a buyer
                # can find and invite it at once.
                await conn.execute(
                    sa.text(
                        "UPDATE factories SET rfq_listing = true,"
                        " rfq_listing_changed_at = clock_timestamp()"
                        " WHERE org_id = :o"
                    ),
                    {"o": org_id},
                )
    finally:
        await engine.dispose()


def _alembic(db_url: str, *steps: tuple[str, str]) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes[EXPECTED_URL_ATTRIBUTE] = db_url
    for action, target in steps:
        getattr(command, action)(cfg, target)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="e2e_server")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8100)
    serve.add_argument("--origin", required=True)
    serve.add_argument("--outbox", required=True)
    serve.add_argument("--log-file", required=True)
    serve.add_argument("--access-ttl", type=int, default=900)
    serve.add_argument("--rfq-min-deadline-seconds", type=int, default=3600)
    serve.add_argument(
        "--factory-suggestions",
        action="store_true",
        help="turn the Phase 6A factory suggestions flag on (packly_e2e only)",
    )
    # Strings here: every value is validated after the guard (exit 3).
    seed = sub.add_parser("seed-membership")
    seed.add_argument("--org-id", required=True)
    seed.add_argument("--email", required=True)
    seed.add_argument("--role", required=True)
    staff = sub.add_parser("seed-staff")
    staff.add_argument("--email", required=True)
    staff.add_argument("--role", required=True)
    # A separate, explicit command (Step 4.7): `seed-staff` never grants owner.
    staff_owner = sub.add_parser("seed-staff-owner")
    staff_owner.add_argument("--email", required=True)
    unmapped = sub.add_parser("seed-unmapped")
    unmapped.add_argument("--text", required=True)
    verified = sub.add_parser("seed-verified-factory")
    verified.add_argument("--org-id", required=True)
    args = parser.parse_args(argv)

    db_url, redis_url, where = _targets()
    if args.cmd == "seed-staff":
        database_only = where.split(", ")[0]
        sys.stderr.write(f"e2e_server: seed-staff on {database_only}\n")
        _point_settings_at(db_url, redis_url, {})
        try:
            _, email, role = seed_arguments(
                str(uuid.UUID(int=0)), args.email, args.role
            )
            asyncio.run(seed_staff(db_url, email, role))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write("e2e_server: 1 staff membership seeded\n")
        return 0
    if args.cmd == "seed-staff-owner":
        # Only for owner-only staff screens in the browser tests (vocabulary
        # mapping). packly_e2e only, a verified user who is not staff yet;
        # the email rule is seed_arguments' own.
        database_only = where.split(", ")[0]
        sys.stderr.write(f"e2e_server: seed-staff-owner on {database_only}\n")
        _point_settings_at(db_url, redis_url, {})
        try:
            _, email, _ = seed_arguments(str(uuid.UUID(int=0)), args.email, "member")
            asyncio.run(seed_staff(db_url, email, "owner"))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write("e2e_server: 1 staff owner seeded\n")
        return 0
    if args.cmd == "seed-unmapped":
        database_only = where.split(", ")[0]
        sys.stderr.write(f"e2e_server: seed-unmapped on {database_only}\n")
        _point_settings_at(db_url, redis_url, {})
        text = args.text.strip()
        if not 1 <= len(text) <= 200:
            raise _fail("--text must be 1-200 characters; refusing.")
        try:
            asyncio.run(seed_unmapped(db_url, text))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write("e2e_server: 1 unmapped value seeded\n")
        return 0
    if args.cmd == "seed-verified-factory":
        database_only = where.split(", ")[0]
        sys.stderr.write(f"e2e_server: seed-verified-factory on {database_only}\n")
        _point_settings_at(db_url, redis_url, {})
        try:
            org_id = uuid.UUID(args.org_id)
        except ValueError:
            raise _fail("--org-id must be a UUID; refusing.") from None
        try:
            asyncio.run(seed_verified_factory(db_url, org_id))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write("e2e_server: 1 factory verified\n")
        return 0
    if args.cmd == "seed-membership":
        database_only = where.split(", ")[0]
        sys.stderr.write(f"e2e_server: seed-membership on {database_only}\n")
        _point_settings_at(db_url, redis_url, {})
        try:
            org_id, email, role = seed_arguments(args.org_id, args.email, args.role)
            asyncio.run(seed_membership(db_url, org_id, email, role))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write("e2e_server: 1 membership seeded\n")
        return 0

    sys.stderr.write(f"e2e_server: {args.cmd} on {where}\n")

    if args.cmd == "prepare":
        import tests

        try:
            asyncio.run(recreate_e2e_database(tests.GUARD.database_url, E2E_DATABASE))
        except E2ERefused as exc:
            raise _fail(str(exc)) from None
        sys.stderr.write(f"e2e_server: {E2E_DATABASE} dropped and recreated\n")
        _point_settings_at(db_url, redis_url, {})
        _alembic(db_url, ("upgrade", "head"))
        return 0

    if not args.origin.startswith("https://"):
        raise _fail("--origin must be an https origin (secure __Host- cookie).")
    log = open(args.log_file, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    sys.stdout = log  # structlog's PrintLogger writes to sys.stdout
    _point_settings_at(
        db_url,
        redis_url,
        {
            "EMAIL_PROVIDER": "outbox",
            "EMAIL_OUTBOX_DIR": args.outbox,
            "AUTH_ALLOWED_ORIGINS": args.origin,
            "AUTH_COOKIE_SECURE": "true",
            "ACCESS_TOKEN_EXPIRE_SECONDS": str(args.access_ttl),
            # Phase 5, Step 5.5 (test plan section 9, B-D): a reachable
            # deadline in the browser. Settings refuse any value but 3600
            # outside APP_ENV=test.
            "RFQ_MIN_DEADLINE_SECONDS": str(args.rfq_min_deadline_seconds),
            # Phase 6A.6: the suggestions panel in the browser tests. Off
            # unless asked; never set outside this test server.
            "PACKLY_FACTORY_SUGGESTIONS_ENABLED": (
                "true" if args.factory_suggestions else "false"
            ),
        },
    )
    import uvicorn

    from packly.core.ratelimit import limiter
    from packly.main import app

    limiter.enabled = False
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
