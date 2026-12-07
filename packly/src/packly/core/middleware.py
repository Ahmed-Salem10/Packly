import re
import time
import uuid

import structlog
from fastapi import Request

log = structlog.get_logger("access")
_VALID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIdMiddleware:
    """ASGI خالص عشان request_id يبقى متاح لكل الـ handlers حتى بتاعة الـ 500."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode()
        rid = incoming if _VALID.match(incoming) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = rid
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append(
                    (b"x-request-id", rid.encode())
                )
            await send(message)

        await self.app(scope, receive, send_with_id)


def _route_template(request: Request) -> str:
    """The matched route's template (``/v1/organizations/{org_id}``), never
    the concrete path: ids must not become metric labels (design 10.3)."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


def _observe(request: Request, status: int, seconds: float) -> None:
    from packly.core.metrics import HTTP_DURATION, HTTP_REQUESTS

    route = _route_template(request)
    HTTP_REQUESTS.inc(
        method=request.method, route=route, status_class=f"{status // 100}xx"
    )
    HTTP_DURATION.observe(seconds, method=request.method, route=route)


async def access_log_middleware(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        _observe(request, 500, time.perf_counter() - start)
        log.exception("request_failed", method=request.method, path=request.url.path)
        raise
    _observe(request, response.status_code, time.perf_counter() - start)
    log.info(
        "request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        duration_ms=round((time.perf_counter() - start) * 1000, 1),
    )
    return response


class BodySizeLimitMiddleware:
    """Refuse request bodies above a limit with 413 (Phase 3, Step 3.0).

    Checks ``Content-Length`` before the app runs and counts streamed bytes
    (chunked bodies), so a client cannot bypass the limit by omitting the
    header. ``overrides`` maps a path prefix to its own limit; a key that
    starts with ``^`` is a regular expression matched against the whole path
    (the file upload route, Step 3.F, has an id in its path). Patterns are
    checked first, then the longest matching prefix.
    """

    def __init__(self, app, max_bytes: int, overrides: dict[str, int] | None = None):
        self.app = app
        self.max_bytes = max_bytes
        items = (overrides or {}).items()
        self.patterns = [(re.compile(k), v) for k, v in items if k.startswith("^")]
        self.overrides = sorted(
            ((k, v) for k, v in items if not k.startswith("^")),
            key=lambda item: len(item[0]),
            reverse=True,
        )

    def limit_for(self, path: str) -> int:
        for pattern, limit in self.patterns:
            if pattern.fullmatch(path):
                return limit
        for prefix, limit in self.overrides:
            if path.startswith(prefix):
                return limit
        return self.max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.limit_for(scope.get("path", ""))
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > limit
            except ValueError:
                too_large = False  # the server rejects a malformed header
            if too_large:
                return await _payload_too_large(scope, send)

        received = 0
        started = False

        async def counting_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            if not started:
                await _payload_too_large(scope, send)


class _BodyTooLarge(Exception):
    pass


async def _payload_too_large(scope, send) -> None:
    import json

    body = json.dumps(
        {
            "code": "payload_too_large",
            "message": "Request body too large",
            "details": None,
            "request_id": scope.get("state", {}).get("request_id"),
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
