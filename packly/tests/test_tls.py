"""Step 2.8 (H1/H2): TLS contexts, client construction, no bypass, handshakes.

Three layers, no database or Redis server needed:

1. Context and construction: what production hands to asyncpg, redis-py
   (application client) and limits (rate-limit storage).
2. No bypass: the exact settings inventory, and the invariant that every
   production configuration builds verifying clients.
3. Handshakes (T1–T4 asyncpg, R1–R4 redis-py): real TLS over 127.0.0.1
   against small local servers with throwaway certificates. They prove the
   clients verify the chain and the host name, refuse a server without TLS
   and never send credentials outside TLS. They do NOT prove a real server's
   TLS configuration: tests/test_tls_integration.py does that (docker).
"""

import asyncio
import ssl
from pathlib import Path

import asyncpg  # type: ignore[import-untyped]
import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from packly.core import ratelimit
from packly.core.config import Settings
from packly.core.redis import build_redis_client
from packly.core.tls import (
    MINIMUM_TLS_VERSION,
    VerifiedSSLConnection,
    VerifiedSyncSSLConnection,
    database_connect_args,
    verified_client_context,
)
from tests import test_config
from tests.test_config import DEV_ORIGIN, make
from tests.tls_helpers import (
    Authority,
    make_authority,
    make_server_cert,
    unlock,
    write_locked_ca,
)

_clean_env = test_config._clean_env
_database_ca = test_config._database_ca
_session_ca = test_config._session_ca

HOST = "localhost"
# Redis tests connect to the IP (certificate IP SAN): on Windows "localhost"
# tries ::1 first, and a refused loopback connection there takes ~2 s, the
# client's whole connect timeout.
REDIS_HOST = "127.0.0.1"
REDIS_PASSWORD = "R3disPw-sentinelq7Zk"


@pytest.fixture(scope="module")
def authority() -> Authority:
    return make_authority("Packly handshake test CA")


@pytest.fixture(scope="module")
def unrelated() -> Authority:
    return make_authority("Some other CA")


@pytest.fixture
def ca_file(tmp_path, authority):
    directory = tmp_path / "ca"
    path = write_locked_ca(directory, authority.pem)
    yield path
    unlock(directory)


def server_context(
    tmp_path: Path, authority: Authority, names: list[str], ips: list[str] | None = None
) -> ssl.SSLContext:
    server = make_server_cert(authority, names, ips)
    cert, key = tmp_path / "server.crt", tmp_path / "server.key"
    cert.write_bytes(server.cert_pem)
    key.write_bytes(server.key_pem)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


def assert_verifies(context: ssl.SSLContext) -> None:
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.minimum_version >= MINIMUM_TLS_VERSION


# ───────────────────────── 1. Contexts and construction ─────────────────────────
def test_context_with_a_ca_file_trusts_only_that_ca(ca_file, authority):
    context = verified_client_context(str(ca_file))
    assert_verifies(context)
    subjects = [dict(x[0] for x in c["subject"]) for c in context.get_ca_certs()]
    assert subjects == [{"commonName": "Packly handshake test CA"}]


def test_context_without_a_ca_file_uses_the_system_store():
    context = verified_client_context(None)
    assert_verifies(context)


def test_production_database_gets_a_verifying_context(ca_file):
    settings = make(database_ssl_root_cert=str(ca_file))
    context = database_connect_args(settings)["ssl"]
    assert isinstance(context, ssl.SSLContext)
    assert_verifies(context)
    assert len(context.get_ca_certs()) == 1


def test_development_database_is_unchanged():
    settings = make(app_env="development", auth_allowed_origins=DEV_ORIGIN)
    assert "ssl" not in database_connect_args(settings)


