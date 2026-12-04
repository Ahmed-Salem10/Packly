"""Test-safety guard: decide, *before any connection exists*, where tests may go.

Rules (all must pass, otherwise ``UnsafeTestConfig`` is raised):

PostgreSQL (``TEST_DATABASE_URL``)
  * mandatory; never falls back to ``DATABASE_URL``
  * driver ``postgresql+asyncpg``
  * database name ends with ``_test``
  * host is local (localhost / 127.0.0.1 / ::1)
  * port is written explicitly
  * not the same server (host + port) as the development ``DATABASE_URL``

Redis (``TEST_REDIS_URL``)
  * mandatory; never falls back to ``REDIS_URL``
  * scheme ``redis://``
  * host is local, port explicit
  * not the same server (host + port) as the development ``REDIS_URL``

Environment (``APP_ENV``)
  * the process environment must leave ``APP_ENV`` unset or set it to ``test``;
    ``tests/__init__.py`` then forces ``APP_ENV=test``

This module must stay free of ``packly`` imports and network I/O. Error
messages never contain passwords or any development URL value.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[1]

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_LOCAL = "<local>"
_PG_DRIVER = "postgresql+asyncpg"
_PG_DEFAULT_PORT = 5432
_REDIS_DEFAULT_PORT = 6379


class UnsafeTestConfig(Exception):
    """The test configuration could point tests at a non-test target."""


@dataclass(frozen=True)
class DbTarget:
    host: str
    port: int
    database: str

    def describe(self) -> str:
        return f"{self.host}:{self.port}/{self.database}"


@dataclass(frozen=True)
class RedisTarget:
    host: str
    port: int
    db: int

    def describe(self) -> str:
        return f"{self.host}:{self.port}/{self.db}"


@dataclass(frozen=True)
class GuardResult:
    db: DbTarget
    redis: RedisTarget
    # Raw URLs may contain passwords: excluded from repr so they never leak
    # into assertion output or logs.
    database_url: str = field(repr=False)
    redis_url: str = field(repr=False)


# ───────────────────────── Settings sources ─────────────────────────
class _TestEnv(BaseSettings):
    """Only TEST_* keys. No alias, no default, no fallback to dev keys."""

    model_config = SettingsConfigDict(
        env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    test_database_url: str | None = None
    test_redis_url: str | None = None


class _DevEnv(BaseSettings):
    """Development URLs, read only to compare host:port. Never printed."""

    model_config = SettingsConfigDict(
        env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    database_url: str | None = None
    redis_url: str | None = None


def load_test_env(env_file: Path | None) -> _TestEnv:
    return _TestEnv(_env_file=env_file)  # type: ignore[call-arg]


def load_dev_env(env_file: Path | None) -> _DevEnv:
    return _DevEnv(_env_file=env_file)  # type: ignore[call-arg]


# ───────────────────────── Helpers ─────────────────────────
def _norm_host(host: str | None) -> str | None:
    if host is None:
        return None
    h = host.strip().strip("[]").lower()
    return _LOCAL if h in LOCAL_HOSTS else h


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


# ───────────────────────── PostgreSQL ─────────────────────────
def _parse_pg(raw: str, label: str):
    try:
        return make_url(raw)
    except (ArgumentError, ValueError):
        # `from None`: SQLAlchemy's message embeds the full URL (password).
        raise UnsafeTestConfig(f"{label} could not be parsed.") from None


def validate_db_url(test_url: str | None, dev_url: str | None) -> DbTarget:
    if _blank(test_url):
        raise UnsafeTestConfig(
            "TEST_DATABASE_URL is required (environment or .env.test). "
            "It never falls back to DATABASE_URL."
        )
    assert test_url is not None
    url = _parse_pg(test_url, "TEST_DATABASE_URL")

    if url.drivername != _PG_DRIVER:
        raise UnsafeTestConfig(f"TEST_DATABASE_URL must use the {_PG_DRIVER} driver.")
    if not url.database or not url.database.endswith("_test"):
        raise UnsafeTestConfig(
            "TEST_DATABASE_URL database name must end with '_test' "
            f"(got {url.database!r})."
        )
    host = _norm_host(url.host)
    if host != _LOCAL:
        raise UnsafeTestConfig(
            f"TEST_DATABASE_URL host must be local; got {url.host!r}."
        )
    if url.port is None:
        raise UnsafeTestConfig("TEST_DATABASE_URL must specify an explicit port.")

    target = DbTarget(host=host, port=url.port, database=url.database)

    if not _blank(dev_url):
        assert dev_url is not None
        dev = _parse_pg(dev_url, "DATABASE_URL (development)")
        dev_server = (_norm_host(dev.host), dev.port or _PG_DEFAULT_PORT)
        if dev_server == (target.host, target.port):
            raise UnsafeTestConfig(
                "TEST_DATABASE_URL points at the same PostgreSQL server "
                f"({target.host}:{target.port}) as DATABASE_URL. "
                "Use the dedicated test server."
            )
    return target


# ───────────────────────── Redis ─────────────────────────
def _parse_redis(raw: str, label: str) -> tuple[str, str | None, int | None, int]:
    try:
        parts = urlsplit(raw.strip())
        port = parts.port  # raises ValueError on a bad port
        path = parts.path.lstrip("/")
        db = int(path) if path else 0
    except ValueError:
        raise UnsafeTestConfig(f"{label} could not be parsed.") from None
    return parts.scheme, parts.hostname, port, db


def validate_redis_url(test_url: str | None, dev_url: str | None) -> RedisTarget:
    if _blank(test_url):
        raise UnsafeTestConfig(
            "TEST_REDIS_URL is required (environment or .env.test). "
            "It never falls back to REDIS_URL."
        )
    assert test_url is not None
    scheme, raw_host, port, db = _parse_redis(test_url, "TEST_REDIS_URL")

    if scheme != "redis":
        raise UnsafeTestConfig("TEST_REDIS_URL must use the redis:// scheme.")
    host = _norm_host(raw_host)
    if host != _LOCAL:
        raise UnsafeTestConfig(f"TEST_REDIS_URL host must be local; got {raw_host!r}.")
    if port is None:
        raise UnsafeTestConfig("TEST_REDIS_URL must specify an explicit port.")

    target = RedisTarget(host=host, port=port, db=db)

    if not _blank(dev_url):
        assert dev_url is not None
        _, dev_host, dev_port, _ = _parse_redis(dev_url, "REDIS_URL (development)")
        if (_norm_host(dev_host), dev_port or _REDIS_DEFAULT_PORT) == (host, port):
            raise UnsafeTestConfig(
                f"TEST_REDIS_URL points at the same Redis server ({host}:{port}) "
                "as REDIS_URL. Use the dedicated test server."
            )
    return target


# ───────────────────────── APP_ENV ─────────────────────────
def validate_app_env(value: str | None) -> None:
    """The test process may only run with APP_ENV unset or exactly 'test'."""
    if value is None or value == "test":
        return
    raise UnsafeTestConfig(
        "APP_ENV is set to a value other than 'test' in the process environment; "
        "tests run only with APP_ENV unset or APP_ENV=test."
    )


# ───────────────────────── EMAIL_PROVIDER ─────────────────────────
def validate_email_provider(value: str | None) -> None:
    """Tests never send real email: only the console provider is allowed.

    ``tests/__init__.py`` then forces EMAIL_PROVIDER=console and clears the
    Resend settings, which also overrides any value in ``.env``.
    """
    if value is None or value.strip().lower() in ("", "console"):
        return
    raise UnsafeTestConfig(
        "EMAIL_PROVIDER is set to a value other than 'console' in the process "
        "environment; tests never send real email."
    )


# ───────────────────────── Entry point ─────────────────────────
def run_guard(project_root: Path = PROJECT_ROOT) -> GuardResult:
    """Validate APP_ENV and TEST_* targets. Reads files only; opens no connection."""
    validate_app_env(os.environ.get("APP_ENV"))
    validate_email_provider(os.environ.get("EMAIL_PROVIDER"))
    test_env = load_test_env(project_root / ".env.test")
    dev_env = load_dev_env(project_root / ".env")

    db = validate_db_url(test_env.test_database_url, dev_env.database_url)
    redis = validate_redis_url(test_env.test_redis_url, dev_env.redis_url)

    assert test_env.test_database_url is not None
    assert test_env.test_redis_url is not None
    return GuardResult(
        db=db,
        redis=redis,
        database_url=test_env.test_database_url.strip(),
        redis_url=test_env.test_redis_url.strip(),
    )
