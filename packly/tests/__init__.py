"""Test package. Importing it runs the test-safety guard, exactly once.

Python executes this file before ANY module under ``tests/`` is imported,
including ``tests/conftest.py``, and also under ``pytest --noconftest``, where
conftest is skipped but every test module is still imported as ``tests.<name>``.

Order (must not change):
1. refuse to continue if ``packly`` was already imported (its settings, engine
   and Redis client could already be bound to development targets);
2. ``run_guard()`` validates APP_ENV (unset or ``test``) and
   TEST_DATABASE_URL / TEST_REDIS_URL (no I/O);
3. immediately after success, APP_ENV=test and DATABASE_URL / REDIS_URL are
   written to the process environment, so every later ``packly`` import uses
   the test environment and the test targets. EMAIL_PROVIDER is forced to
   ``console`` and the Resend settings are cleared (process environment wins
   over ``.env``), so no test can send real email. The browser-auth settings
   are pinned to the test values (design 14.6), so a developer's ``.env``
   cannot change what the tests exercise.

This file must never import ``packly``. ``tests._safety`` imports only the
standard library, pydantic-settings and SQLAlchemy, and nothing from ``tests``,
so there is no circular import.
"""

import os
import sys

from tests._safety import GuardResult, UnsafeTestConfig, run_guard

if any(name == "packly" or name.startswith("packly.") for name in sys.modules):
    raise UnsafeTestConfig(
        "packly was imported before the test-safety guard ran; refusing to run."
    )

GUARD: GuardResult = run_guard()  # raises UnsafeTestConfig on any unsafe target

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = GUARD.database_url
os.environ["REDIS_URL"] = GUARD.redis_url
os.environ["EMAIL_PROVIDER"] = "console"
os.environ["RESEND_API_KEY"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["AUTH_ALLOWED_ORIGINS"] = "https://test"
os.environ["AUTH_COOKIE_SECURE"] = "true"
os.environ["SESSION_REFRESH_RECOVERY_SECONDS"] = "30"
os.environ["SESSION_ABSOLUTE_DAYS"] = "30"
os.environ["SESSION_IDLE_DAYS"] = "7"
