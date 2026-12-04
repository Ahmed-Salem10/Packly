"""Tests for the test-safety guard.

Every URL here is fabricated. Nothing in this module opens a socket: the unit
tests call pure functions, and the subprocess tests run a DB-free test file
(tests/test_phone.py) so even a broken guard could not cause a connection.
"""

import os
import subprocess
import sys

import pytest

from tests._safety import (
    PROJECT_ROOT,
    DbTarget,
    GuardResult,
    RedisTarget,
    UnsafeTestConfig,
    load_test_env,
    validate_app_env,
    validate_db_url,
    validate_email_provider,
    validate_redis_url,
)

SECRET = "S3CRET-sentinel-pw"
PG_OK = f"postgresql+asyncpg://u:{SECRET}@localhost:5434/packly_test"
PG_DEV = f"postgresql+asyncpg://u:{SECRET}@localhost:5433/packly"
REDIS_OK = "redis://localhost:6380/0"
REDIS_DEV = "redis://localhost:6379/0"


# ───────────────────────── PostgreSQL rules ─────────────────────────
def test_db_valid():
    assert validate_db_url(PG_OK, PG_DEV) == DbTarget("<local>", 5434, "packly_test")


@pytest.mark.parametrize("missing", [None, "", "   "])
def test_db_missing_is_rejected(missing):
    with pytest.raises(UnsafeTestConfig, match="TEST_DATABASE_URL is required"):
        validate_db_url(missing, PG_DEV)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        (f"postgresql://u:{SECRET}@localhost:5434/packly_test", "driver"),
        (f"postgresql+psycopg://u:{SECRET}@localhost:5434/packly_test", "driver"),
        (f"postgresql+asyncpg://u:{SECRET}@localhost:5434/packly", "_test"),
        (f"postgresql+asyncpg://u:{SECRET}@localhost:5434/test_packly", "_test"),
        (f"postgresql+asyncpg://u:{SECRET}@localhost:5434/", "_test"),
        (f"postgresql+asyncpg://u:{SECRET}@db.example.com:5434/x_test", "local"),
        (f"postgresql+asyncpg://u:{SECRET}@10.0.0.5:5434/x_test", "local"),
        (f"postgresql+asyncpg://u:{SECRET}@localhost/x_test", "explicit port"),
        ("not a url at all", "could not be parsed"),
    ],
)
def test_db_invalid_is_rejected(url, reason):
    with pytest.raises(UnsafeTestConfig, match=reason) as exc:
        validate_db_url(url, PG_DEV)
    assert SECRET not in str(exc.value)


@pytest.mark.parametrize(
    "dev",
    [
        f"postgresql+asyncpg://app:{SECRET}@localhost:5434/packly",
        f"postgresql+asyncpg://app:{SECRET}@127.0.0.1:5434/packly",
        f"postgresql+asyncpg://app:{SECRET}@[::1]:5434/other",
    ],
)
def test_db_same_server_as_dev_is_rejected(dev):
    with pytest.raises(UnsafeTestConfig, match="same PostgreSQL server") as exc:
        validate_db_url(PG_OK, dev)
    assert SECRET not in str(exc.value)


def test_db_dev_default_port_counts_as_5432():
    test = f"postgresql+asyncpg://u:{SECRET}@localhost:5432/packly_test"
    dev = f"postgresql+asyncpg://u:{SECRET}@localhost/packly"
    with pytest.raises(UnsafeTestConfig, match="same PostgreSQL server"):
        validate_db_url(test, dev)


@pytest.mark.parametrize("dev", [None, ""])
def test_db_without_dev_url_passes(dev):
    assert validate_db_url(PG_OK, dev).database == "packly_test"


def test_db_unparseable_dev_url_is_rejected_without_leaking():
    with pytest.raises(UnsafeTestConfig, match="could not be parsed") as exc:
        validate_db_url(PG_OK, f"::{SECRET}::")
    assert SECRET not in str(exc.value)


