"""Step 2.8 (H1/H2): production TLS settings for PostgreSQL and Redis.

Configuration validation only: no network. Each refusal is a fixed message that
names the variable and never contains a URL, password, path or certificate.

The ownership and write-permission checks need POSIX; they are skipped on
Windows with that reason and run in Linux CI, and again as UID 10001 inside
the production image (tests/test_production_image.py).
"""

import os
import sys
from pathlib import Path

import pytest

from packly.core import tls
from packly.core.config import ConfigError
from tests import test_config
from tests.test_config import SENTINEL, assert_no_leak, make
from tests.tls_helpers import (
    make_authority,
    make_server_cert,
    unlock,
    write_locked_ca,
)

posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX ownership and permission bits"
)
_clean_env = test_config._clean_env
_database_ca = test_config._database_ca
_session_ca = test_config._session_ca


@pytest.fixture
def ca_pem() -> bytes:
    return make_authority("Packly TLS config test CA").pem


@pytest.fixture
def locked(tmp_path, ca_pem):
    directory = tmp_path / "mounted"
    path = write_locked_ca(directory, ca_pem)
    yield path
    unlock(directory)


def refused(match: str, **overrides) -> ConfigError:
    with pytest.raises(ConfigError, match=match) as exc:
        make(**overrides)
    # Values shorter than 4 characters (e.g. "") would match any message.
    values = [str(v) for v in overrides.values() if v is not None and len(str(v)) >= 4]
    assert_no_leak(exc.value, *values)
    return exc.value


# ───────────────────────── PostgreSQL (H1) ─────────────────────────
def test_valid_production_tls_settings():
    settings = make()
    assert settings.database_ssl_root_cert == test_config.CA_FILE


@pytest.mark.parametrize("value", [None, "", "   "])
def test_database_ca_is_required_in_production(value):
    refused(
        "DATABASE_SSL_ROOT_CERT is required in production", database_ssl_root_cert=value
    )


@pytest.mark.parametrize(
    "query",
    [
        "ssl=disable",
        "ssl=require",
        "sslmode=disable",
        "SSLMODE=prefer",
        "sslrootcert=/x.pem",
        "sslcert=/c.pem",
        "sslkey=/k.pem",
        "sslnegotiation=direct",
        "direct_tls=true",
        "application_name=x&ssl=allow",
    ],
)
def test_tls_parameters_in_database_url_are_refused(query):
    url = f"{test_config.DB}?{query}"
    refused("DATABASE_URL must not contain TLS parameters", database_url=url)


def test_other_database_url_parameters_are_kept():
    assert make(database_url=f"{test_config.DB}?command_timeout=10").is_production


def test_relative_ca_path_is_refused():
    refused(
        "DATABASE_SSL_ROOT_CERT must be an absolute path",
        database_ssl_root_cert="ca.pem",
    )


def test_missing_ca_file_is_refused(tmp_path):
    path = str(tmp_path / f"{SENTINEL}-missing.pem")
    refused("must name an existing, readable file", database_ssl_root_cert=path)


def test_directory_is_refused(tmp_path):
    refused("must name a regular file", database_ssl_root_cert=str(tmp_path))


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", "must contain PEM CA certificates"),
        (b"not a certificate\n", "must contain PEM CA certificates"),
        (
            b"-----BEGIN CERTIFICATE-----\nnot base64\n-----END CERTIFICATE-----\n",
            "must contain PEM CA certificates",
        ),
    ],
)
def test_unparseable_ca_file_is_refused(tmp_path, content, reason):
    path = write_locked_ca(tmp_path / "mounted", content)
    try:
        refused(reason, database_ssl_root_cert=str(path))
    finally:
        unlock(tmp_path / "mounted")


def test_private_key_in_ca_file_is_refused(tmp_path):
    authority = make_authority("CA with key")
    server = make_server_cert(authority, ["db.internal"])
    path = write_locked_ca(tmp_path / "mounted", authority.pem + server.key_pem)
    try:
        refused("must not contain a private key", database_ssl_root_cert=str(path))
    finally:
        unlock(tmp_path / "mounted")


def test_leaf_certificate_without_a_ca_is_refused(tmp_path):
    server = make_server_cert(make_authority("issuer"), ["db.internal"])
    path = write_locked_ca(tmp_path / "mounted", server.cert_pem)
    try:
        refused(
            "must contain at least one CA certificate", database_ssl_root_cert=str(path)
        )
    finally:
        unlock(tmp_path / "mounted")


def test_ca_checks_do_not_run_outside_production(tmp_path):
    settings = make(
        app_env="development",
        auth_allowed_origins=test_config.DEV_ORIGIN,
        database_ssl_root_cert="relative/not/checked.pem",
        redis_url="redis://localhost:6379/0",
    )
    assert settings.app_env == "development"


