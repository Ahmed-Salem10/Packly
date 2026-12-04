"""Run Alembic against the validated TEST database only.

For CI and local test runs. This is deliberately not a general migration tool:
development and production migrations use ``alembic upgrade head`` directly.

Order (each step fails closed, before any engine is created):

1. Accept only the exact invocations in ``ALLOWED``.
2. ``import tests`` runs the existing test-safety guard (``tests/__init__.py``):
   it validates APP_ENV and TEST_DATABASE_URL / TEST_REDIS_URL, then sets
   APP_ENV=test, DATABASE_URL and REDIS_URL in this process. No rule is
   duplicated here.
3. The application settings must resolve to exactly the guard's targets.
4. Alembic runs in this same process, with the validated URL passed as the
   ``packly_expected_database_url`` attribute; ``migrations/env.py`` refuses
   to continue if the URL it selects is different.

Never prints a URL, a password or a connection string: only ``host:port/db``.

Usage (from ``packly/``)::

    python scripts/migrate_test_db.py upgrade head
    python scripts/migrate_test_db.py upgrade head --sql   # offline, no connection
    python scripts/migrate_test_db.py downgrade base       # fresh CI database only
    python scripts/migrate_test_db.py check
    python scripts/migrate_test_db.py current
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Must match EXPECTED_URL_ATTRIBUTE in migrations/env.py (covered by tests).
EXPECTED_URL_ATTRIBUTE = "packly_expected_database_url"

ALLOWED: frozenset[tuple[str, ...]] = frozenset(
    {
        ("upgrade", "head"),
        ("upgrade", "head", "--sql"),
        ("downgrade", "base"),
        ("check",),
        ("current",),
    }
)

EXIT_USAGE = 2
EXIT_UNSAFE = 3


def _fail(message: str, code: int) -> int:
    sys.stderr.write(f"migrate_test_db: {message}\n")
    return code


def main(argv: list[str]) -> int:
    args = tuple(argv)
    if args not in ALLOWED:
        allowed = "; ".join(" ".join(a) for a in sorted(ALLOWED))
        return _fail(f"unsupported invocation. Allowed: {allowed}.", EXIT_USAGE)

    # The `tests` package lives in PROJECT_ROOT, whatever the working directory.
    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        import tests  # runs the guard; must precede any packly import
    except Exception as exc:  # noqa: BLE001
        safety = sys.modules.get("tests._safety")
        if safety is not None and isinstance(exc, safety.UnsafeTestConfig):
            # Guard messages never contain URLs or credentials.
            return _fail(f"refused by the test guard: {exc}", EXIT_UNSAFE)
        return _fail(f"test guard failed ({type(exc).__name__}).", EXIT_UNSAFE)

    guard = tests.GUARD

    from packly.core.config import get_settings

    settings = get_settings()
    if settings.app_env != "test":
        return _fail("APP_ENV is not 'test'; refusing.", EXIT_UNSAFE)
    if settings.database_url != guard.database_url:
        return _fail("database target differs from the validated one.", EXIT_UNSAFE)
    if settings.redis_url != guard.redis_url:
        return _fail("Redis target differs from the validated one.", EXIT_UNSAFE)

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes[EXPECTED_URL_ATTRIBUTE] = guard.database_url

    sys.stderr.write(f"migrate_test_db: {' '.join(args)} on {guard.db.describe()}\n")
    match args:
        case ("upgrade", "head"):
            command.upgrade(cfg, "head")
        case ("upgrade", "head", "--sql"):
            command.upgrade(cfg, "head", sql=True)
        case ("downgrade", "base"):
            command.downgrade(cfg, "base")
        case ("check",):
            command.check(cfg)
        case ("current",):
            command.current(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
