"""Production TLS for PostgreSQL and Redis (Phase 2, Step 2.8, H1/H2).

Production connects to both data stores only over verified TLS: the server
certificate must chain to a trusted CA and name the host the application
connects to. There is no setting that turns verification off.

* PostgreSQL trusts exactly the CA file in ``DATABASE_SSL_ROOT_CERT``.
* Redis trusts exactly the CA file in ``REDIS_SSL_CA_CERTS`` when it is set,
  otherwise the system trust store of the image.

CA files are checked before use (``check_ca_file``): whoever can replace the
file can impersonate the data store, so it must not be writable by the
application. The checks see only what this process can see (see
docs/operations/production-datastores.md for their limits).

Every refusal is a fixed reason that never contains a path, URL or value.
"""

import os
import ssl
import stat
import sys
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

from redis.asyncio.connection import SSLConnection
from redis.connection import SSLConnection as SyncSSLConnection

if TYPE_CHECKING:  # pragma: no cover
    from packly.core.config import Settings

MINIMUM_TLS_VERSION = ssl.TLSVersion.TLSv1_2


class CAFileProblem(Exception):
    """A CA file cannot be trusted. ``reason`` is a fixed phrase, no values."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def effective_uid() -> int:
    """The process's effective UID (a function so tests can vary it)."""
    if sys.platform == "win32":  # pragma: no cover - never called there
        raise RuntimeError("POSIX user ids are not available on Windows")
    return os.geteuid()


def _writable(path: str) -> bool:
    effective = os.access in os.supports_effective_ids
    return os.access(path, os.W_OK, effective_ids=effective)


def check_ca_file(path: str) -> None:
    """Refuse a CA file the application could not trust. Raises CAFileProblem.

    Symlinks are followed (Kubernetes projects secrets through them); the
    directory of the link and of its target must both be read-only to us.
    Ownership and write checks need POSIX; the production image is Linux.
    """
    if not os.path.isabs(path):
        raise CAFileProblem("must be an absolute path")
    try:
        st = os.stat(path)  # follows symlinks
    except OSError:
        raise CAFileProblem("must name an existing, readable file") from None
    if not stat.S_ISREG(st.st_mode):
        raise CAFileProblem("must name a regular file")
    if os.name == "posix":
        if st.st_uid == effective_uid():
            raise CAFileProblem("must not be owned by the application user")
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise CAFileProblem("must not be group- or world-writable")
        if _writable(path):
            raise CAFileProblem("must not be writable by the application")
        directories = {os.path.dirname(path), os.path.dirname(os.path.realpath(path))}
        if any(_writable(directory) for directory in directories):
            raise CAFileProblem(
                "must be in a directory the application cannot write to"
            )
    try:
        with open(path, "rb") as handle:
            content = handle.read()
    except OSError:
        raise CAFileProblem("must name an existing, readable file") from None
    if b"PRIVATE KEY" in content:
        raise CAFileProblem("must not contain a private key")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        context.load_verify_locations(cafile=path)
    except (ssl.SSLError, ValueError, OSError):
        raise CAFileProblem("must contain PEM CA certificates") from None
    if not context.get_ca_certs():
        raise CAFileProblem("must contain at least one CA certificate")


def verified_client_context(cafile: str | None) -> ssl.SSLContext:
    """A client context that verifies the chain and the host name.

    With ``cafile`` only that file is trusted; without it, the system store.
    """
    if cafile is None:
        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    else:
        # Any of cafile/capath/cadata makes create_default_context load ONLY
        # those, not the system store.
        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=cafile)
    context.minimum_version = MINIMUM_TLS_VERSION
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise RuntimeError("TLS context does not verify the server")  # pragma: no cover
    return context


def database_connect_args(
    settings: "Settings", *, timeouts: bool = True
) -> dict[str, Any]:
    """``connect_args`` for the SQLAlchemy engine.

    Production: ``ssl`` is a verifying context, so asyncpg uses
    ``sslmode=require`` semantics with our context: TLS or no connection,
    never a plain-text retry.

    Every environment (Phase 3, Step 3.0, D3.11): with ``timeouts`` each
    connection starts with ``statement_timeout`` and ``lock_timeout``, so a
    stuck query or a long lock wait fails instead of holding a pooled
    connection. Migrations pass ``timeouts=False``: DDL may legitimately run
    long, and is run deliberately by an operator.
    """
    args: dict[str, Any] = {}
    if timeouts:
        args["server_settings"] = {
            "statement_timeout": str(settings.db_statement_timeout_ms),
            "lock_timeout": str(settings.db_lock_timeout_ms),
        }
    if not settings.is_production:
        return args
    if settings.database_ssl_root_cert is None:  # refused by Settings already
        raise RuntimeError("DATABASE_SSL_ROOT_CERT is required in production")
    args["ssl"] = verified_client_context(settings.database_ssl_root_cert)
    return args


def redis_connection_kwargs(settings: "Settings") -> dict[str, Any]:
    """Pool arguments for a production ``rediss://`` URL (already validated).

    Built from the URL's parts only, never via ``from_url``: redis-py 8.1 lets
    URL query parameters override keyword arguments (``kwargs.update`` in
    ``ConnectionPool.from_url``), and Settings refuse any query in production.
    """
    parts = urlsplit(settings.redis_url)
    database = (parts.path or "/0").lstrip("/") or "0"
    return {
        "tls_context": verified_client_context(settings.redis_ssl_ca_certs),
        "host": parts.hostname,
        "port": parts.port or 6379,
        "db": int(database),
        "username": unquote(parts.username) if parts.username else None,
        "password": unquote(parts.password or ""),
    }


class VerifiedSyncSSLConnection(SyncSSLConnection):
    """The synchronous twin of ``VerifiedSSLConnection`` (rate-limit storage)."""

    def __init__(self, *, tls_context: ssl.SSLContext, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.tls_context = tls_context

    def _wrap_socket_with_ssl(self, sock: Any) -> Any:
        return self.tls_context.wrap_socket(sock, server_hostname=self.host)


class VerifiedSSLConnection(SSLConnection):
    """redis-py SSL connection that uses exactly the context we give it.

    redis-py 8.1 builds its own context from the system store and ADDS a
    configured CA to it; this class replaces that context, so a configured
    CA is the only trust anchor (D1), as for PostgreSQL.
    """

    def __init__(self, *, tls_context: ssl.SSLContext, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.tls_context = tls_context

    def _connection_arguments(self) -> Any:
        arguments = dict(super()._connection_arguments())
        arguments["ssl"] = self.tls_context
        return arguments
