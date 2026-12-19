"""Step 2.8 (H1 T5–T7, H2 R5–R7): real PostgreSQL and Redis servers over TLS.

Opt-in (``docker`` marker, PACKLY_RUN_DOCKER_TESTS=1; CI job "Production image
and TLS integration"). Each module starts its own throwaway containers from the
same images CI uses (pgvector/pgvector:pg16, redis:7-alpine), with a CA and
server certificates generated for the run, published on 127.0.0.1 only.

These prove the production clients against real servers: verified TLS
succeeds and the session is encrypted, a host name the certificate does not
name or an unknown CA is refused, and Redis refuses a wrong password.
"""

import asyncio
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path

import asyncpg  # type: ignore[import-untyped]
import pytest
from redis.exceptions import AuthenticationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from packly.core import ratelimit
from packly.core.redis import build_redis_client
from packly.core.tls import database_connect_args
from tests import test_config
from tests.docker_helpers import must, published_port, remove_container, unique
from tests.test_config import make
from tests.tls_helpers import make_authority, make_server_cert, unlock, write_locked_ca

pytestmark = pytest.mark.docker

_clean_env = test_config._clean_env
_database_ca = test_config._database_ca
_session_ca = test_config._session_ca

PG_PASSWORD = "Pg-tls-only-q7Zk-not-a-secret"
REDIS_PASSWORD = "Redis-tls-only-q7Zk-not-a-secret"


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    root = tmp_path_factory.mktemp("pki")
    authority = make_authority("Packly integration CA")
    other = make_authority("Unrelated CA")
    pg = make_server_cert(authority, ["localhost"])
    redis = make_server_cert(authority, ["cache.internal"], ["127.0.0.1"])
    server_dir = root / "server"
    server_dir.mkdir()
    (server_dir / "pg.crt").write_bytes(pg.cert_pem)
    (server_dir / "pg.key").write_bytes(pg.key_pem)
    (server_dir / "redis.crt").write_bytes(redis.cert_pem)
    (server_dir / "redis.key").write_bytes(redis.key_pem)
    (server_dir / "ca.pem").write_bytes(authority.pem)
    # Only TLS connections are accepted over TCP: a plain-text client is
    # refused by the server, so a successful connection proves TLS was used.
    (server_dir / "pg_hba.conf").write_text(
        "local all all trust\n"
        "hostnossl all all all reject\n"
        "hostssl all all all scram-sha-256\n",
        encoding="utf-8",
    )
    ca = write_locked_ca(root / "client", authority.pem)
    wrong_ca = write_locked_ca(root / "client-other", other.pem)
    yield {"server": server_dir, "ca": ca, "other": wrong_ca}
    unlock(root / "client")
    unlock(root / "client-other")


def _start(
    name: str, image: str, port: int, script: str, files: Path, env: list[str]
) -> int:
    must(
        "create",
        "--name",
        name,
        "-p",
        f"127.0.0.1::{port}",
        *env,
        "--entrypoint",
        "sh",
        image,
        "-c",
        script,
    )
    must("cp", f"{files}/.", f"{name}:/tls-in")
    must("start", name)
    return published_port(name, port)


@pytest.fixture(scope="module")
def postgres(pki):
    name = unique("pg")
    script = (
        "mkdir -p /tls && cp /tls-in/pg.crt /tls-in/pg.key /tls-in/pg_hba.conf /tls/ "
        "&& chown postgres:postgres /tls/pg.key /tls/pg_hba.conf "
        "&& chmod 600 /tls/pg.key "
        "&& exec docker-entrypoint.sh postgres -c ssl=on "
        "-c ssl_cert_file=/tls/pg.crt -c ssl_key_file=/tls/pg.key "
        "-c ssl_min_protocol_version=TLSv1.2 -c hba_file=/tls/pg_hba.conf"
    )
    env = [
        "-e",
        "POSTGRES_USER=packly",
        "-e",
        f"POSTGRES_PASSWORD={PG_PASSWORD}",
        "-e",
        "POSTGRES_DB=packly",
    ]
    try:
        port = _start(name, "pgvector/pgvector:pg16", 5432, script, pki["server"], env)
        yield port
    finally:
        remove_container(name)


