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
        --outbox DIR --log-file FILE [--access-ttl SECONDS]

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
    args = parser.parse_args(argv)

    db_url, redis_url, where = _targets()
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
