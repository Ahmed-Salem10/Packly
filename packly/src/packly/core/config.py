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
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import PositiveInt, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

AppEnv = Literal["development", "test", "production"]
EmailProvider = Literal["console", "resend"]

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


class ConfigError(Exception):
    """Invalid configuration. The message names the variable, never its value."""


# Replaced by APP_ENV. Rejected when the NAME is present anywhere, whatever its
# value: "false", empty, or a bare `IS_PRODUCTION` line with no "=" in .env.
# Names are compared case-insensitively, like pydantic-settings matches them.
_LEGACY_VARIABLE = "IS_PRODUCTION"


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


def _dotenv_has_legacy_variable(path: Path, encoding: str) -> bool:
    """Whether python-dotenv (the parser pydantic-settings uses) loads the name.

    Every key syntax it accepts counts: ``KEY=v``, bare ``KEY``, ``'KEY'=v``,
    ``export KEY=v``, ``KEY#comment``. Comments and other names do not.
    """
    if path.is_fifo():
        # A FIFO can be read only once; reading it here would leave nothing for
        # pydantic-settings. Not inspected (see known limitations).
        return False
    keys = dotenv_values(path, interpolate=False, encoding=encoding)
    name = _LEGACY_VARIABLE.lower()
    return any(key.lower() == name for key in keys)


def _legacy_variable_present(
    init_kwargs: Iterable[str],
    env_files: list[str | os.PathLike[str]],
    env_file_depth: int,
    encoding: str,
) -> bool:
    name = _LEGACY_VARIABLE.lower()
    if any(key.lower() == name for key in init_kwargs):
        return True
    if any(key.lower() == name for key in os.environ):
        return True
    for env_file in env_files:
        path = _resolve_env_file(env_file, env_file_depth)
        if path is not None and _dotenv_has_legacy_variable(path, encoding):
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
    # Unused by the application today; kept optional by decision.
    llm_key: SecretStr | None = None

    max_attempts: PositiveInt = 5
    otp_secret_key: SecretStr
    otp_ttl: PositiveInt = 300

    jwt_secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_seconds: PositiveInt = 900
    refresh_token_expire_days: PositiveInt = 30

    # The same variable uvicorn reads for --forwarded-allow-ips. Required in
    # production; when unset elsewhere, uvicorn trusts only 127.0.0.1 and ::1.
    forwarded_allow_ips: str | None = None

    # Email delivery for sign-in codes. "console" writes the code to the log
    # (development and test only); "resend" sends it through the Resend API
    # and is the only provider accepted in production.
    email_provider: EmailProvider = "console"
    resend_api_key: SecretStr | None = None
    email_from: str | None = None  # e.g. "Packly <no-reply@your-domain>"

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
        """Default sources and order; first reject the legacy variable."""
        # Read from the dotenv source itself, so per-call overrides
        # (_env_file, _env_file_depth, _env_file_encoding) are honoured.
        if _legacy_variable_present(
            getattr(init_settings, "init_kwargs", {}),
            _configured_env_files(getattr(dotenv_settings, "env_file", None)),
            getattr(dotenv_settings, "env_file_depth", 0) or 0,
            getattr(dotenv_settings, "env_file_encoding", None) or "utf-8",
        ):
            raise ConfigError(
                "IS_PRODUCTION is no longer supported: remove it and set "
                "APP_ENV=development, test or production."
            )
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

        if self.is_production:
            self._validate_production(proxies)
        return self

    def _validate_email_provider(self) -> None:
        if self.is_production and self.email_provider != "resend":
            raise ConfigError("EMAIL_PROVIDER must be 'resend' in production.")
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
