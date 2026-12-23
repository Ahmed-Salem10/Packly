"""Application settings, validated once at startup.

Values come from the process environment, then from ``.env`` (environment wins).
Validation failures raise ``ConfigError`` with a fixed message that names the
variable but never includes its value; pydantic's own errors are configured to
hide input values as well (``hide_input_in_errors``).
"""

import ipaddress
import os
from collections.abc import Iterable
from functools import lru_cache
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import parse_qsl, urlsplit

from dotenv import dotenv_values
from pydantic import Field, PositiveInt, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from packly.core.tls import CAFileProblem, check_ca_file

AppEnv = Literal["development", "test", "production"]
EmailProvider = Literal["console", "resend", "outbox"]

MIN_PRODUCTION_SECRET_LENGTH = 32
_MIN_DISTINCT_SECRET_CHARS = 8
# Case-insensitive substrings that mark a value as a placeholder, not a secret.
_PLACEHOLDER_MARKERS = (
    "change",
    "example",
    "placeholder",
    "dummy",
    "your",
    "replace",
    "secret",
    "password",
    "test",
    "ci-",
    "default",
    "sample",
    "insecure",
)


# Phase 7.2: sender domains production refuses (the documented placeholder
# and Resend's shared testing domain, which only reaches the account owner).
PLACEHOLDER_SENDER_DOMAINS = frozenset({"your-domain", "resend.dev"})


class ConfigError(Exception):
    """Invalid configuration. The message names the variable, never its value."""


# Retired variables. Rejected when the NAME is present anywhere (environment,
# dotenv file, init argument), whatever its value: "false", empty, or a bare
# `NAME` line with no "=" in .env. Names are compared case-insensitively, like
# pydantic-settings matches them. Each message is fixed and never shows a value.
_LEGACY_VARIABLES: dict[str, str] = {
    # Replaced by APP_ENV.
    "IS_PRODUCTION": (
        "IS_PRODUCTION is no longer supported: remove it and set "
        "APP_ENV=development, test or production."
    ),
    # Step 2.8 (H5, D5): unused; a key placed here would sit unvalidated.
    "LLM_KEY": (
        "LLM_KEY is no longer supported: it was never used. Remove it; "
        "do not store unused credentials in the configuration."
    ),
}

# Query parameters that would configure TLS from the URL. In production TLS is
# configured only by the application (DATABASE_SSL_ROOT_CERT).
_DATABASE_TLS_PARAMETERS = frozenset(
    {
        "ssl",
        "sslmode",
        "sslrootcert",
        "sslcert",
        "sslkey",
        "sslcrl",
        "sslpassword",
        "sslnegotiation",
        "direct_tls",
        "ssl_min_protocol_version",
        "ssl_max_protocol_version",
        "sslsni",
    }
)


def _configured_env_files(env_file: Any) -> list[str | os.PathLike[str]]:
    """The dotenv files the dotenv source was configured with, in order.

    Same shapes as pydantic-settings accepts: None, one ``str`` / ``os.PathLike``
    (including ``Path``), or a sequence of them.
    """
    if env_file is None:
        return []
    if isinstance(env_file, (str, os.PathLike)):
        return [env_file]
    return list(env_file)


def _resolve_env_file(file: str | os.PathLike[str], depth: int) -> Path | None:
    """Resolve one dotenv file exactly as pydantic-settings 2.16 does.

    Mirrors pydantic_settings.sources.utils._resolve_config_file (private, so it
    is reimplemented here rather than imported): expand ``~``; use the path if it
    exists (relative to the current directory); otherwise, for relative paths
    and ``depth > 0``, try the first ``depth`` parents of the current directory.
    FIFOs count as found, as they do for pydantic-settings.
    """
    path = Path(os.fspath(file)).expanduser()
    if path.is_file() or path.is_fifo():
        return path
    if depth <= 0 or path.is_absolute():
        return None
    for parent in islice(Path.cwd().parents, depth):
        candidate = parent / path
        if candidate.is_file() or candidate.is_fifo():
            return candidate
    return None