# ───────────────────── CA file ownership and permissions ─────────────────────
@posix_only
def test_ca_file_owned_by_the_application_user_is_refused(locked, monkeypatch):
    monkeypatch.setattr(tls, "effective_uid", lambda: os.stat(locked).st_uid)
    refused(
        "must not be owned by the application user", database_ssl_root_cert=str(locked)
    )


@posix_only
@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        (0o464, "must not be group- or world-writable"),
        (0o446, "must not be group- or world-writable"),
        (0o644, "must not be writable by the application"),
    ],
)
def test_writable_ca_file_is_refused(locked, mode, reason):
    locked.parent.chmod(0o755)
    locked.chmod(mode)
    locked.parent.chmod(0o555)
    refused(reason, database_ssl_root_cert=str(locked))


@posix_only
def test_ca_file_in_a_writable_directory_is_refused(locked):
    locked.parent.chmod(0o755)
    refused(
        "must be in a directory the application cannot write to",
        database_ssl_root_cert=str(locked),
    )


@posix_only
def test_symlink_to_a_locked_ca_is_accepted(tmp_path, locked):
    links = tmp_path / "links"
    links.mkdir()
    (links / "ca.pem").symlink_to(locked)
    links.chmod(0o555)
    try:
        assert make(database_ssl_root_cert=str(links / "ca.pem")).is_production
    finally:
        links.chmod(0o755)


@posix_only
def test_symlink_into_a_writable_directory_is_refused(tmp_path, ca_pem):
    writable = tmp_path / "writable"
    writable.mkdir()
    target = writable / "ca.pem"
    target.write_bytes(ca_pem)
    target.chmod(0o444)
    links = tmp_path / "links"
    links.mkdir()
    (links / "ca.pem").symlink_to(target)
    links.chmod(0o555)
    try:
        refused(
            "must be in a directory the application cannot write to",
            database_ssl_root_cert=str(links / "ca.pem"),
        )
    finally:
        links.chmod(0o755)


def test_read_only_mount_is_modelled_by_os_access(locked, monkeypatch):
    """On a read-only mount os.access(W_OK) is False (EROFS) even for an owner
    with write bits; the real mount is exercised in the production image."""
    real_access = os.access

    def access(path, mode, **kwargs):
        if mode == os.W_OK:
            return False
        return real_access(path, mode, **kwargs)

    monkeypatch.setattr(os, "access", access)
    assert make(database_ssl_root_cert=str(locked)).is_production


# ───────────────────────── Redis (H2) ─────────────────────────
@pytest.mark.parametrize(
    "url",
    [
        f"redis://:{SENTINEL}@cache.internal:6379/0",
        "redis://cache.internal:6379/0",
    ],
)
def test_plain_redis_is_refused_in_production(url):
    refused("REDIS_URL must use rediss://", redis_url=url)


@pytest.mark.parametrize(
    "url",
    [
        "rediss://cache.internal:6380/0",
        "rediss://user@cache.internal:6380/0",
        "rediss://user:@cache.internal:6380/0",
    ],
)
def test_redis_password_is_required_in_production(url):
    refused("REDIS_URL must include a password", redis_url=url)


@pytest.mark.parametrize(
    "query",
    [
        "ssl_cert_reqs=none",
        "ssl_check_hostname=false",
        "ssl_ca_certs=/tmp/x.pem",
        "socket_timeout=5",
    ],
)
def test_query_parameters_in_redis_url_are_refused(query):
    url = f"rediss://:{SENTINEL}@cache.internal:6380/0?{query}"
    refused("REDIS_URL must not contain query parameters", redis_url=url)


def test_redis_url_with_user_and_password_is_accepted():
    settings = make(redis_url=f"rediss://app:{SENTINEL}@cache.internal:6380/2")
    assert settings.redis_url.startswith("rediss://")


@pytest.mark.parametrize(
    ("url", "match"),
    [
        (f"rediss://:{SENTINEL}@cache.internal:6380/db", "database must be a number"),
        (f"rediss://:{SENTINEL}@:6380/0", "must name the Redis host"),
        (f"rediss://:{SENTINEL}@cache.internal:notaport/0", "not a valid URL"),
    ],
)
def test_malformed_redis_urls_are_refused(url, match):
    refused(match, redis_url=url)


def test_redis_ca_is_optional(locked):
    assert make(redis_ssl_ca_certs=None).redis_ssl_ca_certs is None
    assert make(redis_ssl_ca_certs=str(locked)).redis_ssl_ca_certs == str(locked)


@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("", "REDIS_SSL_CA_CERTS must not be empty"),
        ("relative.pem", "REDIS_SSL_CA_CERTS must be an absolute path"),
    ],
)
def test_redis_ca_is_checked_like_the_database_ca(value, match):
    refused(match, redis_ssl_ca_certs=value)


def test_redis_ca_file_must_exist(tmp_path):
    refused(
        "REDIS_SSL_CA_CERTS must name an existing, readable file",
        redis_ssl_ca_certs=str(Path(tmp_path, "missing.pem")),
    )
