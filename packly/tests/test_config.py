"""Settings validation (APP_ENV, secrets, proxies, legacy variables).

DB-free. Every Settings object is built with ``_env_file=None`` (or a temporary
dotenv file) and explicit values, so the developer's ``.env`` is never read.
All values are fabricated; SENTINEL markers check that no value leaks.
"""

import base64
from pathlib import Path
from typing import Any

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError
from pydantic_settings import SettingsConfigDict

from packly.core import tls
from packly.core.config import ConfigError, Settings, parse_forwarded_allow_ips
from tests.tls_helpers import make_authority, unlock, write_locked_ca

SENTINEL = "SENTINELq7Zk"
DB = f"postgresql+asyncpg://u:{SENTINEL}pw@db.internal:5432/packly"
# Production needs rediss:// with a password (Step 2.8, H2); fine elsewhere too.
REDIS = f"rediss://:{SENTINEL}redis@cache.internal:6380/0"
# Fixed, marker-free, 40-character values (not real secrets).
JWT_STRONG = "Qm7vK2pX9rLwZ4nB8hJ3fD6gY1yC5sAeUo0iRj4N"
OTP_STRONG = "Hx3bN8mQ2vL6zR9kW4pF7jD1gS5cY0tUe8aMo2Ki"
PROXIES = "10.0.0.0/8"
# Fake Resend key: carries the sentinel so leak checks can find it.
RESEND_KEY = f"re_fake_{SENTINEL}_not_a_real_key"
SENDER = "Packly <no-reply@example.invalid>"
# Phase 7.2: production requires the webhook signing secret. Fake: base64 of
# 24 zero-digit bytes, never a real secret. Built here, not written out: secret
# scanners report the finished value.
WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"0" * 24).decode()

_ENV_VARS = (
    "APP_ENV",
    "IS_PRODUCTION",
    "FORWARDED_ALLOW_IPS",
    "DATABASE_URL",
    "REDIS_URL",
    "JWT_SECRET_KEY",
    "OTP_SECRET_KEY",
    "JWT_ALGORITHM",
    "LLM_KEY",
    "DATABASE_SSL_ROOT_CERT",
    "REDIS_SSL_CA_CERTS",
    "EMAIL_PROVIDER",
    "RESEND_API_KEY",
    "EMAIL_FROM",
    "EMAIL_OUTBOX_DIR",
    "RESEND_WEBHOOK_SECRET",
    "AUTH_ALLOWED_ORIGINS",
    "AUTH_COOKIE_SECURE",
    "SESSION_ABSOLUTE_DAYS",
    "SESSION_IDLE_DAYS",
    "SESSION_REFRESH_RECOVERY_SECONDS",
    "SCANNER_BACKEND",
    "CLAMD_HOST",
    "CLAMD_PORT",
    "SCANNER_TIMEOUT_SECONDS",
)
APP_ORIGIN = "https://app.example.invalid"
DEV_ORIGIN = "http://localhost:5173"


CA_FILE: str = ""  # set by _database_ca for every test


@pytest.fixture(scope="session")
def _session_ca(tmp_path_factory):
    directory = tmp_path_factory.mktemp("config-ca") / "mounted"
    path = write_locked_ca(directory, make_authority("Packly config test CA").pem)
    yield str(path)
    unlock(directory)


