"""AuthCsrfMiddleware (design 6.4, D8, D20): T13, T14, T22.

Every refusal is checked for: 403 ``csrf_rejected``, ``Cache-Control:
no-store``, ``request_id`` equal to the ``X-Request-ID`` header, no
``Set-Cookie``, and no side effect (database, Redis, limiter, email sender and
request body are never touched).
"""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.middleware.base import BaseHTTPMiddleware
from structlog.testing import capture_logs

from packly.core import auth_ratelimit
from packly.core.csrf import AuthCsrfMiddleware, is_guarded, refusal_reason
from packly.core.db import get_db
from packly.core.middleware import RequestIdMiddleware
from packly.core.ratelimit import limiter
from packly.main import app
from packly.modules.identity.email_sender import get_email_sender
from packly.modules.identity.utils import otp as otp_module

GUARDED_POSTS = [
    "/v1/auth/email/otp/request",
    "/v1/auth/email/otp/verify",
    "/v1/auth/register",
    "/v1/auth/refresh",
    "/v1/auth/logout",
    "/v1/auth/logout-all",
    "/v1/auth",  # the prefix itself
    "/v1/auth/does-not-exist",  # unknown path under the prefix
]
GOOD = {"Origin": "https://test", "X-Packly-CSRF": "1"}

BAD_HEADER_SETS = {
    "no_origin": [("X-Packly-CSRF", "1")],
    "repeated_origin": [
        ("Origin", "https://test"),
        ("Origin", "https://test"),
        ("X-Packly-CSRF", "1"),
    ],
    "null_origin": [("Origin", "null"), ("X-Packly-CSRF", "1")],
    "other_origin": [("Origin", "https://evil.example"), ("X-Packly-CSRF", "1")],
    "scheme_mismatch": [("Origin", "http://test"), ("X-Packly-CSRF", "1")],
    "host_mismatch": [("Origin", "https://test.evil"), ("X-Packly-CSRF", "1")],
    "port_mismatch": [("Origin", "https://test:8443"), ("X-Packly-CSRF", "1")],
    "origin_with_path": [("Origin", "https://test/"), ("X-Packly-CSRF", "1")],
    "no_marker": [("Origin", "https://test")],
    "wrong_marker": [("Origin", "https://test"), ("X-Packly-CSRF", "0")],
    "repeated_marker": [
        ("Origin", "https://test"),
        ("X-Packly-CSRF", "1"),
        ("X-Packly-CSRF", "1"),
    ],
    "empty_marker": [("Origin", "https://test"), ("X-Packly-CSRF", "")],
}


class Tripwire:
    """Fails the test if any guarded resource is reached."""

    def __init__(self):
        self.hits: list[str] = []

    def hit(self, what: str):
        self.hits.append(what)
        raise AssertionError(f"{what} reached after a CSRF refusal")


@pytest.fixture
def tripwire(monkeypatch):
    wire = Tripwire()

    async def no_db():
        wire.hit("database")
        yield None  # pragma: no cover

    class NoSender:
        async def send_otp(self, *args, **kwargs):
            wire.hit("email")

    async def no_limits(*args, **kwargs):
        wire.hit("refresh limiter")

    def no_slowapi(*args, **kwargs):
        wire.hit("slowapi limiter")

    class NoRedis:
        def __getattr__(self, name):
            wire.hit("redis")

    app.dependency_overrides[get_db] = no_db
    app.dependency_overrides[get_email_sender] = lambda: NoSender()
    monkeypatch.setattr(auth_ratelimit, "check_refresh_limits", no_limits)
    from packly.modules.identity import router as router_module

    monkeypatch.setattr(router_module, "check_refresh_limits", no_limits)
    monkeypatch.setattr(otp_module, "redis_client", NoRedis())
    monkeypatch.setattr(limiter, "_check_request_limit", no_slowapi)
    limiter.enabled = True
    yield wire
    limiter.enabled = True
    app.dependency_overrides.clear()


