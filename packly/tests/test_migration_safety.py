"""Migration safety: migrations/env.py and scripts/migrate_test_db.py.

DB-free. No test opens a database connection:

* in-process tests replace ``async_engine_from_config`` (the only way env.py
  creates an engine) with a trap that records its arguments and raises;
* wrapper tests run the script in a subprocess with fabricated targets and use
  only ``upgrade head --sql`` (offline SQL generation) or invocations that are
  refused before Alembic is loaded.

All URLs and passwords here are fake.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy.ext.asyncio as sa_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from packly.core.config import get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WRAPPER = PROJECT_ROOT / "scripts" / "migrate_test_db.py"

FAKE_PASSWORD = "FAKEpw%41not-real"  # URL-encoded form, contains "%"
FAKE_PASSWORD_DECODED = "FAKEpwAnot-real"
FAKE_URL = (
    f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@db.example.invalid:5432/fake_db"
)
OTHER_FAKE_URL = (
    "postgresql+asyncpg://fake_user:OTHERfakePW@other.example.invalid:5432/x"
)


def _load_wrapper() -> Any:
    spec = importlib.util.spec_from_file_location("migrate_test_db", WRAPPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # defines constants only; main() is not run
    return module


EXPECTED_URL_ATTRIBUTE: str = _load_wrapper().EXPECTED_URL_ATTRIBUTE


class EngineBlockedError(Exception):
    """Raised by the trap instead of creating an engine."""


@pytest.fixture
def fake_database_url(monkeypatch):
    """Point the settings at FAKE_URL for one test, then forget them."""
    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    get_settings.cache_clear()
    yield FAKE_URL
    get_settings.cache_clear()  # rebuilt from the restored environment on next use


@pytest.fixture
def engine_trap(monkeypatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def trap(configuration: dict[str, Any], *args: Any, **kwargs: Any) -> None:
        calls.append(dict(configuration))
        raise EngineBlockedError

    monkeypatch.setattr(sa_asyncio, "async_engine_from_config", trap)
    return calls


@pytest.fixture
def alembic_cfg() -> Config:
    # No ini file: env.py then skips logging.fileConfig, so the logging of the
    # test process is left untouched.
    cfg = Config()
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    return cfg


def _assert_no_secret(text: str) -> None:
    assert FAKE_PASSWORD not in text
    assert FAKE_PASSWORD_DECODED not in text
    assert "OTHERfakePW" not in text


# ───────────────────────── env.py: "%" in the URL ─────────────────────────
def test_percent_in_url_is_preserved_offline(
    fake_database_url, engine_trap, alembic_cfg, capsys, caplog
):
    caplog.set_level("DEBUG")
    command.upgrade(alembic_cfg, "head", sql=True)  # offline: no engine, no connection

    assert alembic_cfg.get_main_option("sqlalchemy.url") == FAKE_URL
    assert engine_trap == []
    out = capsys.readouterr()
    assert "CREATE TABLE" in out.out
    _assert_no_secret(out.out + out.err + caplog.text)


def test_percent_in_url_reaches_the_engine_unchanged(
    fake_database_url, engine_trap, alembic_cfg, capsys, caplog
):
    with pytest.raises(EngineBlockedError):
        command.upgrade(alembic_cfg, "head")

    assert len(engine_trap) == 1
    url = engine_trap[0]["sqlalchemy.url"]
    assert url == FAKE_URL
    assert make_url(url).password == FAKE_PASSWORD_DECODED
    out = capsys.readouterr()
    _assert_no_secret(out.out + out.err + caplog.text)


# ───────────────────────── env.py: expected-URL check ─────────────────────
def test_mismatched_target_stops_before_any_engine(
    fake_database_url, engine_trap, alembic_cfg, capsys, caplog
):
    alembic_cfg.attributes[EXPECTED_URL_ATTRIBUTE] = OTHER_FAKE_URL

    with pytest.raises(SystemExit) as excinfo:
        command.upgrade(alembic_cfg, "head")

    assert engine_trap == []
    message = str(excinfo.value)
    assert "does not match the validated test database" in message
    assert "postgresql" not in message
    out = capsys.readouterr()
    _assert_no_secret(message + out.out + out.err + caplog.text)


def test_mismatched_target_stops_offline_too(
    fake_database_url, engine_trap, alembic_cfg
):
    alembic_cfg.attributes[EXPECTED_URL_ATTRIBUTE] = OTHER_FAKE_URL
    with pytest.raises(SystemExit):
        command.upgrade(alembic_cfg, "head", sql=True)
    assert engine_trap == []


def test_matching_target_proceeds(fake_database_url, engine_trap, alembic_cfg):
    alembic_cfg.attributes[EXPECTED_URL_ATTRIBUTE] = FAKE_URL
    with pytest.raises(EngineBlockedError):
        command.upgrade(alembic_cfg, "head")
    assert [c["sqlalchemy.url"] for c in engine_trap] == [FAKE_URL]


# ───────────────────────── Wrapper (subprocess) ───────────────────────────
FAB_TEST_DB = "postgresql+asyncpg://fab_user:FABtestPW@127.0.0.1:5999/fab_test"
FAB_TEST_REDIS = "redis://127.0.0.1:6999/0"
FAB_TARGET = "<local>:5999/fab_test"


def run_wrapper(
    tmp_path: Path, *args: str, **env_overrides: str
) -> subprocess.CompletedProcess[str]:
    """Run the wrapper with fabricated targets and none of the guard's overrides."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"APP_ENV", "DATABASE_URL", "REDIS_URL", "IS_PRODUCTION"}
        and not k.startswith("TEST_")
    }
    env.update(
        TEST_DATABASE_URL=FAB_TEST_DB,
        TEST_REDIS_URL=FAB_TEST_REDIS,
        JWT_SECRET_KEY="fake-jwt-not-a-secret-0123456789",
        OTP_SECRET_KEY="fake-otp-not-a-secret-0123456789",
    )
    env.update(env_overrides)
    # cwd=tmp_path: no .env in the working directory for the settings to read.
    return subprocess.run(
        [sys.executable, str(WRAPPER), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _assert_wrapper_output_clean(result: subprocess.CompletedProcess[str]) -> None:
    text = result.stdout + result.stderr
    _assert_no_secret(text)
    assert "FABtestPW" not in text
    assert "FAKEprodPW" not in text
    assert "postgresql+asyncpg://" not in text
    assert "redis://" not in text


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("upgrade",),
        ("upgrade", "head", "extra"),
        ("upgrade", "+1"),
        ("upgrade", "heads"),
        ("downgrade", "-1"),
        ("downgrade", "base", "--sql"),
        ("stamp", "head"),
        ("revision", "--autogenerate"),
        ("--sql", "upgrade", "head"),
    ],
)
def test_wrapper_rejects_unsupported_invocations(tmp_path, args):
    result = run_wrapper(tmp_path, *args)
    assert result.returncode == 2
    assert "unsupported invocation" in result.stderr
    assert "Running upgrade" not in result.stderr


