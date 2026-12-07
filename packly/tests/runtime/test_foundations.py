"""Phase 3, Step 3.0: redaction, JSON logging, correlation, DB timeouts,
request body limit."""

import io
import json
import logging

import httpx
import pytest
import structlog
from fastapi import FastAPI, Request
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from packly.core import logging as plog
from packly.core.config import get_settings
from packly.core.db_errors import is_db_unavailable
from packly.core.middleware import BodySizeLimitMiddleware, RequestIdMiddleware
from packly.core.tls import database_connect_args
from tests.conftest import GUARD

SECRET = "Sx9-not-a-real-secret-q7Zk"


# ───────────────────────── redaction ─────────────────────────
@pytest.mark.parametrize(
    "key",
    [
        "password",
        "db_password",
        "refresh_token",
        "JWT_SECRET_KEY",
        "api_key",
        "Authorization",
        "cookie",
        "code",
        "otp_code",
        "sentry_dsn",
        "signature",
    ],
)
def test_secret_keys_are_redacted(key):
    assert plog.redact({key: SECRET}) == {key: plog.REDACTED}


@pytest.mark.parametrize("key", ["status_code", "error_code", "user_id", "path"])
def test_safe_keys_are_kept(key):
    assert plog.redact({key: "value"}) == {key: "value"}


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        (f"postgresql+asyncpg://app:{SECRET}@db:5432/x", SECRET),
        (f"rediss://:{SECRET}@cache:6380/0", SECRET),
        (f"header Bearer {SECRET}", SECRET),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.c2lnbmF0dXJlLXZhbHVl", "c2lnbmF0dXJl"),
    ],
)
def test_secrets_inside_text_are_redacted(text, leaked):
    assert leaked not in plog.redact(text)


def test_nested_structures_are_redacted():
    value = {"outer": [{"token": SECRET}, (f"x://u:{SECRET}@h",)], "n": 1}
    assert SECRET not in json.dumps(plog.redact(value))
    assert plog.redact(value)["n"] == 1


@pytest.fixture
def json_logs():
    """setup_logging() reconfigures logging globally; restore it afterwards so
    other tests that capture logs are unaffected."""
    saved_config = structlog.get_config()
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    stream = io.StringIO()
    plog.setup_logging("INFO")
    root.handlers[0].stream = stream  # type: ignore[attr-defined]
    try:
        yield stream
    finally:
        structlog.configure(**saved_config)
        root.handlers, root.level = saved_handlers, saved_level
        structlog.contextvars.clear_contextvars()


def test_stdlib_records_are_json_with_correlation_and_redaction(json_logs):
    plog.bind_correlation(request_id="req-12345678", job_id=None)
    logging.getLogger("some.library").warning(
        "connect to postgresql://app:%s@db/x failed", SECRET
    )
    line = json.loads(json_logs.getvalue().strip().splitlines()[-1])
    assert line["request_id"] == "req-12345678"
    assert line["logger"] == "some.library"
    assert line["level"] == "warning"
    assert SECRET not in json.dumps(line)
    assert "job_id" not in line


def test_current_correlation_id_prefers_the_job_correlation():
    structlog.contextvars.clear_contextvars()
    assert plog.current_correlation_id() is None
    plog.bind_correlation(request_id="req-1")
    assert plog.current_correlation_id() == "req-1"
    plog.bind_correlation(correlation_id="corr-2")
    assert plog.current_correlation_id() == "corr-2"
    structlog.contextvars.clear_contextvars()


# ───────────────────────── DB timeouts ─────────────────────────
def test_timeouts_are_set_on_every_api_connection():
    args = database_connect_args(get_settings())
    assert args["server_settings"] == {
        "statement_timeout": "15000",
        "lock_timeout": "5000",
    }


def test_migrations_get_no_timeouts():
    assert "server_settings" not in database_connect_args(
        get_settings(), timeouts=False
    )


async def test_statement_timeout_is_active_and_classified(verified_test_db):
    settings = get_settings().model_copy(update={"db_statement_timeout_ms": 200})
    engine = create_async_engine(
        GUARD.database_url,
        poolclass=NullPool,
        connect_args=database_connect_args(settings),
    )
    try:
        async with engine.connect() as conn:
            shown = (await conn.execute(text("SHOW statement_timeout"))).scalar()
            assert shown == "200ms"
            with pytest.raises(DBAPIError) as failure:
                await conn.execute(text("SELECT pg_sleep(2)"))
    finally:
        await engine.dispose()
    # A timeout is an outage-class failure (503), never a silent success.
    assert is_db_unavailable(failure.value)


