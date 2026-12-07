"""Structured JSON logging with redaction (Phase 3, Step 3.0).

Every line is one JSON object. structlog events and standard-library records
(uvicorn, SQLAlchemy, alembic, third-party libraries) go through the same
processors, so redaction and the correlation fields (``request_id``,
``job_id``, ``correlation_id``, bound with :func:`bind_correlation`) apply to
both.

Redaction is a last line of defence, not a licence to log secrets: call sites
still log types and ids, never values. It replaces

* the value of any key that names a secret (password, token, secret, key,
  authorization, cookie, code, otp, dsn, ...), at any nesting depth;
* credentials inside URLs (``scheme://user:password@host`` -> ``user:***@``);
* bearer tokens and JWT-shaped strings inside free text;
* ``name=value`` / ``name: value`` pairs inside free text whose name is a
  secret name (exception messages, query strings, DSN fragments).

Rendered exceptions (``exception`` key, from structlog and from standard
library ``exc_info``) are free text and go through the same rules.
"""

import logging
import re
import sys
from collections.abc import Mapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"

_SECRET_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|authorization|cookie|"
    r"^code$|_code$|otp|dsn|private[_-]?key|signature|credential)",
    re.IGNORECASE,
)
# Keys that match the pattern above but carry only safe data.
_SAFE_KEYS = frozenset(
    {"status_code", "error_code", "token_type", "code_length", "reason_code"}
)
_URL_CREDENTIALS = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)(?P<user>[^\s:/@]*):[^\s@/]+@"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")

_INLINE_SECRET = re.compile(
    r"(?i)\b(?P<name>[\w-]*(?:pass(?:word|wd)?|secret|token|api[_-]?key|"
    r"authorization|cookie|otp|private[_-]?key|signature|credential)[\w-]*)"
    r"(?P<sep>[\"']?\s*[=:]\s*[\"']?|\s+[\"'])(?P<value>[^\s&,;\"'}]+)"
)

_MAX_DEPTH = 6


def _redact_text(text: str) -> str:
    text = _URL_CREDENTIALS.sub(r"\g<scheme>\g<user>:***@", text)
    text = _BEARER.sub("Bearer " + REDACTED, text)
    text = _JWT.sub(REDACTED, text)
    return _INLINE_SECRET.sub(_inline, text)


def _inline(match: re.Match[str]) -> str:
    if match.group("name").lower() in _SAFE_KEYS or match.group("value") == REDACTED:
        return match.group(0)
    return f"{match.group('name')}{match.group('sep')}{REDACTED}"


def _is_secret_key(key: object) -> bool:
    return (
        isinstance(key, str)
        and key.lower() not in _SAFE_KEYS
        and bool(_SECRET_KEY.search(key))
    )


def redact(value: Any, depth: int = 0) -> Any:
    """Return ``value`` with secrets replaced (see the module docstring)."""
    if depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, Mapping):
        return {
            k: REDACTED if _is_secret_key(k) else redact(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(v, depth + 1) for v in value]
    return value


_UNTOUCHED = frozenset({"log_level", "timestamp", "logger"})


def redaction_processor(_logger: Any, _method: str, event_dict: dict) -> dict:
    for key in list(event_dict):
        if key in _UNTOUCHED:
            continue
        if key != "event" and _is_secret_key(key):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = redact(event_dict[key])
    return event_dict


def bind_correlation(**ids: str | None) -> None:
    """Bind correlation ids (request_id, job_id, correlation_id) to the
    current context; ``None`` values are skipped."""
    structlog.contextvars.bind_contextvars(
        **{k: v for k, v in ids.items() if v is not None}
    )


def current_correlation_id() -> str | None:
    """The id that links work started by this context: the job's correlation
    id inside a job, else the request id."""
    bound = structlog.contextvars.get_contextvars()
    value = bound.get("correlation_id") or bound.get("request_id")
    return value if isinstance(value, str) else None


def _shared_processors() -> list[Any]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        redaction_processor,
    ]


def setup_logging(level: str = "INFO") -> None:
    log_level = logging.getLevelName(level.upper())
    if not isinstance(log_level, int):
        log_level = logging.INFO

    # Standard-library records: rendered as JSON through the same processors.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=[
                structlog.stdlib.add_logger_name,
                *_shared_processors(),
            ],
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.JSONRenderer(),
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(log_level)

    structlog.configure(
        processors=[*_shared_processors(), structlog.processors.JSONRenderer()],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