async def raw_post(path: str, headers: list[tuple[str, str]], body: bytes = b"{}"):
    """POST with exactly these headers; duplicates are preserved."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as c:
        return await c.post(
            path,
            content=body,
            headers=[*headers, ("Content-Type", "application/json")],
        )


def assert_refused(r):
    assert r.status_code == 403, r.text
    body = r.json()
    assert body["code"] == "csrf_rejected"
    assert body["message"] == "Request rejected."
    assert body["request_id"] == r.headers["x-request-id"]
    assert r.headers["cache-control"] == "no-store"
    assert "set-cookie" not in r.headers
    assert "access-control-allow-origin" not in r.headers


# ───────────────────────── refusals (T13) ─────────────────────────
@pytest.mark.parametrize("path", GUARDED_POSTS)
@pytest.mark.parametrize("case", sorted(BAD_HEADER_SETS))
async def test_every_guarded_route_refuses_bad_headers(tripwire, path, case):
    r = await raw_post(path, BAD_HEADER_SETS[case])
    assert_refused(r)
    assert tripwire.hits == []


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
async def test_other_unsafe_methods_are_guarded(tripwire, bare_client, method):
    r = await bare_client.request(method, "/v1/auth/refresh")
    assert_refused(r)


async def test_invalid_origin_with_malformed_json_is_403_not_422(tripwire):
    r = await raw_post(
        "/v1/auth/email/otp/request",
        [("Origin", "https://evil.example"), ("X-Packly-CSRF", "1")],
        body=b"{not json",
    )
    assert_refused(r)


async def test_invalid_origin_with_text_plain_is_403(tripwire, bare_client):
    r = await bare_client.post(
        "/v1/auth/refresh",
        content=b"refresh_token=x",
        headers={"Origin": "https://evil.example", "Content-Type": "text/plain"},
    )
    assert_refused(r)


async def test_refused_body_is_never_received():
    """A large body: the guard answers without calling ``receive`` once."""
    calls: list[str] = []
    sent: list[dict] = []

    async def inner(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("application reached")

    guard = AuthCsrfMiddleware(inner)

    async def receive():
        calls.append("receive")
        return {"type": "http.request", "body": b"x" * 5_000_000, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/auth/refresh",
        "headers": [(b"origin", b"https://evil.example"), (b"x-packly-csrf", b"1")],
        "state": {"request_id": "rid-1"},
    }
    await guard(scope, receive, send)
    assert calls == []
    assert sent[0]["status"] == 403
    assert json.loads(sent[1]["body"])["request_id"] == "rid-1"


async def test_refusal_logs_route_and_reason_only(tripwire):
    with capture_logs() as logs:
        r = await raw_post(
            "/v1/auth/refresh",
            [("Origin", "https://sentinel-q7zk.example"), ("X-Packly-CSRF", "1")],
        )
    assert_refused(r)
    events = [e for e in logs if e["event"] == "auth.csrf_rejected"]
    assert len(events) == 1
    assert set(events[0]) == {"event", "log_level", "route", "reason"}
    assert events[0]["route"] == "/v1/auth/refresh"
    assert events[0]["reason"] == "origin_mismatch"
    assert "sentinel-q7zk" not in repr(logs)


# ───────────────────────── what passes ─────────────────────────
async def test_allowed_request_passes_unchanged(client):
    client.cookies.clear()
    r = await client.post("/v1/auth/logout")
    assert r.status_code == 204


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        ("https://test", True),
        ("HTTPS://TEST", True),
        ("https://test:443", True),
        ("https://test:443/", False),
        ("https://test.", False),
        ("http://test", False),
    ],
)
def test_origin_canonicalization(origin, allowed):
    headers = [(b"origin", origin.encode()), (b"x-packly-csrf", b"1")]
    assert (refusal_reason(headers, ("https://test",)) is None) is allowed


def test_non_ascii_origin_is_refused():
    headers = [(b"origin", "https://tést".encode()), (b"x-packly-csrf", b"1")]
    assert refusal_reason(headers, ("https://test",)) == "origin_mismatch"


@pytest.mark.parametrize(
    ("method", "path", "guarded"),
    [
        ("GET", "/v1/auth/refresh", False),
        ("HEAD", "/v1/auth/refresh", False),
        ("OPTIONS", "/v1/auth/refresh", False),
        ("POST", "/v1/auth", True),
        ("POST", "/v1/auth/x", True),
        ("POST", "/v1/authx", False),
        ("POST", "/v1/me", False),
        ("POST", "/v1/admin/factories", False),
    ],
)
def test_guarded_scope(method, path, guarded):
    assert is_guarded(method, path) is guarded


async def test_safe_methods_are_not_guarded(bare_client):
    r = await bare_client.get("/v1/auth/refresh")
    assert r.status_code == 405  # reached routing: not a CSRF refusal


# ───────────────────────── middleware order ─────────────────────────
def test_middleware_order():
    """Execution order: RequestId, body size limit (Phase 3, Step 3.0),
    access log, AuthCsrf (outermost first)."""
    from packly.core.middleware import BodySizeLimitMiddleware

    order = [m.cls for m in app.user_middleware]
    assert order == [
        RequestIdMiddleware,
        BodySizeLimitMiddleware,
        BaseHTTPMiddleware,
        AuthCsrfMiddleware,
    ]


# ───────────────────────── CORS (T14) ─────────────────────────
async def test_cross_origin_preflight_is_not_approved(bare_client):
    r = await bare_client.options(
        "/v1/auth/refresh",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-packly-csrf",
        },
    )
    assert not any(h.startswith("access-control-allow") for h in r.headers)


# ───────────────────────── after the guard (T22) ─────────────────────────
@pytest.mark.parametrize("content_type", ["text/plain", None])
async def test_non_json_body_from_allowed_origin_is_422(client, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    request = client.build_request(
        "POST",
        "/v1/auth/email/otp/request",
        content=b'{"email": "x@example.com"}',
        headers=headers,
    )
    if content_type is None:
        request.headers.pop("content-type", None)
    r = await client.send(request)
    assert r.status_code == 422