async def test_lock_timeout_is_classified(verified_test_db):
    settings = get_settings().model_copy(
        update={"db_statement_timeout_ms": 5000, "db_lock_timeout_ms": 200}
    )
    engine = create_async_engine(
        GUARD.database_url,
        poolclass=NullPool,
        connect_args=database_connect_args(settings),
    )
    try:
        async with engine.connect() as holder, engine.connect() as waiter:
            await holder.execute(text("CREATE TEMP TABLE IF NOT EXISTS t3 (i int)"))
            await holder.execute(text("SELECT pg_advisory_lock(424242)"))
            with pytest.raises(DBAPIError) as failure:
                await waiter.execute(text("SELECT pg_advisory_lock(424242)"))
            await holder.execute(text("SELECT pg_advisory_unlock(424242)"))
    finally:
        await engine.dispose()
    assert is_db_unavailable(failure.value)


# ───────────────────────── body size limit ─────────────────────────
def _app(limit: int = 100, overrides=None) -> FastAPI:
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request):
        return {"size": len(await request.body())}

    @app.post("/upload")
    async def upload(request: Request):
        return {"size": len(await request.body())}

    app.add_middleware(BodySizeLimitMiddleware, max_bytes=limit, overrides=overrides)
    app.add_middleware(RequestIdMiddleware)
    return app


async def _post(app, path, content, headers=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        return await c.post(path, content=content, headers=headers)


async def test_body_under_the_limit_passes():
    r = await _post(_app(), "/echo", b"x" * 100)
    assert r.status_code == 200 and r.json() == {"size": 100}


async def test_declared_length_over_the_limit_is_refused():
    r = await _post(_app(), "/echo", b"x" * 101)
    assert r.status_code == 413
    body = r.json()
    assert body["code"] == "payload_too_large"
    assert body["request_id"] == r.headers["x-request-id"]


async def test_streamed_body_without_length_is_counted():
    async def chunks():
        for _ in range(5):
            yield b"y" * 40

    r = await _post(_app(), "/echo", chunks())
    assert r.status_code == 413


async def test_override_prefix_gets_its_own_limit():
    app = _app(overrides={"/upload": 1000})
    assert (await _post(app, "/upload", b"z" * 900)).status_code == 200
    assert (await _post(app, "/echo", b"z" * 900)).status_code == 413


# ───────────────────────── review additions (Phase 3 review A) ─────────────────────────
@pytest.mark.parametrize(
    "text",
    [
        f"login failed password={SECRET}",
        f'{{"api_key": "{SECRET}"}}',
        f"GET /reset?token={SECRET}&x=1",
        f"Authorization: Bearer {SECRET}",
        f"client_secret: {SECRET}",
        f"ValueError: bad refresh_token '{SECRET}'",
    ],
)
def test_inline_secret_pairs_are_redacted(text):
    assert SECRET not in plog.redact(text)


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("status_code=503", "503"),
        ("error_code: provider_5xx", "provider_5xx"),
        ("job_id=01a2526e kind=email.send", "email.send"),
        ("request finished in 12 ms", "12 ms"),
    ],
)
def test_safe_text_is_not_redacted(value, kept):
    assert kept in plog.redact(value)


def test_structlog_exceptions_are_rendered_redacted(json_logs, capsys):
    try:
        raise RuntimeError(
            f"cannot connect postgresql://u:{SECRET}@db/x password={SECRET}"
        )
    except RuntimeError:
        structlog.get_logger("t").exception("failed")
    out = capsys.readouterr().out  # structlog prints to stdout
    assert "RuntimeError" in out and SECRET not in out


def test_stdlib_exc_info_is_rendered_redacted(json_logs):
    try:
        raise ValueError(f"token={SECRET}")
    except ValueError:
        logging.getLogger("lib").exception("boom")
    line = json.loads(json_logs.getvalue().strip().splitlines()[-1])
    assert "ValueError" in json.dumps(line) and SECRET not in json.dumps(line)


def test_secret_in_positional_log_args_is_redacted(json_logs):
    logging.getLogger("lib").error("auth header %s", f"Bearer {SECRET}")
    assert SECRET not in json_logs.getvalue()