# ───────────────────────── Redis rules ─────────────────────────
def test_redis_valid():
    assert validate_redis_url(REDIS_OK, REDIS_DEV) == RedisTarget("<local>", 6380, 0)


@pytest.mark.parametrize("missing", [None, "", "  "])
def test_redis_missing_is_rejected(missing):
    with pytest.raises(UnsafeTestConfig, match="TEST_REDIS_URL is required"):
        validate_redis_url(missing, REDIS_DEV)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("rediss://localhost:6380/0", "redis:// scheme"),
        ("http://localhost:6380/0", "redis:// scheme"),
        ("redis://cache.example.com:6380/0", "local"),
        ("redis://localhost/0", "explicit port"),
        ("redis://localhost:notaport/0", "could not be parsed"),
        ("redis://localhost:6380/abc", "could not be parsed"),
    ],
)
def test_redis_invalid_is_rejected(url, reason):
    with pytest.raises(UnsafeTestConfig, match=reason):
        validate_redis_url(url, REDIS_DEV)


@pytest.mark.parametrize(
    "dev", ["redis://localhost:6380/5", "redis://127.0.0.1:6380", "redis://[::1]:6380"]
)
def test_redis_same_server_as_dev_is_rejected(dev):
    with pytest.raises(UnsafeTestConfig, match="same Redis server"):
        validate_redis_url(REDIS_OK, dev)


def test_redis_dev_default_port_counts_as_6379():
    with pytest.raises(UnsafeTestConfig, match="same Redis server"):
        validate_redis_url("redis://localhost:6379/1", "redis://localhost")


def test_redis_password_never_in_message():
    with pytest.raises(UnsafeTestConfig) as exc:
        validate_redis_url(f"redis://:{SECRET}@cache.example.com:6380/0", None)
    assert SECRET not in str(exc.value)


# ───────────────────────── No fallback to dev keys ─────────────────────────
def test_test_env_never_falls_back_to_dev_keys(monkeypatch, tmp_path):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("TEST_REDIS_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", PG_DEV)
    monkeypatch.setenv("REDIS_URL", REDIS_DEV)
    env_file = tmp_path / ".env.test"
    env_file.write_text(f"DATABASE_URL={PG_DEV}\nREDIS_URL={REDIS_DEV}\n")

    env = load_test_env(env_file)

    assert env.test_database_url is None
    assert env.test_redis_url is None


def test_guard_result_repr_hides_urls():
    result = GuardResult(
        db=DbTarget("<local>", 5434, "packly_test"),
        redis=RedisTarget("<local>", 6380, 0),
        database_url=PG_OK,
        redis_url=REDIS_OK,
    )
    assert SECRET not in repr(result)


# ───────────────────────── APP_ENV rule ─────────────────────────
@pytest.mark.parametrize("value", [None, "test"])
def test_app_env_unset_or_test_passes(value):
    validate_app_env(value)


@pytest.mark.parametrize("value", ["production", "development", "", "TEST", " test"])
def test_app_env_other_values_are_rejected(value):
    with pytest.raises(UnsafeTestConfig, match="APP_ENV is set to a value other"):
        validate_app_env(value)


# ───────────────────────── EMAIL_PROVIDER rule ─────────────────────────
@pytest.mark.parametrize("value", [None, "", "console", "Console "])
def test_email_provider_unset_or_console_passes(value):
    validate_email_provider(value)


@pytest.mark.parametrize("value", ["resend", "RESEND", " resend", "smtp"])
def test_email_provider_other_values_are_rejected(value):
    with pytest.raises(UnsafeTestConfig, match="EMAIL_PROVIDER is set to a value"):
        validate_email_provider(value)


def test_tests_run_with_the_console_provider_and_no_resend_settings():
    """Forced by tests/__init__.py; the process environment beats .env."""
    from packly.core.config import get_settings
    from packly.modules.identity.email_sender import (
        ConsoleEmailSender,
        get_email_sender,
    )

    assert os.environ["EMAIL_PROVIDER"] == "console"
    assert os.environ["RESEND_API_KEY"] == ""
    settings = get_settings()
    assert settings.email_provider == "console"
    assert isinstance(get_email_sender(), ConsoleEmailSender)