@pytest.fixture(autouse=True)
def _database_ca(_session_ca, monkeypatch):
    """A valid production CA file for make(). It is owned by the test user,
    so the owner check is pointed at another UID here; tests/test_tls_config.py
    tests that check with the real UID."""
    global CA_FILE
    CA_FILE = _session_ca
    monkeypatch.setattr(tls, "effective_uid", lambda: -1)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Only the values passed to make() count, not the test process environment."""
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def make(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "production",
        "database_url": DB,
        "redis_url": REDIS,
        "jwt_secret_key": JWT_STRONG,
        "otp_secret_key": OTP_STRONG,
        "forwarded_allow_ips": PROXIES,
        "email_provider": "resend",
        "resend_api_key": RESEND_KEY,
        "email_from": SENDER,
        "resend_webhook_secret": WEBHOOK_SECRET,
        "auth_allowed_origins": APP_ORIGIN,
        "auth_cookie_secure": True,
        "database_ssl_root_cert": CA_FILE,
        "storage_root": "/data/files",
        "scanner_backend": "clamd",
        "clamd_host": "clamd.internal",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def assert_no_leak(exc: BaseException, *values: str) -> None:
    text = f"{exc}\n{exc!r}"
    for value in (SENTINEL, *values):
        assert value not in text


# ───────────────────────── APP_ENV ─────────────────────────
@pytest.mark.parametrize("env", ["development", "test", "production"])
def test_valid_app_env(env):
    settings = make(app_env=env)
    assert settings.app_env == env
    assert settings.is_production is (env == "production")


def test_app_env_is_required():
    with pytest.raises(ValidationError, match="app_env"):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            database_url=DB,
            redis_url=REDIS,
            jwt_secret_key=JWT_STRONG,
            otp_secret_key=OTP_STRONG,
        )


@pytest.mark.parametrize("env", ["prod", "Production", "dev", "", f"x{SENTINEL}"])
def test_invalid_app_env_is_rejected_without_echo(env):
    with pytest.raises(ValidationError) as exc:
        make(app_env=env)
    assert_no_leak(exc.value)


# ───────────────────────── Legacy IS_PRODUCTION ─────────────────────────
LEGACY_MESSAGE = "IS_PRODUCTION is no longer supported"


def make_from_dotenv(env_file):
    return Settings(  # type: ignore[call-arg]
        _env_file=env_file,
        app_env="development",
        database_url=DB,
        redis_url=REDIS,
        jwt_secret_key="dev-jwt",
        otp_secret_key="dev-otp",
        auth_allowed_origins=DEV_ORIGIN,
        auth_cookie_secure=False,
    )


@pytest.mark.parametrize("value", ["false", "true", "0", "", "   "])
def test_legacy_is_production_from_environment_is_rejected(monkeypatch, value):
    monkeypatch.setenv("IS_PRODUCTION", value)
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE) as exc:
        make(app_env="development")
    assert_no_leak(exc.value)


def test_legacy_is_production_lowercase_environment_name_is_rejected(monkeypatch):
    monkeypatch.setenv("is_production", "false")
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        make(app_env="development")


@pytest.mark.parametrize(
    "line",
    [
        "IS_PRODUCTION=false",
        "IS_PRODUCTION=true",
        "IS_PRODUCTION=",
        "IS_PRODUCTION=   ",
        'IS_PRODUCTION=""',
        "IS_PRODUCTION",  # bare name, no "=": python-dotenv reads it as None
        "is_production=false",
        "export IS_PRODUCTION=false",
        "  IS_PRODUCTION = false",
        # Key syntaxes python-dotenv also loads (missed by the earlier regex):
        "'IS_PRODUCTION'=true",
        "'IS_PRODUCTION'",
        "  export   'IS_PRODUCTION'",
        "IS_PRODUCTION#comment",
        "IS_PRODUCTION=false # trailing comment",
        "export\tIS_PRODUCTION=1",
        "Is_Production=1",
        "'is_production'=false",
    ],
)
def test_legacy_is_production_from_dotenv_is_rejected(tmp_path, line):
    env_file = tmp_path / ".env"
    env_file.write_text(f"APP_ENV=development\n{line}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        make_from_dotenv(env_file)


@pytest.mark.parametrize("key", ["IS_PRODUCTION", "is_production"])
@pytest.mark.parametrize("value", [False, True, "false", None])
def test_legacy_is_production_as_init_argument_is_rejected(key, value):
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        make(app_env="development", **{key: value})


@pytest.mark.parametrize(
    "line",
    [
        "# IS_PRODUCTION=false",
        "#IS_PRODUCTION",
        "   # export IS_PRODUCTION=true",
        "IS_PRODUCTION_NOTE=x",
        "MY_IS_PRODUCTION=false",
        "IS_PRODUCTIONS=1",
        "'IS_PRODUCTION_X'=1",
        "NOTE=IS_PRODUCTION",
        # The name inside a multi-line quoted VALUE is not a key:
        'NOTE="first line\nIS_PRODUCTION=true"',
    ],
)
def test_similar_names_and_comments_are_not_legacy(tmp_path, line):
    env_file = tmp_path / ".env"
    env_file.write_text(f"{line}\n", encoding="utf-8")
    assert make_from_dotenv(env_file).app_env == "development"


ORACLE_LINES = [
    "IS_PRODUCTION=1",
    "IS_PRODUCTION",
    "'IS_PRODUCTION'=1",
    "IS_PRODUCTION#c",
    "  export   'IS_PRODUCTION'  ",
    "is_production=",
    '"IS_PRODUCTION"=1',
    "IS_PRODUCTION:1",
    "IS PRODUCTION=1",
    "#IS_PRODUCTION=1",
    "IS_PRODUCTION_X=1",
    'X="a\nIS_PRODUCTION=1"',
    "=IS_PRODUCTION",
]


@pytest.mark.parametrize("line", ORACLE_LINES)
def test_rejected_exactly_when_python_dotenv_loads_the_name(tmp_path, line):
    """The check agrees with the parser pydantic-settings uses, line by line."""
    env_file = tmp_path / ".env"
    env_file.write_text(f"{line}\n", encoding="utf-8")
    loaded = any(
        key.lower() == "is_production"
        for key in dotenv_values(env_file, interpolate=False)
    )
    if loaded:
        with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
            make_from_dotenv(env_file)
    else:
        assert make_from_dotenv(env_file).app_env == "development"


def test_oracle_covers_both_outcomes(tmp_path):
    outcomes = set()
    for index, line in enumerate(ORACLE_LINES):
        env_file = tmp_path / f"{index}.env"
        env_file.write_text(f"{line}\n", encoding="utf-8")
        outcomes.add("IS_PRODUCTION" in {k.upper() for k in dotenv_values(env_file)})
    assert outcomes == {True, False}


@pytest.mark.parametrize("encoding", ["utf-16", "latin-1"])
def test_dotenv_is_read_with_the_configured_encoding(tmp_path, encoding):
    env_file = tmp_path / ".env"
    env_file.write_text("NOTE=caf\u00e9\nIS_PRODUCTION=false\n", encoding=encoding)
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        Settings(  # type: ignore[call-arg]
            _env_file=env_file,
            _env_file_encoding=encoding,
            app_env="development",
            database_url=DB,
            redis_url=REDIS,
            jwt_secret_key="dev-jwt",
            otp_secret_key="dev-otp",
            auth_allowed_origins=DEV_ORIGIN,
            auth_cookie_secure=False,
        )


def test_dotenv_without_legacy_variable_loads(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"APP_ENV=development\nDATABASE_URL={DB}\nREDIS_URL={REDIS}\n"
        "JWT_SECRET_KEY=dev-jwt\nOTP_SECRET_KEY=dev-otp\n"
        f"AUTH_ALLOWED_ORIGINS={DEV_ORIGIN}\nAUTH_COOKIE_SECURE=false\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=env_file)  # type: ignore[call-arg]
    assert settings.app_env == "development"
    assert settings.is_production is False
    assert settings.allowed_origins == (DEV_ORIGIN,)
    assert settings.cookie_secure is False


def test_is_production_is_derived_not_a_field():
    assert "is_production" not in Settings.model_fields
    assert isinstance(Settings.__dict__["is_production"], property)


# ───────────────────── Dotenv path resolution (legacy check) ─────────────────────
# The legacy check must inspect exactly the files pydantic-settings loads. Each
# test therefore pairs "a clean file at this path IS loaded" (OTP_TTL=123 is
# applied) with "a legacy file at the same path is rejected".
CLEAN = "OTP_TTL=123\n"
LEGACY = "IS_PRODUCTION=false\n"
DEFAULT_OTP_TTL = 300


class PathLikeFile:
    """An os.PathLike that is not a pathlib.Path."""

    def __init__(self, path: Any) -> None:
        self._path = str(path)

    def __fspath__(self) -> str:
        return self._path


PATH_FORMS = [str, Path, PathLikeFile]


def settings_from(env_file: Any, **kwargs: Any) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=env_file,
        app_env="development",
        database_url=DB,
        redis_url=REDIS,
        jwt_secret_key="dev-jwt",
        otp_secret_key="dev-otp",
        auth_allowed_origins=DEV_ORIGIN,
        auth_cookie_secure=False,
        **kwargs,
    )


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("form", PATH_FORMS)
def test_absolute_path_forms(tmp_path, form):
    clean = write(tmp_path / "clean.env", CLEAN)
    legacy = write(tmp_path / "legacy.env", LEGACY)
    assert settings_from(form(clean)).otp_ttl == 123
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        settings_from(form(legacy))


@pytest.mark.parametrize("form", PATH_FORMS)
def test_relative_path_forms(tmp_path, monkeypatch, form):
    write(tmp_path / "conf" / "clean.env", CLEAN)
    write(tmp_path / "conf" / "legacy.env", LEGACY)
    monkeypatch.chdir(tmp_path)
    assert settings_from(form(Path("conf") / "clean.env")).otp_ttl == 123
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        settings_from(form(Path("conf") / "legacy.env"))


@pytest.mark.parametrize("container", [list, tuple])
def test_multiple_files_with_mixed_forms(tmp_path, monkeypatch, container):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "a.env", "OTP_TTL=111\n")
    write(tmp_path / "b.env", "OTP_TTL=222\n")
    write(tmp_path / "legacy.env", LEGACY)
    files = [
        "a.env",
        Path("b.env"),
        PathLikeFile(tmp_path / "missing.env"),  # missing files are skipped
    ]
    assert settings_from(container(files)).otp_ttl == 222  # later file wins

    for position in range(len(files) + 1):
        with_legacy = [*files]
        with_legacy.insert(position, PathLikeFile(tmp_path / "legacy.env"))
        with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
            settings_from(container(with_legacy))


@pytest.mark.parametrize("form", [str, Path, PathLikeFile])
def test_tilde_is_expanded(tmp_path, monkeypatch, form):
    home = tmp_path / "home"
    write(home / "clean.env", CLEAN)
    write(home / "legacy.env", LEGACY)
    monkeypatch.setenv("HOME", str(home))  # POSIX
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows
    assert Path("~/clean.env").expanduser() == home / "clean.env"

    assert settings_from(form("~/clean.env")).otp_ttl == 123
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        settings_from(form("~/legacy.env"))


@pytest.fixture
def nested_cwd(tmp_path, monkeypatch):
    """cwd = <root>/a/b: depth 1 reaches <root>/a, depth 2 reaches <root>."""
    root = tmp_path / "root"
    cwd = root / "a" / "b"
    cwd.mkdir(parents=True)
    monkeypatch.chdir(cwd)
    return root


@pytest.mark.parametrize(
    ("depth", "loaded"),
    [(None, False), (0, False), (1, True), (2, True)],
)
def test_env_file_depth_one_level_up(nested_cwd, depth, loaded):
    write(nested_cwd / "a" / "clean.env", CLEAN)
    write(nested_cwd / "a" / "legacy.env", LEGACY)
    extra = {} if depth is None else {"_env_file_depth": depth}

    expected = 123 if loaded else DEFAULT_OTP_TTL
    assert settings_from("clean.env", **extra).otp_ttl == expected
    if loaded:
        with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
            settings_from("legacy.env", **extra)
    else:
        assert settings_from("legacy.env", **extra).app_env == "development"


@pytest.mark.parametrize(("depth", "loaded"), [(1, False), (2, True), (5, True)])
def test_env_file_depth_two_levels_up(nested_cwd, depth, loaded):
    write(nested_cwd / "clean.env", CLEAN)
    write(nested_cwd / "legacy.env", LEGACY)

    expected = 123 if loaded else DEFAULT_OTP_TTL
    assert settings_from("clean.env", _env_file_depth=depth).otp_ttl == expected
    if loaded:
        with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
            settings_from("legacy.env", _env_file_depth=depth)
    else:
        assert settings_from("legacy.env", _env_file_depth=depth).otp_ttl == 300


def test_file_in_cwd_shadows_parent_files(nested_cwd):
    """Only the first match is used, so a legacy file further up is never read."""
    write(Path.cwd() / "x.env", CLEAN)
    write(nested_cwd / "a" / "x.env", LEGACY)
    assert settings_from("x.env", _env_file_depth=2).otp_ttl == 123


def test_relative_subpath_is_searched_in_parents(nested_cwd):
    write(nested_cwd / "a" / "conf" / "clean.env", CLEAN)
    write(nested_cwd / "a" / "conf" / "legacy.env", LEGACY)
    assert settings_from(Path("conf") / "clean.env", _env_file_depth=1).otp_ttl == 123
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        settings_from(Path("conf") / "legacy.env", _env_file_depth=1)


def test_absolute_missing_path_is_not_searched_in_parents(nested_cwd):
    write(nested_cwd / "a" / "legacy.env", LEGACY)
    missing = Path.cwd() / "legacy.env"  # absolute, does not exist
    assert settings_from(str(missing), _env_file_depth=2).app_env == "development"


def test_env_file_depth_from_model_config(nested_cwd):
    class DeepSettings(Settings):
        model_config = SettingsConfigDict(env_file_depth=1)

    write(nested_cwd / "a" / "legacy.env", LEGACY)
    with pytest.raises(ConfigError, match=LEGACY_MESSAGE):
        DeepSettings(  # type: ignore[call-arg]
            _env_file="legacy.env",
            app_env="development",
            database_url=DB,
            redis_url=REDIS,
            jwt_secret_key="dev-jwt",
            otp_secret_key="dev-otp",
            auth_allowed_origins=DEV_ORIGIN,
            auth_cookie_secure=False,
        )


def test_no_env_file_reads_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / ".env", LEGACY)
    assert settings_from(None).app_env == "development"


# ───────────────────────── URLs, numbers, algorithm ─────────────────────────
@pytest.mark.parametrize(
    "url",
    [
        f"postgresql://u:{SENTINEL}@h:5432/d",
        f"postgresql+psycopg://u:{SENTINEL}@h:5432/d",
        f"sqlite:///{SENTINEL}",
    ],
)
def test_database_url_must_use_asyncpg(url):
    with pytest.raises(ConfigError, match="DATABASE_URL must use") as exc:
        make(database_url=url)
    assert_no_leak(exc.value, url)


@pytest.mark.parametrize("url", ["http://h:6379/0", f"unix:///{SENTINEL}.sock"])
def test_redis_url_scheme(url):
    with pytest.raises(ConfigError, match="REDIS_URL must use") as exc:
        make(redis_url=url)
    assert_no_leak(exc.value, url)


def test_rediss_is_accepted():
    # Production also needs a password (Step 2.8, H2: tests/test_tls_config.py).
    assert make(redis_url="rediss://:pw@cache.internal:6380/0").redis_url.startswith(
        "rediss://"
    )


@pytest.mark.parametrize(
    "field",
    [
        "otp_ttl",
        "max_attempts",
        "access_token_expire_seconds",
        "session_absolute_days",
        "session_idle_days",
    ],
)
@pytest.mark.parametrize("value", [0, -1])
def test_durations_and_limits_must_be_positive(field, value):
    with pytest.raises(ValidationError, match=field):
        make(**{field: value})


def test_hs256_is_the_only_algorithm():
    assert make().jwt_algorithm == "HS256"


@pytest.mark.parametrize("alg", ["HS384", "HS512", "RS256", "ES256", "none", ""])
def test_other_jwt_algorithms_are_rejected(alg):
    with pytest.raises(ValidationError, match="jwt_algorithm"):
        make(jwt_algorithm=alg)


# ───────────────────────── LLM_KEY (Step 2.8, H5, D5) ─────────────────────────
def test_llm_key_is_not_a_setting():
    assert "llm_key" not in Settings.model_fields


LLM_REFUSED = "LLM_KEY is no longer supported"


@pytest.mark.parametrize("name", ["LLM_KEY", "llm_key"])
def test_llm_key_in_the_environment_is_refused(monkeypatch, name):
    monkeypatch.setenv(name, f"{SENTINEL}-llm")
    with pytest.raises(ConfigError, match=LLM_REFUSED) as exc:
        make(app_env="development", auth_allowed_origins=DEV_ORIGIN)
    assert_no_leak(exc.value, f"{SENTINEL}-llm")


@pytest.mark.parametrize("line", [f"LLM_KEY={SENTINEL}", "LLM_KEY=", "LLM_KEY"])
def test_llm_key_in_a_dotenv_file_is_refused(tmp_path, line):
    env_file = tmp_path / ".env"
    env_file.write_text(f"APP_ENV=development\n{line}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=LLM_REFUSED) as exc:
        Settings(_env_file=env_file)  # type: ignore[call-arg]
    assert_no_leak(exc.value)


def test_llm_key_as_an_init_argument_is_refused():
    with pytest.raises(ConfigError, match=LLM_REFUSED) as exc:
        make(llm_key=f"{SENTINEL}-llm")
    assert_no_leak(exc.value, f"{SENTINEL}-llm")


# ───────────────────────── Production secrets ─────────────────────────
def test_valid_production_settings():
    settings = make()
    assert settings.is_production
    assert settings.forwarded_allow_ips == PROXIES


@pytest.mark.parametrize("name", ["jwt_secret_key", "otp_secret_key"])
def test_short_secret_is_rejected_in_production(name):
    value = f"{SENTINEL}short-but-31-chars-xyzabcd"[:31]
    with pytest.raises(ConfigError, match="at least 32 characters") as exc:
        make(**{name: value})
    assert name.upper() in str(exc.value)
    assert_no_leak(exc.value, value)


@pytest.mark.parametrize(
    "value",
    [
        "changeme-changeme-changeme-changeme",
        "your-jwt-secret-key-goes-here-1234567",
        "REPLACE_WITH_A_LONG_RANDOM_VALUE_0123",
        "Example0123456789abcdefghijklmnopqrstuv",
        "placeholder-0123456789abcdefghijklmnop",
        "ci-jwt-secret-0123456789abcdefghijklmn",
        "TestValue0123456789abcdefghijklmnopqrst",
    ],
)
def test_placeholder_secret_is_rejected_in_production(value):
    with pytest.raises(ConfigError, match="placeholder") as exc:
        make(jwt_secret_key=value)
    assert_no_leak(exc.value, value)


@pytest.mark.parametrize("value", ["a" * 40, "ab" * 20, "0123456" * 6])
def test_repetitive_secret_is_rejected_in_production(value):
    with pytest.raises(ConfigError, match="too repetitive") as exc:
        make(otp_secret_key=value)
    assert_no_leak(exc.value, value)


def test_identical_secrets_are_rejected_in_production():
    with pytest.raises(ConfigError, match="must be different") as exc:
        make(jwt_secret_key=JWT_STRONG, otp_secret_key=JWT_STRONG)
    assert_no_leak(exc.value, JWT_STRONG)


@pytest.mark.parametrize("env", ["development", "test"])
def test_short_secrets_are_allowed_outside_production(env):
    settings = make(
        app_env=env,
        jwt_secret_key="ci-jwt-secret",
        otp_secret_key="ci-jwt-secret",
        forwarded_allow_ips=None,
    )
    assert settings.app_env == env


def test_settings_repr_hides_secrets():
    text = repr(make())
    assert JWT_STRONG not in text and OTP_STRONG not in text


# ───────────────────────── FORWARDED_ALLOW_IPS ─────────────────────────
@pytest.mark.parametrize("blank", [None, "", "   "])
def test_forwarded_allow_ips_is_required_in_production(blank):
    with pytest.raises(ConfigError, match="FORWARDED_ALLOW_IPS is required"):
        make(forwarded_allow_ips=blank)


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_forwarded_allow_ips_is_optional_outside_production(blank):
    assert make(app_env="development", forwarded_allow_ips=blank)


@pytest.mark.parametrize(
    "value",
    [
        "10.0.0.1",
        "10.0.0.0/8",
        "10.0.0.0/8, 172.16.0.0/12",
        "127.0.0.1,::1",
        "fd00::/8",
        "192.168.1.10/32",
    ],
)
def test_explicit_proxies_are_accepted(value):
    assert make(forwarded_allow_ips=value).forwarded_allow_ips == value


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("*", "must not be '\\*'"),
        ("10.0.0.1, *", "must not be '\\*'"),
        ("0.0.0.0/0", "must not trust every address"),
        ("::/0", "must not trust every address"),
        ("10.0.0.1,0.0.0.0/0", "must not trust every address"),
        (f"proxy-{SENTINEL}.internal", "not an IP address"),
        ("10.0.0.300", "not an IP address"),
        ("10.0.0.1,", "no empty entries"),
        ("10.0.0.1,,10.0.0.2", "no empty entries"),
    ],
)
@pytest.mark.parametrize("env", ["development", "test", "production"])
def test_unsafe_or_invalid_proxies_are_rejected_everywhere(env, value, reason):
    with pytest.raises(ConfigError, match=reason) as exc:
        make(app_env=env, forwarded_allow_ips=value)
    assert_no_leak(exc.value)


def test_parse_forwarded_allow_ips_returns_entries():
    assert parse_forwarded_allow_ips("10.0.0.1, fd00::/8") == ["10.0.0.1", "fd00::/8"]


# ───────────────────────── Email provider (Phase 1) ─────────────────────────
def test_console_provider_is_the_default_outside_production():
    settings = make(
        app_env="development",
        email_provider="console",
        resend_api_key=None,
        email_from=None,
    )
    assert settings.email_provider == "console"


def test_console_provider_is_rejected_in_production():
    with pytest.raises(ConfigError, match="EMAIL_PROVIDER must be 'resend'"):
        make(email_provider="console")


@pytest.mark.parametrize("env", ["development", "test", "production"])
@pytest.mark.parametrize("key", [None, "", "   "])
def test_resend_requires_an_api_key(env, key):
    with pytest.raises(ConfigError, match="RESEND_API_KEY is required"):
        make(app_env=env, resend_api_key=key)


@pytest.mark.parametrize("sender", [None, "", "no-sender-address"])
def test_resend_requires_a_sender_address(sender):
    with pytest.raises(ConfigError, match="EMAIL_FROM must be a sender address"):
        make(email_from=sender)


def test_valid_resend_settings_in_production():
    settings = make()
    assert settings.email_provider == "resend"
    assert settings.resend_api_key is not None
    assert settings.resend_api_key.get_secret_value() == RESEND_KEY


def test_resend_api_key_never_appears_in_repr_or_errors():
    settings = make()
    assert RESEND_KEY not in repr(settings)
    assert RESEND_KEY not in str(settings.model_dump())
    with pytest.raises(ConfigError) as excinfo:
        make(email_from="no-sender-address")
    assert_no_leak(excinfo.value, RESEND_KEY, SENTINEL)


# ───────────────────────── Outbox provider (O8, Step 2.2) ─────────────────────────
@pytest.mark.parametrize("env", ["development", "production"])
def test_outbox_provider_is_refused_outside_test(env):
    match = "must be 'resend'" if env == "production" else "only with APP_ENV=test"
    with pytest.raises(ConfigError, match=match):
        make(
            app_env=env,
            email_provider="outbox",
            email_outbox_dir="outbox",
            auth_allowed_origins=DEV_ORIGIN if env == "development" else APP_ORIGIN,
        )


@pytest.mark.parametrize("directory", [None, "", "  "])
def test_outbox_provider_requires_a_directory(directory):
    with pytest.raises(ConfigError, match="EMAIL_OUTBOX_DIR is required"):
        make(app_env="test", email_provider="outbox", email_outbox_dir=directory)


def test_outbox_provider_is_accepted_under_test():
    settings = make(app_env="test", email_provider="outbox", email_outbox_dir="outbox")
    assert settings.email_provider == "outbox"


# ───────────────────────── Browser auth (Step 2.1, D2, D25) ─────────────────────────
def _without_auth(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "app_env": "production",
        "database_url": DB,
        "redis_url": REDIS,
        "jwt_secret_key": JWT_STRONG,
        "otp_secret_key": OTP_STRONG,
        "forwarded_allow_ips": PROXIES,
        "email_provider": "resend",
        "resend_api_key": RESEND_KEY,
        "email_from": SENDER,
        "resend_webhook_secret": WEBHOOK_SECRET,
        "database_ssl_root_cert": CA_FILE,
        "storage_root": "/data/files",
        "scanner_backend": "clamd",
        "clamd_host": "clamd.internal",
    }
    values.update(overrides)
    return values


@pytest.mark.parametrize("env", ["development", "production"])
def test_auth_settings_are_required_outside_test(env):
    with pytest.raises(ConfigError, match="AUTH_ALLOWED_ORIGINS is required"):
        Settings(_env_file=None, **_without_auth(app_env=env, auth_cookie_secure=True))  # type: ignore[call-arg]
    with pytest.raises(ConfigError, match="AUTH_COOKIE_SECURE is required"):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            **_without_auth(app_env=env, auth_allowed_origins=APP_ORIGIN),
        )


def test_test_defaults_apply_only_under_app_env_test():
    settings = Settings(_env_file=None, **_without_auth(app_env="test"))  # type: ignore[call-arg]
    assert settings.allowed_origins == ("https://test",)
    assert settings.cookie_secure is True


@pytest.mark.parametrize("env", ["test", "production"])
def test_insecure_cookie_only_in_development(env):
    with pytest.raises(ConfigError, match="AUTH_COOKIE_SECURE=false"):
        make(app_env=env, auth_cookie_secure=False)
    assert make(app_env="development", auth_cookie_secure=False).cookie_secure is False


def test_production_requires_https_origins():
    with pytest.raises(ConfigError, match="https:// in production"):
        make(auth_allowed_origins="http://app.example.invalid")
    assert make(app_env="development", auth_allowed_origins="http://localhost:5173")


@pytest.mark.parametrize(
    "raw",
    [
        "*",
        "null",
        "https://app.example.invalid/",
        "https://app.example.invalid/path",
        "https://app.example.invalid?q=1",
        "https://user@app.example.invalid",
        "ftp://app.example.invalid",
        "app.example.invalid",
        "https://*.example.invalid",
        "https://a.example.invalid,,https://b.example.invalid",
        "",
    ],
)
def test_invalid_origins_are_rejected_without_echo(raw):
    with pytest.raises(ConfigError, match="AUTH_ALLOWED_ORIGINS") as exc:
        make(
            auth_allowed_origins=raw + SENTINEL if raw not in ("", "*", "null") else raw
        )
    assert_no_leak(exc.value)


def test_origins_are_canonicalized():
    settings = make(
        auth_allowed_origins="HTTPS://App.Example.Invalid:443, https://b.example.invalid:8443"
    )
    assert settings.allowed_origins == (
        "https://app.example.invalid",
        "https://b.example.invalid:8443",
    )


@pytest.mark.parametrize("value", [4, 31, 60, 0, -1])
def test_recovery_window_cannot_be_weakened(value):
    with pytest.raises(ConfigError, match="SESSION_REFRESH_RECOVERY_SECONDS"):
        make(session_refresh_recovery_seconds=value)


@pytest.mark.parametrize("value", [5, 17, 30])
def test_recovery_window_accepts_5_to_30(value):
    assert (
        make(session_refresh_recovery_seconds=value).session_refresh_recovery_seconds
        == value
    )


def test_recovery_window_defaults_to_30():
    assert make().session_refresh_recovery_seconds == 30


def test_idle_cannot_exceed_absolute():
    with pytest.raises(ConfigError, match="SESSION_IDLE_DAYS"):
        make(session_idle_days=31, session_absolute_days=30)


@pytest.mark.parametrize(
    "value", ["var/files", "./files", "files", "/data/../etc", "/", "C:/data/files"]
)
def test_production_refuses_an_unsafe_storage_root(value):
    with pytest.raises(ConfigError, match="STORAGE_ROOT"):
        make(storage_root=value)


def test_storage_root_may_be_relative_outside_production():
    settings = make(app_env="development", storage_root="var/files")
    assert settings.storage_root == "var/files"


# ───────────── Phase 4, Step 4.3: the upload scanner (TD-11) ─────────────
def test_production_refuses_the_null_scanner():
    with pytest.raises(ConfigError, match="SCANNER_BACKEND"):
        make(scanner_backend="none")


def test_production_requires_a_clamd_host():
    with pytest.raises(ConfigError, match="CLAMD_HOST"):
        make(clamd_host=None)


def test_production_accepts_clamd():
    settings = make()
    assert settings.scanner_backend == "clamd"
    assert settings.scanner_timeout_seconds == 30.0  # a default, not measured


@pytest.mark.parametrize("value", [0.5, 301])
def test_scanner_timeout_is_bounded(value):
    with pytest.raises(ValueError):
        make(scanner_timeout_seconds=value)


# ───────────── Short RFQ deadlines for browser tests (Phase 5, Step 5.5) ─────────────
@pytest.mark.parametrize("env", ["development", "production"])
def test_rfq_min_deadline_cannot_change_outside_test(env):
    """Test plan section 9: only APP_ENV=test may shorten the one-hour minimum
    (the e2e server's --rfq-min-deadline-seconds); production is unchanged."""
    with pytest.raises(ConfigError, match="RFQ_MIN_DEADLINE_SECONDS"):
        make(
            app_env=env,
            rfq_min_deadline_seconds=60,
            auth_allowed_origins=DEV_ORIGIN if env == "development" else APP_ORIGIN,
        )
    assert (
        make(
            app_env=env,
            auth_allowed_origins=DEV_ORIGIN if env == "development" else APP_ORIGIN,
        ).rfq_min_deadline_seconds
        == 3600
    )


def test_rfq_min_deadline_may_be_shortened_under_test():
    assert (
        make(app_env="test", rfq_min_deadline_seconds=60).rfq_min_deadline_seconds == 60
    )


# ───────────────────────── Phase 7.2: production email ─────────────────────────
def test_production_requires_the_webhook_signing_secret():
    with pytest.raises(ConfigError, match="RESEND_WEBHOOK_SECRET is required"):
        make(resend_webhook_secret=None)


def test_development_does_not_require_the_webhook_secret():
    settings = make(
        app_env="development",
        resend_webhook_secret=None,
        database_ssl_root_cert=None,
        auth_cookie_secure=False,
        auth_allowed_origins=DEV_ORIGIN,
    )
    assert settings.resend_webhook_secret is None


def test_production_refuses_a_key_that_is_not_a_resend_key():
    with pytest.raises(ConfigError, match="does not look like a Resend API key") as e:
        make(resend_api_key=f"sk_{SENTINEL}_other_provider")
    assert_no_leak(e.value)


@pytest.mark.parametrize(
    "sender",
    [
        "Packly <no-reply@your-domain>",
        "Packly <onboarding@resend.dev>",
        "no-reply@mail.resend.dev",
    ],
)
def test_production_refuses_placeholder_and_shared_test_domains(sender):
    with pytest.raises(ConfigError, match="placeholder or shared testing domain"):
        make(email_from=sender)


@pytest.mark.parametrize(
    "sender",
    ["Packly <@example.invalid>", "Packly <no-reply@localhost>", "a b@x.invalid"],
)
def test_production_requires_one_valid_sender_address(sender):
    with pytest.raises(ConfigError, match="one valid sender address"):
        make(email_from=sender)


@pytest.mark.parametrize("bad", ["\r", "\n", "\x00"])
def test_production_refuses_header_injection_in_the_sender(bad):
    with pytest.raises(ConfigError, match="single line"):
        make(email_from=f"Packly <no-reply@example.invalid>{bad}Bcc: x@y.invalid")


def test_production_accepts_a_complete_email_configuration():
    settings = make()
    assert settings.resend_webhook_secret is not None
    assert settings.email_from == SENDER