def test_connect_args_win_over_url_parameters(ca_file):
    """SQLAlchemy applies connect_args over URL query parameters, so even a
    URL that slipped past validation cannot turn TLS off."""
    context = verified_client_context(str(ca_file))
    engine = create_async_engine(
        "postgresql+asyncpg://u:p@db.internal:5432/d?ssl=disable",
        connect_args={"ssl": context},
    )
    captured: dict = {}

    class Stop(Exception):
        pass

    @event.listens_for(engine.sync_engine, "do_connect")
    def _capture(dialect, conn_rec, cargs, cparams):
        captured.update(cparams)
        raise Stop

    async def connect():
        async with engine.connect():
            pass  # pragma: no cover

    with pytest.raises(Stop):
        asyncio.run(connect())
    assert captured["ssl"] is context


def test_production_redis_client_verifies(ca_file):
    settings = make(
        redis_url="rediss://app:pw@cache.internal:6380/3",
        redis_ssl_ca_certs=str(ca_file),
    )
    client = build_redis_client(settings)
    pool = client.connection_pool
    assert pool.connection_class is VerifiedSSLConnection
    connection = pool.make_connection()
    assert (connection.host, connection.port, connection.db) == (
        "cache.internal",
        6380,
        3,
    )
    assert (connection.username, connection.password) == ("app", "pw")
    context = connection._connection_arguments()["ssl"]
    assert_verifies(context)
    assert len(context.get_ca_certs()) == 1


def test_production_rate_limit_storage_verifies(ca_file):
    settings = make(redis_ssl_ca_certs=str(ca_file))
    options = ratelimit.storage_options_for(settings)
    assert set(options) == {"connection_pool"}
    pool = options["connection_pool"]
    assert pool.connection_class is VerifiedSyncSSLConnection
    connection = pool.make_connection()
    assert connection.password
    assert_verifies(connection.tls_context)
    assert (
        connection.socket_timeout == ratelimit.REDIS_STORAGE_OPTIONS["socket_timeout"]
    )


def test_development_redis_is_unchanged():
    settings = make(
        app_env="development",
        auth_allowed_origins=DEV_ORIGIN,
        redis_url="redis://localhost:6379/0",
    )
    assert (
        build_redis_client(settings).connection_pool.connection_class.__name__
        == "Connection"
    )
    assert "connection_pool" not in ratelimit.storage_options_for(settings)


# ───────────────────────── 2. No bypass ─────────────────────────
# The complete settings inventory. Adding, removing or renaming a setting fails
# this test, so every new setting is seen and justified in review; a TLS or
# authentication bypass cannot be added silently.
EXPECTED_SETTINGS = [
    "access_token_expire_seconds",
    "app_env",
    "auth_allowed_origins",
    "auth_cookie_secure",
    "clamd_host",  # Step 4.3: the scanner (production requires clamd)
    "clamd_port",
    "database_ssl_root_cert",
    "database_url",
    "db_lock_timeout_ms",
    "db_statement_timeout_ms",
    "email_from",
    "email_outbox_dir",
    "email_provider",
    "factory_max_capabilities",
    "factory_max_gallery_images",  # Phase 4 (PD-15)  # Phase 4 (PD-15): capabilities per factory
    "factory_suggestions_enabled",  # Phase 6A.5 (E1): off everywhere by default
    "forwarded_allow_ips",
    "google_client_id",  # optional: Google sign-in is off unless both are set
    "google_client_secret",
    "jwt_algorithm",
    "jwt_secret_key",
    "max_attempts",
    "max_request_body_bytes",
    "max_upload_bytes",  # file storage: the upload route's body limit
    "metrics_host",  # Step 3.3: internal listener, loopback by default
    "metrics_port",  # Step 3.3: off unless set
    "org_storage_quota_bytes",  # file storage: per-organization total
    "otp_secret_key",
    "otp_ttl",
    "redis_ssl_ca_certs",
    "redis_url",
    "resend_api_key",
    "resend_webhook_secret",  # Step 3.4: webhook off (404) unless set
    "rfq_min_deadline_seconds",  # Phase 5: 3600, lower only in APP_ENV=test
    "scanner_backend",  # Step 4.3: "none" outside production
    "scanner_timeout_seconds",  # Step 4.3: a default, revisited by 4.B
    "session_absolute_days",
    "session_idle_days",
    "session_refresh_recovery_seconds",
    "storage_root",  # file storage: private directory, absolute in production
    "verification_resubmit_cooldown_hours",  # Step 4.4 (PD-4): 0 = off
]