# ───────────────────────── Real conftest, in a subprocess ─────────────────
def _run_child(*pytest_args: str, **overrides: str) -> subprocess.CompletedProcess[str]:
    """Run a DB-free test file under the real guard with fabricated URLs.

    Every URL variable is set explicitly, so the developer's .env/.env.test
    values are never used (environment variables take precedence).
    """
    # APP_ENV is stripped too: the child's guard sees it unset and sets "test".
    strip = {
        "APP_ENV",
        "DATABASE_URL",
        "REDIS_URL",
        "TEST_DATABASE_URL",
        "TEST_REDIS_URL",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() not in strip}
    env.update(
        DATABASE_URL=PG_DEV,
        REDIS_URL=REDIS_DEV,
        TEST_DATABASE_URL=PG_OK,
        TEST_REDIS_URL=REDIS_OK,
        JWT_SECRET_KEY="child-jwt-not-a-secret",
        OTP_SECRET_KEY="child-otp-not-a-secret",
    )
    env.update(overrides)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_phone.py",
            "-q",
            "-p",
            "no:cacheprovider",
            *pytest_args,
        ],
        check=False,
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


UNSAFE_CASES = [
    (
        {
            "TEST_DATABASE_URL": f"postgresql+asyncpg://u:{SECRET}@localhost:5433/packly_test"
        },
        "same PostgreSQL server",
    ),
    (
        {"TEST_DATABASE_URL": f"postgresql+asyncpg://u:{SECRET}@localhost:5434/packly"},
        "must end with '_test'",
    ),
    ({"TEST_REDIS_URL": "redis://localhost:6379/0"}, "same Redis server"),
    ({"TEST_REDIS_URL": "redis://cache.example.com:6380/0"}, "must be local"),
    ({"TEST_DATABASE_URL": ""}, "TEST_DATABASE_URL is required"),
    ({"APP_ENV": "production"}, "APP_ENV is set to a value other than 'test'"),
    ({"APP_ENV": "development"}, "APP_ENV is set to a value other than 'test'"),
    (
        {"EMAIL_PROVIDER": "resend"},
        "EMAIL_PROVIDER is set to a value other than 'console'",
    ),
]


def test_child_with_valid_test_targets_runs():
    proc = _run_child()
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]


@pytest.mark.parametrize(("overrides", "message"), UNSAFE_CASES)
def test_child_aborts_on_unsafe_config(overrides, message):
    proc = _run_child(**overrides)
    output = proc.stdout + proc.stderr
    assert proc.returncode == 4, output[-2000:]  # pytest ExitCode.USAGE_ERROR
    assert "UnsafeTestConfig" in output and message in output
    assert SECRET not in output


# ───────────────────────── --noconftest cannot bypass the guard ─────────────
def test_noconftest_with_valid_test_targets_runs():
    """Control: with safe targets, --noconftest itself does not fail the run."""
    proc = _run_child("--noconftest")
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]


@pytest.mark.parametrize(("overrides", "message"), UNSAFE_CASES)
def test_noconftest_cannot_bypass_guard(overrides, message):
    """conftest.py is skipped, but tests/__init__.py still runs the guard."""
    proc = _run_child("--noconftest", **overrides)
    output = proc.stdout + proc.stderr
    assert proc.returncode == 2, output[-2000:]  # ExitCode.INTERRUPTED (collection)
    assert "UnsafeTestConfig" in output and message in output
    assert " passed" not in output  # no test ran
    assert SECRET not in output


# ───────────────────────── Guard runs exactly once ─────────────────────────
def test_guard_runs_once_and_conftest_reuses_it():
    import tests
    import tests.conftest

    assert tests.conftest.GUARD is tests.GUARD
    assert os.environ["APP_ENV"] == "test"
    assert os.environ["DATABASE_URL"] == tests.GUARD.database_url
    assert os.environ["REDIS_URL"] == tests.GUARD.redis_url