def _dotenv_has_legacy_variable(path: Path, encoding: str, name: str) -> bool:
    """Whether python-dotenv (the parser pydantic-settings uses) loads the name.

    Every key syntax it accepts counts: ``KEY=v``, bare ``KEY``, ``'KEY'=v``,
    ``export KEY=v``, ``KEY#comment``. Comments and other names do not.
    """
    if path.is_fifo():
        # A FIFO can be read only once; reading it here would leave nothing for
        # pydantic-settings. Not inspected (see known limitations).
        return False
    keys = dotenv_values(path, interpolate=False, encoding=encoding)
    return any(key.lower() == name.lower() for key in keys)


def _legacy_variable_present(
    init_kwargs: Iterable[str],
    env_files: list[str | os.PathLike[str]],
    env_file_depth: int,
    encoding: str,
    name: str,
) -> bool:
    lowered = name.lower()
    if any(key.lower() == lowered for key in init_kwargs):
        return True
    if any(key.lower() == lowered for key in os.environ):
        return True
    for env_file in env_files:
        path = _resolve_env_file(env_file, env_file_depth)
        if path is not None and _dotenv_has_legacy_variable(path, encoding, name):
            return True
    return False


def _secret_problem(value: str) -> str | None:
    """Why ``value`` is unacceptable as a production secret, or None.

    These checks reject obvious mistakes (short, placeholder or repetitive
    values). They cannot prove a value is random: generate secrets with a CSPRNG,
    e.g. ``python -c "import secrets; print(secrets.token_urlsafe(48))"``.
    """
    if len(value) < MIN_PRODUCTION_SECRET_LENGTH:
        return f"must be at least {MIN_PRODUCTION_SECRET_LENGTH} characters"
    lowered = value.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return "looks like a placeholder"
    if len(set(value)) < _MIN_DISTINCT_SECRET_CHARS:
        return "is too repetitive"
    return None


# Test-only defaults for the browser-auth settings (design 14.6). They apply
# ONLY when APP_ENV=test; every other environment must set both explicitly.
TEST_DEFAULT_ALLOWED_ORIGINS = ("https://test",)
TEST_DEFAULT_COOKIE_SECURE = True

# The refresh-recovery window may be shortened but never lengthened (D25).
MIN_REFRESH_RECOVERY_SECONDS = 5
MAX_REFRESH_RECOVERY_SECONDS = 30

_DEFAULT_PORTS = {"http": 80, "https": 443}


def parse_allowed_origins(raw: str, *, production: bool) -> tuple[str, ...]:
    """Validate AUTH_ALLOWED_ORIGINS and return canonical origins.

    Each entry must be ``scheme://host[:port]`` with no path, query, fragment,
    user info or wildcard, and not ``null``. Production accepts HTTPS only.
    The canonical form lower-cases scheme and host and drops a default port,
    exactly as the CSRF middleware canonicalizes the request's Origin.
    Never echoes the value back.
    """
    entries = [part.strip() for part in raw.split(",")]
    if not entries or any(not entry for entry in entries):
        raise ConfigError(
            "AUTH_ALLOWED_ORIGINS must be a comma-separated list of origins, "
            "with no empty entries."
        )
    origins: list[str] = []
    for entry in entries:
        origin = canonical_origin(entry)
        if origin is None:
            raise ConfigError(
                "AUTH_ALLOWED_ORIGINS contains an entry that is not an origin "
                "(scheme://host[:port], no path, query, wildcard or 'null')."
            )
        if production and not origin.startswith("https://"):
            raise ConfigError("AUTH_ALLOWED_ORIGINS must use https:// in production.")
        origins.append(origin)
    return tuple(dict.fromkeys(origins))


def canonical_origin(value: str) -> str | None:
    """``scheme://host[:port]`` in canonical form, or None if not an origin."""
    if not value or value.strip() != value or value.lower() == "null" or "*" in value:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    # Only "scheme://host[:port]" is an origin; a trailing "/" is a path too.
    if parts.path or parts.query or parts.fragment or "?" in value or "#" in value:
        return None
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def parse_forwarded_allow_ips(raw: str) -> list[str]:
    """Validate a FORWARDED_ALLOW_IPS value: explicit IPs or CIDR ranges only.

    Rejects ``*`` and catch-all ranges (``0.0.0.0/0``, ``::/0``) in every
    environment. Never echoes the value back.
    """
    entries = [part.strip() for part in raw.split(",")]
    if not entries or any(not entry for entry in entries):
        raise ConfigError(
            "FORWARDED_ALLOW_IPS must be a comma-separated list of IP addresses "
            "or CIDR ranges, with no empty entries."
        )
    for entry in entries:
        if entry == "*":
            raise ConfigError(
                "FORWARDED_ALLOW_IPS must not be '*': list the proxy addresses."
            )
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ConfigError(
                "FORWARDED_ALLOW_IPS contains an entry that is not an IP address "
                "or CIDR range."
            ) from None
        if network.prefixlen == 0:
            raise ConfigError(
                "FORWARDED_ALLOW_IPS must not trust every address "
                "(0.0.0.0/0 or ::/0): list the proxy addresses."
            )
    return entries


