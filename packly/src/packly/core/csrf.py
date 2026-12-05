"""AuthCsrfMiddleware: the only CSRF guard (Step 2.1 design 6.4, D8, D20).

Guards every HTTP request whose path is ``/v1/auth`` or under ``/v1/auth/``
and whose method is not GET, HEAD or OPTIONS. It reads only the request
headers and never calls ``receive``, so the body is never read or parsed.
A refused request gets 403 ``csrf_rejected`` from here, before routing,
dependencies, rate limiting or any database, Redis or email access.

Registration (main.py): added BEFORE RequestIdMiddleware and the access-log
middleware, because Starlette runs the last-registered middleware first. The
execution order is therefore RequestIdMiddleware, access log, this guard.
"""

import json
from collections.abc import Iterable

import structlog

from packly.core.config import canonical_origin, get_settings

log = structlog.get_logger("auth")

GUARDED_PREFIX = "/v1/auth"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSRF_HEADER = b"x-packly-csrf"
CSRF_HEADER_VALUE = b"1"


def is_guarded(method: str, path: str) -> bool:
    if method.upper() in SAFE_METHODS:
        return False
    return path == GUARDED_PREFIX or path.startswith(GUARDED_PREFIX + "/")


def _values(headers: Iterable[tuple[bytes, bytes]], name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def refusal_reason(
    headers: list[tuple[bytes, bytes]], allowed: tuple[str, ...]
) -> str | None:
    origins = _values(headers, b"origin")
    if not origins:
        return "origin_missing"
    if len(origins) > 1:
        return "origin_duplicate"
    try:
        presented = canonical_origin(origins[0].decode("ascii"))
    except UnicodeDecodeError:
        presented = None
    if presented is None or presented not in allowed:
        return "origin_mismatch"
    markers = _values(headers, CSRF_HEADER)
    if not markers:
        return "header_missing"
    if len(markers) > 1 or markers[0] != CSRF_HEADER_VALUE:
        return "header_invalid"
    return None


class AuthCsrfMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not is_guarded(scope["method"], scope["path"]):
            return await self.app(scope, receive, send)

        reason = refusal_reason(scope["headers"], get_settings().allowed_origins)
        if reason is None:
            return await self.app(scope, receive, send)

        # Route and reason only: never the Origin value or any identifier.
        log.warning("auth.csrf_rejected", route=scope["path"], reason=reason)
        body = json.dumps(
            {
                "code": "csrf_rejected",
                "message": "Request rejected.",
                "details": None,
                "request_id": scope.get("state", {}).get("request_id"),
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