def test_settings_inventory_is_exact():
    assert sorted(Settings.model_fields) == EXPECTED_SETTINGS


@pytest.mark.parametrize(
    "variant",
    [
        {},
        {"redis_url": "rediss://user:pw@cache.internal:6380/1"},
        {"redis_ssl_ca_certs": "CA"},
        {"database_url": f"{test_config.DB}?command_timeout=5"},
        {"otp_ttl": 60, "max_attempts": 3, "session_idle_days": 1},
        {"email_outbox_dir": "/tmp/ignored", "auth_cookie_secure": True},
        {"forwarded_allow_ips": "10.1.2.3,192.168.0.0/16"},
    ],
)
def test_every_production_configuration_builds_verifying_clients(variant, ca_file):
    values = {k: (str(ca_file) if v == "CA" else v) for k, v in variant.items()}
    settings = make(**values)
    db_context = database_connect_args(settings)["ssl"]
    assert_verifies(db_context)
    connection = build_redis_client(settings).connection_pool.make_connection()
    assert isinstance(connection, VerifiedSSLConnection)
    assert connection.password
    assert_verifies(connection._connection_arguments()["ssl"])
    sync_connection = ratelimit.storage_options_for(settings)[
        "connection_pool"
    ].make_connection()
    assert isinstance(sync_connection, VerifiedSyncSSLConnection)
    assert sync_connection.password
    assert_verifies(sync_connection.tls_context)


# ───────────────────── 3a. PostgreSQL handshakes (T1–T4) ─────────────────────
SSL_REQUEST = b"\x00\x00\x00\x08\x04\xd2\x16\x2f"


class FakePostgres:
    """Answers PostgreSQL's SSLRequest, then (optionally) TLS; records bytes."""

    def __init__(self, context: ssl.SSLContext | None) -> None:
        self.context = context
        self.ssl_request = b""
        self.after_reply = b""
        self.handshake_ok = False
        self.server_error = ""

    async def handle(self, reader, writer):
        try:
            self.ssl_request = await reader.readexactly(8)
            if self.context is None:
                writer.write(b"N")
                await writer.drain()
            else:
                writer.write(b"S")
                await writer.drain()
                await writer.start_tls(self.context)
                self.handshake_ok = True
            self.after_reply = await asyncio.wait_for(reader.read(4096), 3)
        except Exception as exc:  # noqa: BLE001 - the client decides how this ends
            self.server_error = type(exc).__name__
        finally:
            writer.close()


async def _postgres_attempt(
    server: FakePostgres, context: ssl.SSLContext
) -> BaseException:
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    port = listener.sockets[0].getsockname()[1]
    try:
        with pytest.raises(BaseException) as failure:
            await asyncpg.connect(
                host=HOST,
                port=port,
                user="packly",
                password="Pg-password-sentinelq7Zk",
                database="packly",
                ssl=context,
                timeout=5,
            )
        return failure.value
    finally:
        listener.close()
        await listener.wait_closed()


def _db_context(ca_file) -> ssl.SSLContext:
    return database_connect_args(make(database_ssl_root_cert=str(ca_file)))["ssl"]


async def test_t1_correct_certificate_completes_the_handshake(
    tmp_path, authority, ca_file
):
    server = FakePostgres(server_context(tmp_path, authority, [HOST]))
    error = await _postgres_attempt(server, _db_context(ca_file))
    assert server.ssl_request == SSL_REQUEST
    assert server.handshake_ok
    assert not isinstance(error, ssl.SSLCertVerificationError)
    assert b"user\x00packly" in server.after_reply  # startup sent inside TLS