class Settings(BaseSettings):
    app_env: AppEnv  # required: development | test | production

    database_url: str
    redis_url: str
    # Production only (Step 2.8, H1/H2): absolute paths of mounted CA files.
    # Not read in development or test.
    database_ssl_root_cert: str | None = None  # required in production
    redis_ssl_ca_certs: str | None = None  # optional; else the system store

    max_attempts: PositiveInt = 5
    otp_secret_key: SecretStr
    otp_ttl: PositiveInt = 300

    jwt_secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_seconds: PositiveInt = 900

    # Browser sessions (Step 2.1 design, D2, D5, D25). The two security
    # settings below have defaults ONLY under APP_ENV=test (see
    # allowed_origins / cookie_secure); other environments must set them.
    auth_allowed_origins: str | None = None
    auth_cookie_secure: bool | None = None
    session_absolute_days: PositiveInt = 30
    session_idle_days: PositiveInt = 7
    session_refresh_recovery_seconds: int = MAX_REFRESH_RECOVERY_SECONDS

    # Phase 3 runtime (Step 3.0). Per-connection PostgreSQL limits for the API
    # and the worker (never for migrations), and the largest request body the
    # API accepts outside the file-upload route.
    db_statement_timeout_ms: int = 15_000
    db_lock_timeout_ms: int = 5_000
    max_request_body_bytes: int = 1_048_576
    # File storage: a private directory (a mounted volume in deployments),
    # never served directly. Production requires an absolute POSIX path with
    # no ".." segment (the image sets /data/files, its volume mount point);
    # a relative path would silently store tenant files under the working
    # directory of whichever process started the app.
    storage_root: str = "var/files"
    max_upload_bytes: int = Field(default=10 * 1_048_576, ge=1024, le=100 * 1_048_576)
    org_storage_quota_bytes: int = Field(default=1024 * 1_048_576, ge=1_048_576)
    # Phase 4 (PD-15): bounds against runaway use, not product limits.
    factory_max_capabilities: int = Field(default=200, ge=1, le=10_000)
    factory_max_gallery_images: int = Field(default=20, ge=1, le=200)
    # Phase 4, Step 4.3 (TD-11, TD-15): upload malware scanning. "none" scans
    # nothing (development and test only); production requires "clamd". The
    # timeout is a technical default, not a measurement (revisited by 4.B).
    scanner_backend: Literal["none", "clamd"] = "none"
    clamd_host: str | None = None
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    scanner_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    # Phase 4, Step 4.4 (PD-4, PD-23): hours after a change request or a
    # rejection before a new submission; 0 (the default) is off.
    verification_resubmit_cooldown_hours: int = Field(default=0, ge=0, le=720)
    # Phase 5 (FR-RFQ-07): the shortest time between publishing an RFQ and
    # its quotation deadline. One hour; only APP_ENV=test may shorten it, so
    # browser tests can watch a deadline pass (Step 5.5).
    rfq_min_deadline_seconds: int = Field(default=3600, ge=1, le=3600)
    # Phase 6A.5 (E1, A-9.3): factory suggestions. Off by default in every
    # environment; when off the route answers 404 before authentication.
    # Read only from PACKLY_FACTORY_SUGGESTIONS_ENABLED. Production stays off
    # until G-Eval and the O-3b capacity facts (decision record A-9.10).
    factory_suggestions_enabled: bool = Field(
        default=False, validation_alias="PACKLY_FACTORY_SUGGESTIONS_ENABLED"
    )
    # Step 3.3: the API's internal metrics port (unset = no metrics server).
    # Served by a separate listener, never by the public application, and
    # bound to loopback unless the deployment sets an internal interface.
    metrics_port: int | None = None
    metrics_host: str = "127.0.0.1"
    # Step 3.4: Resend webhook signing secret ("whsec_..."). Unset = the
    # webhook endpoint answers 404 (Q8: enabled with hosting).
    resend_webhook_secret: SecretStr | None = None

    # The same variable uvicorn reads for --forwarded-allow-ips. Required in
    # production; when unset elsewhere, uvicorn trusts only 127.0.0.1 and ::1.
    forwarded_allow_ips: str | None = None

    # Email delivery for sign-in codes. "console" writes the code to the log
    # (development and test only); "resend" sends it through the Resend API
    # and is the only provider accepted in production.
    email_provider: EmailProvider = "console"
    resend_api_key: SecretStr | None = None
    email_from: str | None = None  # e.g. "Packly <no-reply@your-domain>"
    # "outbox" (O8): writes each code to a file in this directory so browser
    # end-to-end tests can read it. Accepted ONLY under APP_ENV=test.
    email_outbox_dir: str | None = None

    # Sign-in with Google (OpenID Connect). Both or neither; unset = off.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Default sources and order; first reject retired variables."""
        # Read from the dotenv source itself, so per-call overrides
        # (_env_file, _env_file_depth, _env_file_encoding) are honoured.
        for name, message in _LEGACY_VARIABLES.items():
            if _legacy_variable_present(
                getattr(init_settings, "init_kwargs", {}),
                _configured_env_files(getattr(dotenv_settings, "env_file", None)),
                getattr(dotenv_settings, "env_file_depth", 0) or 0,
                getattr(dotenv_settings, "env_file_encoding", None) or "utf-8",
                name,
            ):
                raise ConfigError(message)
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    @property
    def is_production(self) -> bool:
        """Derived from APP_ENV; not a configurable setting."""
        return self.app_env == "production"

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if not self.database_url.startswith("postgresql+asyncpg://"):
            raise ConfigError("DATABASE_URL must use the postgresql+asyncpg:// scheme.")
        if not self.redis_url.startswith(("redis://", "rediss://")):
            raise ConfigError("REDIS_URL must use the redis:// or rediss:// scheme.")

        proxies = (self.forwarded_allow_ips or "").strip()
        if proxies:
            parse_forwarded_allow_ips(proxies)

        self._validate_email_provider()
        self._validate_auth()
        self._validate_google()
        if self.rfq_min_deadline_seconds != 3600 and self.app_env != "test":
            raise ConfigError(
                "RFQ_MIN_DEADLINE_SECONDS may differ from 3600 only with APP_ENV=test."
            )

        if self.is_production:
            self._validate_production(proxies)
        return self

    @property
    def allowed_origins(self) -> tuple[str, ...]:
        """Canonical allowed browser origins (validated at startup)."""
        if self.auth_allowed_origins is None:
            return TEST_DEFAULT_ALLOWED_ORIGINS  # only reachable under APP_ENV=test
        return parse_allowed_origins(
            self.auth_allowed_origins, production=self.is_production
        )

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is None:
            return TEST_DEFAULT_COOKIE_SECURE  # only reachable under APP_ENV=test
        return self.auth_cookie_secure

    def _validate_google(self) -> None:
        # Compose passes unset optional values as empty strings.
        self.google_client_id = (self.google_client_id or "").strip() or None
        secret = self.google_client_secret
        if secret is not None and not secret.get_secret_value().strip():
            self.google_client_secret = None
        if (self.google_client_id is None) != (self.google_client_secret is None):
            raise ConfigError(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set together."
            )
        if self.google_client_id is not None and not self.google_client_id.endswith(
            ".apps.googleusercontent.com"
        ):
            raise ConfigError(
                "GOOGLE_CLIENT_ID must be an OAuth client id ending in "
                ".apps.googleusercontent.com."
            )

    def _validate_auth(self) -> None:
        if self.app_env != "test":
            if self.auth_allowed_origins is None:
                raise ConfigError(
                    "AUTH_ALLOWED_ORIGINS is required (the browser origins allowed "
                    "to call the authentication endpoints)."
                )
            if self.auth_cookie_secure is None:
                raise ConfigError("AUTH_COOKIE_SECURE is required (true or false).")
        if self.auth_allowed_origins is not None:
            parse_allowed_origins(
                self.auth_allowed_origins, production=self.is_production
            )
        if self.auth_cookie_secure is False and self.app_env != "development":
            raise ConfigError(
                "AUTH_COOKIE_SECURE=false is allowed only with APP_ENV=development."
            )
        if self.session_idle_days > self.session_absolute_days:
            raise ConfigError(
                "SESSION_IDLE_DAYS must not exceed SESSION_ABSOLUTE_DAYS."
            )
        for name, value, low, high in (
            ("DB_STATEMENT_TIMEOUT_MS", self.db_statement_timeout_ms, 100, 300_000),
            ("DB_LOCK_TIMEOUT_MS", self.db_lock_timeout_ms, 100, 60_000),
            ("MAX_REQUEST_BODY_BYTES", self.max_request_body_bytes, 1_024, 10_485_760),
        ):
            if isinstance(value, bool) or not low <= value <= high:
                raise ConfigError(f"{name} must be between {low} and {high}.")
        if self.metrics_port is not None and (
            isinstance(self.metrics_port, bool)
            or not 1024 <= self.metrics_port <= 65535
        ):
            raise ConfigError("METRICS_PORT must be between 1024 and 65535.")
        if self.resend_webhook_secret is not None:
            from packly.runtime.email.signing import decode_secret

            try:
                decode_secret(self.resend_webhook_secret.get_secret_value())
            except ValueError:
                raise ConfigError(
                    "RESEND_WEBHOOK_SECRET must be the 'whsec_...' signing secret."
                ) from None
        if self.db_lock_timeout_ms > self.db_statement_timeout_ms:
            raise ConfigError(
                "DB_LOCK_TIMEOUT_MS must not exceed DB_STATEMENT_TIMEOUT_MS."
            )
        window = self.session_refresh_recovery_seconds
        if isinstance(window, bool) or not (
            MIN_REFRESH_RECOVERY_SECONDS <= window <= MAX_REFRESH_RECOVERY_SECONDS
        ):
            raise ConfigError(
                "SESSION_REFRESH_RECOVERY_SECONDS must be between "
                f"{MIN_REFRESH_RECOVERY_SECONDS} and {MAX_REFRESH_RECOVERY_SECONDS}."
            )

    def _validate_email_provider(self) -> None:
        if self.is_production and self.email_provider != "resend":
            raise ConfigError("EMAIL_PROVIDER must be 'resend' in production.")
        if self.email_provider == "outbox":
            if self.app_env != "test":
                raise ConfigError(
                    "EMAIL_PROVIDER=outbox is accepted only with APP_ENV=test."
                )
            if not (self.email_outbox_dir or "").strip():
                raise ConfigError(
                    "EMAIL_OUTBOX_DIR is required when EMAIL_PROVIDER=outbox."
                )
            return
        if self.email_provider != "resend":
            return
        key = (
            self.resend_api_key.get_secret_value().strip()
            if self.resend_api_key
            else ""
        )
        if not key:
            raise ConfigError("RESEND_API_KEY is required when EMAIL_PROVIDER=resend.")
        sender = (self.email_from or "").strip()
        if "@" not in sender:
            raise ConfigError(
                "EMAIL_FROM must be a sender address (for example "
                "'Packly <no-reply@your-domain>') when EMAIL_PROVIDER=resend."
            )
        if self.is_production:
            self._validate_production_email(key, sender)

    def _validate_production_email(self, key: str, sender: str) -> None:
        """Phase 7.2: refuse configurations that cannot deliver, or that would
        silently lose bounce and complaint handling. Error messages never
        contain the key."""
        from email.utils import parseaddr

        if not key.startswith("re_"):
            raise ConfigError("RESEND_API_KEY does not look like a Resend API key.")
        if any(c in sender for c in ("\r", "\n", "\x00")):
            raise ConfigError("EMAIL_FROM must be a single line.")
        _, address = parseaddr(sender)
        local, _, domain = address.rpartition("@")
        domain = domain.lower()
        if domain in PLACEHOLDER_SENDER_DOMAINS or domain.endswith(".resend.dev"):
            raise ConfigError(
                "EMAIL_FROM uses a placeholder or shared testing domain; use the "
                "verified sending domain."
            )
        if not local or "." not in domain.strip(".") or " " in address:
            raise ConfigError("EMAIL_FROM must contain one valid sender address.")
        if self.resend_webhook_secret is None:
            raise ConfigError(
                "RESEND_WEBHOOK_SECRET is required in production: without the "
                "signed delivery webhook, bounces and complaints are never "
                "recorded and suppressed addresses keep receiving mail."
            )

    def _validate_production(self, proxies: str) -> None:
        if not proxies:
            raise ConfigError(
                "FORWARDED_ALLOW_IPS is required in production: list the "
                "addresses of the reverse proxies in front of the app."
            )
        jwt = self.jwt_secret_key.get_secret_value()
        otp = self.otp_secret_key.get_secret_value()
        for name, value in (("JWT_SECRET_KEY", jwt), ("OTP_SECRET_KEY", otp)):
            problem = _secret_problem(value)
            if problem:
                raise ConfigError(f"{name} {problem} (production).")
        if jwt == otp:
            raise ConfigError(
                "JWT_SECRET_KEY and OTP_SECRET_KEY must be different (production)."
            )
        self._validate_database_tls()
        self._validate_redis_tls()
        self._validate_storage_root()
        self._validate_scanner()

    def _validate_scanner(self) -> None:
        if self.scanner_backend != "clamd":
            raise ConfigError(
                "SCANNER_BACKEND must be 'clamd' in production: uploads are "
                "malware-scanned and fail closed."
            )
        if not self.clamd_host:
            raise ConfigError("CLAMD_HOST is required when SCANNER_BACKEND=clamd.")

    def _validate_storage_root(self) -> None:
        root = PurePosixPath(self.storage_root)
        if not root.is_absolute() or ".." in root.parts or root == PurePosixPath("/"):
            raise ConfigError(
                "STORAGE_ROOT must be an absolute path to a dedicated directory "
                "(production), e.g. /data/files."
            )

    # ───── Step 2.8, H1/H2: verified TLS to the data stores (no exception) ─────
    def _validate_database_tls(self) -> None:
        try:
            query = parse_qsl(urlsplit(self.database_url).query, keep_blank_values=True)
        except ValueError:
            raise ConfigError("DATABASE_URL is not a valid URL.") from None
        if any(key.lower() in _DATABASE_TLS_PARAMETERS for key, _ in query):
            raise ConfigError(
                "DATABASE_URL must not contain TLS parameters (ssl, sslmode, "
                "sslrootcert, ...) in production: TLS is always verified, with "
                "the CA in DATABASE_SSL_ROOT_CERT."
            )
        path = (self.database_ssl_root_cert or "").strip()
        if not path:
            raise ConfigError(
                "DATABASE_SSL_ROOT_CERT is required in production: the absolute "
                "path of the mounted CA certificate of the database server."
            )
        _check_ca("DATABASE_SSL_ROOT_CERT", path)

    def _validate_redis_tls(self) -> None:
        if not self.redis_url.startswith("rediss://"):
            raise ConfigError("REDIS_URL must use rediss:// (TLS) in production.")
        try:
            parts = urlsplit(self.redis_url)
            parts.port  # noqa: B018 - raises ValueError for an invalid port
        except ValueError:
            raise ConfigError("REDIS_URL is not a valid URL.") from None
        if not parts.hostname:
            raise ConfigError("REDIS_URL must name the Redis host.")
        if parts.query or parts.fragment or "?" in self.redis_url:
            raise ConfigError(
                "REDIS_URL must not contain query parameters in production: "
                "TLS verification is configured by the application."
            )
        if not parts.password:
            raise ConfigError(
                "REDIS_URL must include a password in production "
                "(rediss://:password@host:port/db)."
            )
        database = parts.path.lstrip("/")
        if database and not database.isdigit():
            raise ConfigError("REDIS_URL database must be a number.")
        if self.redis_ssl_ca_certs is not None:
            path = self.redis_ssl_ca_certs.strip()
            if not path:
                raise ConfigError("REDIS_SSL_CA_CERTS must not be empty when set.")
            _check_ca("REDIS_SSL_CA_CERTS", path)


def _check_ca(name: str, path: str) -> None:
    try:
        check_ca_file(path)
    except CAFileProblem as problem:
        raise ConfigError(f"{name} {problem.reason} (production).") from None


@lru_cache
def get_settings() -> Settings:
    return Settings()