def test_wrapper_generates_offline_sql_for_the_validated_target(tmp_path):
    result = run_wrapper(tmp_path, "upgrade", "head", "--sql")
    assert result.returncode == 0, result.stderr
    assert f"upgrade head --sql on {FAB_TARGET}" in result.stderr
    assert "CREATE TABLE" in result.stdout
    _assert_wrapper_output_clean(result)


def test_wrapper_ignores_a_preset_database_url(tmp_path):
    """A DATABASE_URL already in the environment is replaced by the guard."""
    result = run_wrapper(
        tmp_path,
        "upgrade",
        "head",
        "--sql",
        DATABASE_URL="postgresql+asyncpg://u:FAKEprodPW@db.example.invalid:5432/packly",
    )
    assert result.returncode == 0, result.stderr
    assert f"on {FAB_TARGET}" in result.stderr
    _assert_wrapper_output_clean(result)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        (
            {
                "TEST_DATABASE_URL": "postgresql+asyncpg://u:FAKEprodPW@db.example.invalid:5432/x_test"
            },
            "host must be local",
        ),
        (
            {
                "TEST_DATABASE_URL": "postgresql+asyncpg://u:FAKEprodPW@127.0.0.1:5999/packly"
            },
            "must end with '_test'",
        ),
        (
            {"DATABASE_URL": "postgresql+asyncpg://u:FAKEprodPW@127.0.0.1:5999/packly"},
            "same PostgreSQL server",
        ),
        ({"APP_ENV": "production"}, "APP_ENV"),
        ({"TEST_DATABASE_URL": ""}, "TEST_DATABASE_URL is required"),
        ({"TEST_REDIS_URL": ""}, "TEST_REDIS_URL is required"),
    ],
)
def test_wrapper_refuses_unsafe_targets_before_alembic(tmp_path, overrides, reason):
    result = run_wrapper(tmp_path, "upgrade", "head", "--sql", **overrides)
    assert result.returncode == 3
    assert "refused by the test guard" in result.stderr
    assert reason in result.stderr
    assert "CREATE TABLE" not in result.stdout
    assert "Running upgrade" not in result.stderr
    _assert_wrapper_output_clean(result)