async def test_t2_wrong_host_name_is_refused(tmp_path, authority, ca_file):
    server = FakePostgres(server_context(tmp_path, authority, ["db.other.invalid"]))
    error = await _postgres_attempt(server, _db_context(ca_file))
    assert isinstance(error, ssl.SSLCertVerificationError)
    assert "hostname" in str(error).lower() or "IP address mismatch" in str(error)
    assert b"packly" not in server.after_reply


async def test_t3_unknown_ca_is_refused(tmp_path, unrelated, ca_file):
    server = FakePostgres(server_context(tmp_path, unrelated, [HOST]))
    error = await _postgres_attempt(server, _db_context(ca_file))
    assert isinstance(error, ssl.SSLCertVerificationError)
    assert "certificate verify failed" in str(error)
    assert b"packly" not in server.after_reply


async def test_t4_server_without_tls_gets_no_startup_packet(ca_file):
    server = FakePostgres(None)
    error = await _postgres_attempt(server, _db_context(ca_file))
    assert server.ssl_request == SSL_REQUEST
    assert server.after_reply == b""  # no plain-text startup, no credentials
    assert "SSL" in str(error) or "ssl" in str(error)


# ───────────────────────── 3b. Redis handshakes (R1–R4) ─────────────────────────
class FakeRedis:
    def __init__(self) -> None:
        self.received = b""
        self.server_error = ""

    async def handle(self, reader, writer):
        try:
            self.received = await asyncio.wait_for(reader.read(4096), 3)
        except Exception as exc:  # noqa: BLE001
            self.server_error = type(exc).__name__
        finally:
            writer.close()


async def _redis_attempt(
    server_ssl: ssl.SSLContext | None, ca_file: Path
) -> tuple[FakeRedis, BaseException]:
    server = FakeRedis()
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0, ssl=server_ssl)
    port = listener.sockets[0].getsockname()[1]
    settings = make(
        redis_url=f"rediss://app:{REDIS_PASSWORD}@{REDIS_HOST}:{port}/0",
        redis_ssl_ca_certs=str(ca_file),
    )
    client = build_redis_client(settings)
    try:
        with pytest.raises(BaseException) as failure:
            await client.ping()
        return server, failure.value
    finally:
        await client.aclose()
        listener.close()
        await listener.wait_closed()


def _chain(error: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in seen:
        seen.append(current)
        current = current.__cause__ or current.__context__
    return seen


async def test_r1_correct_certificate_and_credentials_inside_tls(
    tmp_path, authority, ca_file
):
    server, error = await _redis_attempt(
        server_context(tmp_path, authority, ["cache.internal"], [REDIS_HOST]), ca_file
    )
    assert b"AUTH" in server.received and REDIS_PASSWORD.encode() in server.received
    assert not any(isinstance(e, ssl.SSLCertVerificationError) for e in _chain(error))


async def test_r2_wrong_host_name_is_refused(tmp_path, authority, ca_file):
    server, error = await _redis_attempt(
        server_context(tmp_path, authority, ["cache.other.invalid"], ["10.0.0.1"]),
        ca_file,
    )
    assert any(isinstance(e, ssl.SSLCertVerificationError) for e in _chain(error))
    assert b"AUTH" not in server.received


async def test_r3_unknown_ca_is_refused(tmp_path, unrelated, ca_file):
    server, error = await _redis_attempt(
        server_context(tmp_path, unrelated, ["cache.internal"], [REDIS_HOST]), ca_file
    )
    assert any(isinstance(e, ssl.SSLCertVerificationError) for e in _chain(error))
    assert b"AUTH" not in server.received


async def test_r4_server_without_tls_never_receives_auth(ca_file):
    server, _error = await _redis_attempt(None, ca_file)
    assert b"AUTH" not in server.received
    assert REDIS_PASSWORD.encode() not in server.received
    assert server.received[:1] == b"\x16"  # a TLS ClientHello, not a command