@pytest.fixture(scope="module")
def redis_tls(pki):
    name = unique("redis")
    script = (
        "mkdir -p /tls && cp /tls-in/* /tls/ && chmod 644 /tls/* "
        "&& exec redis-server --port 0 --tls-port 6379 "
        "--tls-cert-file /tls/redis.crt --tls-key-file /tls/redis.key "
        "--tls-ca-cert-file /tls/ca.pem --tls-auth-clients no "
        f"--requirepass {REDIS_PASSWORD}"
    )
    try:
        yield _start(name, "redis:7-alpine", 6379, script, pki["server"], [])
    finally:
        remove_container(name)


def _db_url(host: str, port: int) -> str:
    return f"postgresql+asyncpg://packly:{PG_PASSWORD}@{host}:{port}/packly"


async def _wait_for_postgres(port: int, context: ssl.SSLContext) -> None:
    deadline = time.monotonic() + 90
    while True:
        try:
            conn = await asyncpg.connect(
                host="localhost",
                port=port,
                user="packly",
                password=PG_PASSWORD,
                database="packly",
                ssl=context,
                timeout=10,
            )
            await conn.close()
            return
        except (TimeoutError, OSError, asyncpg.PostgresError):
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(1)


async def test_t5_verified_tls_to_a_real_postgres(postgres, pki):
    settings = make(
        database_url=_db_url("localhost", postgres),
        database_ssl_root_cert=str(pki["ca"]),
    )
    connect_args = database_connect_args(settings)
    await _wait_for_postgres(postgres, connect_args["ssl"])
    engine = create_async_engine(settings.database_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert row.ssl is True
    assert row.version in {"TLSv1.2", "TLSv1.3"}


async def test_t6_host_name_not_in_the_certificate_is_refused(postgres, pki):
    settings = make(database_ssl_root_cert=str(pki["ca"]))
    context = database_connect_args(settings)["ssl"]
    await _wait_for_postgres(postgres, context)
    with pytest.raises(ssl.SSLCertVerificationError):
        await asyncpg.connect(
            host="127.0.0.1",
            port=postgres,
            user="packly",
            password=PG_PASSWORD,
            database="packly",
            ssl=context,
            timeout=10,
        )


async def test_t7_unknown_ca_is_refused(postgres, pki):
    good = database_connect_args(make(database_ssl_root_cert=str(pki["ca"])))["ssl"]
    await _wait_for_postgres(postgres, good)
    wrong = database_connect_args(make(database_ssl_root_cert=str(pki["other"])))["ssl"]
    with pytest.raises(ssl.SSLCertVerificationError):
        await asyncpg.connect(
            host="localhost",
            port=postgres,
            user="packly",
            password=PG_PASSWORD,
            database="packly",
            ssl=wrong,
            timeout=10,
        )


def _redis_settings(port: int, password: str, ca: Path):
    return make(
        redis_url=f"rediss://:{password}@127.0.0.1:{port}/0",
        redis_ssl_ca_certs=str(ca),
    )


async def _wait_for_redis(port: int, ca: Path) -> None:
    client = build_redis_client(_redis_settings(port, REDIS_PASSWORD, ca))
    deadline = time.monotonic() + 60
    try:
        while True:
            try:
                assert await client.ping()
                return
            except (OSError, ConnectionError, Exception):
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(1)
    finally:
        await client.aclose()


async def test_r5_verified_tls_and_auth_to_a_real_redis(redis_tls, pki):
    await _wait_for_redis(redis_tls, pki["ca"])
    settings = _redis_settings(redis_tls, REDIS_PASSWORD, pki["ca"])
    client = build_redis_client(settings)
    try:
        assert await client.ping() is True
        await client.set("packly:t28", "ok", ex=30)
        assert await client.get("packly:t28") == "ok"
    finally:
        await client.aclose()
    # The rate-limit storage (synchronous pool) verifies the same way.
    pool = ratelimit.storage_options_for(settings)["connection_pool"]
    connection = pool.make_connection()
    try:
        connection.connect()
        connection.send_command("PING")
        assert connection.read_response() in (b"PONG", "PONG")
    finally:
        connection.disconnect()


async def test_r6_wrong_password_is_refused(redis_tls, pki):
    await _wait_for_redis(redis_tls, pki["ca"])
    client = build_redis_client(
        _redis_settings(redis_tls, "wrong-password-q7Zk", pki["ca"])
    )
    try:
        with pytest.raises(AuthenticationError):
            await client.ping()
    finally:
        await client.aclose()


async def test_r7_unknown_ca_is_refused(redis_tls, pki):
    await _wait_for_redis(redis_tls, pki["ca"])
    client = build_redis_client(
        _redis_settings(redis_tls, REDIS_PASSWORD, pki["other"])
    )
    try:
        with pytest.raises(Exception) as failure:
            await client.ping()
    finally:
        await client.aclose()
    chain, error = [], failure.value
    while error is not None and error not in chain:
        chain.append(error)
        error = error.__cause__ or error.__context__
    assert any(isinstance(e, ssl.SSLCertVerificationError) for e in chain)


async def test_t8_plain_text_is_refused_by_this_server(postgres, pki):
    """Precondition for T9: the server rejects any non-TLS TCP connection."""
    await _wait_for_postgres(
        postgres,
        database_connect_args(make(database_ssl_root_cert=str(pki["ca"])))["ssl"],
    )
    with pytest.raises(asyncpg.InvalidAuthorizationSpecificationError):
        await asyncpg.connect(
            host="localhost",
            port=postgres,
            user="packly",
            password=PG_PASSWORD,
            database="packly",
            ssl=False,
            timeout=10,
        )


# Run as a separate process with APP_ENV=production, exactly as the image does:
# Settings come from the environment, ``alembic upgrade head`` goes through
# migrations/env.py, then the application's own engine (packly.core.db) runs a
# query. The only change is that the CA file's owner check treats the test
# user as "not the application user" (the CA is written by this same user;
# the real ownership rule is tested as UID 10001 in test_production_image.py).
_PRODUCTION_PROCESS = """
import asyncio, sys
import packly.core.tls as tls
tls.effective_uid = lambda: -1
from alembic.config import main
main(argv=["upgrade", "head"])
from sqlalchemy import text
from packly.core.db import engine
async def check():
    async with engine.connect() as conn:
        row = (await conn.execute(text(
            "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"))).one()
        heads = (await conn.execute(text("SELECT count(*) FROM alembic_version"))).scalar()
    await engine.dispose()
    print("SSL", row.ssl, "HEADS", heads)
asyncio.run(check())
"""


async def test_t9_migrations_and_the_application_engine_use_verified_tls(postgres, pki):
    await _wait_for_postgres(
        postgres,
        database_connect_args(make(database_ssl_root_cert=str(pki["ca"])))["ssl"],
    )
    env = {k: v for k, v in os.environ.items() if k not in test_config._ENV_VARS}
    env.update(
        APP_ENV="production",
        DATABASE_URL=_db_url("localhost", postgres),
        DATABASE_SSL_ROOT_CERT=str(pki["ca"]),
        REDIS_URL=test_config.REDIS,
        JWT_SECRET_KEY=test_config.JWT_STRONG,
        OTP_SECRET_KEY=test_config.OTP_STRONG,
        FORWARDED_ALLOW_IPS=test_config.PROXIES,
        EMAIL_PROVIDER="resend",
        RESEND_API_KEY=test_config.RESEND_KEY,
        EMAIL_FROM=test_config.SENDER,
        RESEND_WEBHOOK_SECRET=test_config.WEBHOOK_SECRET,
        AUTH_ALLOWED_ORIGINS=test_config.APP_ORIGIN,
        AUTH_COOKIE_SECURE="true",
        STORAGE_ROOT="/data/files",  # as the image sets it (production requires it)
        SCANNER_BACKEND="clamd",  # production requires a scanner (Step 4.3)
        CLAMD_HOST="clamd.internal",
    )
    result = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", _PRODUCTION_PROCESS],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert "SSL True HEADS 1" in result.stdout
