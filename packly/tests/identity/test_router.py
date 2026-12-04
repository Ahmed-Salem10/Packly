from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

import packly.modules.identity.router as router_module


class FakeRedis:
    def __init__(self, exists_result=False, set_result=True):
        self.exists_result = exists_result
        self.set_result = set_result
        self.deleted_keys = []
        self.set_calls = []

    async def exists(self, key):
        return self.exists_result

    async def set(self, key, value, nx=False, ex=None):
        self.set_calls.append((key, value, nx, ex))
        return self.set_result

    async def delete(self, *keys):
        self.deleted_keys.extend(keys)
        return len(keys)


@pytest.mark.asyncio
async def test_otp_request_success(client, monkeypatch):
    fake_redis = FakeRedis()

    monkeypatch.setattr(router_module, "redis_client", fake_redis)
    monkeypatch.setattr(router_module, "generate_otp", lambda: "123456")

    store_mock = AsyncMock()
    send_mock = AsyncMock()

    monkeypatch.setattr(router_module, "store_otp", store_mock)
    monkeypatch.setattr(router_module, "send_otp", send_mock)

    response = await client.post(
        "/v1/auth/otp/request",
        json={"phone": "+201012345678"},
    )

    assert response.status_code == 202
    assert response.json()["message"] == "OTP has been sent successfully"

    store_mock.assert_awaited_once_with("+201012345678", "123456")
    send_mock.assert_awaited_once_with("+201012345678", "123456")

    assert fake_redis.set_calls[0][2:] == (True, 60)


@pytest.mark.asyncio
async def test_otp_request_rejects_locked_phone(client, monkeypatch):
    fake_redis = FakeRedis(exists_result=True)
    monkeypatch.setattr(router_module, "redis_client", fake_redis)

    response = await client.post(
        "/v1/auth/otp/request",
        json={"phone": "+201012345678"},
    )

    assert response.status_code == 429
    assert "Too many failed attempts" in response.json()["message"]


@pytest.mark.asyncio
async def test_otp_request_rejects_cooldown(client, monkeypatch):
    fake_redis = FakeRedis(set_result=False)
    monkeypatch.setattr(router_module, "redis_client", fake_redis)

    response = await client.post(
        "/v1/auth/otp/request",
        json={"phone": "+201012345678"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"


@pytest.mark.asyncio
async def test_otp_request_cleans_up_when_sending_fails(client, monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(router_module, "redis_client", fake_redis)

    monkeypatch.setattr(router_module, "generate_otp", lambda: "123456")
    monkeypatch.setattr(
        router_module,
        "store_otp",
        AsyncMock(),
    )

    send_mock = AsyncMock(side_effect=RuntimeError("SMS provider failed"))
    monkeypatch.setattr(router_module, "send_otp", send_mock)

    with pytest.raises(RuntimeError, match="SMS provider failed"):
        await client.post(
            "/v1/auth/otp/request",
            json={"phone": "+201012345678"},
        )

    assert "otp_cooldown:+201012345678" in fake_redis.deleted_keys
    assert "otp:+201012345678" in fake_redis.deleted_keys


@pytest.mark.asyncio
async def test_otp_verify_rejects_invalid_code(client, monkeypatch):
    verify_mock = AsyncMock(return_value=False)
    monkeypatch.setattr(router_module, "verify_otp", verify_mock)

    response = await client.post(
        "/v1/auth/otp/verify",
        json={
            "phone": "+201012345678",
            "code": "000000",
        },
    )

    assert response.status_code == 401
    assert response.json()["message"] == "Invalid or expired OTP"


@pytest.mark.asyncio
async def test_otp_verify_rejects_locked_attempts(client, monkeypatch):
    verify_mock = AsyncMock(side_effect=router_module.OTPLocked())
    monkeypatch.setattr(router_module, "verify_otp", verify_mock)

    response = await client.post(
        "/v1/auth/otp/verify",
        json={
            "phone": "+201012345678",
            "code": "000000",
        },
    )

    assert response.status_code == 429
    assert "Too many failed attempts" in response.json()["message"]


@pytest.mark.asyncio
async def test_otp_verify_returns_404_for_unknown_phone(client, monkeypatch):
    monkeypatch.setattr(
        router_module,
        "verify_otp",
        AsyncMock(return_value=True),
    )

    response = await client.post(
        "/v1/auth/otp/verify",
        json={
            "phone": "+201012345678",
            "code": "123456",
        },
    )

    assert response.status_code == 404
    assert response.json()["message"] == "Phone number is not registered"


# ───────── Production: phone OTP is unavailable (controlled 503) ─────────
# DB-free: these tests use their own client (no db_session). Every dependency
# the endpoints could reach is replaced by something that fails loudly, and
# every override is made through monkeypatch, so it is undone after each test.
#
# Order inside FastAPI: route-level dependencies (require_otp_available) are
# resolved before the endpoint is called; slowapi's @limiter.limit wraps the
# endpoint itself and runs _check_request_limit inside that wrapper. The
# development control test proves the recorder below really sits on these
# routes, so "not called" in production means "no quota was consumed".
OTP_ENDPOINTS = [
    ("/v1/auth/otp/request", {"phone": "+201001234567"}),
    ("/v1/auth/otp/verify", {"phone": "+201001234567", "code": "123456"}),
]


class UntouchableRedis:
    def __getattr__(self, name):
        raise AssertionError(f"redis.{name} must not be called")


class UntouchableSession:
    """Returned for get_db: any actual use of the session fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f"db session.{name} must not be used")


class LimiterCheckRecorder:
    """Stands in for slowapi's quota check (which would hit the limiter storage)."""

    def __init__(self):
        self.calls = 0

    def __call__(self, request, endpoint_func, in_middleware):
        self.calls += 1
        # Stop the request here, before the endpoint body, like a 429 would.
        raise HTTPException(status_code=429, detail="recorded limiter check")


@pytest.fixture
def isolated_otp_app(monkeypatch):
    from types import SimpleNamespace

    from packly.core.db import get_db
    from packly.core.ratelimit import limiter
    from packly.main import app

    state = SimpleNamespace(
        app=app,
        recorder=LimiterCheckRecorder(),
        generate=Mock(side_effect=AssertionError("generate_otp must not run")),
        store=AsyncMock(side_effect=AssertionError("store_otp must not run")),
        send=AsyncMock(side_effect=AssertionError("send_otp must not run")),
        verify=AsyncMock(side_effect=AssertionError("verify_otp must not run")),
        production=True,
        db_calls=0,
    )

    def recording_db():
        state.db_calls += 1
        return UntouchableSession()

    monkeypatch.setattr(
        router_module,
        "get_settings",
        lambda: SimpleNamespace(is_production=state.production),
    )
    monkeypatch.setattr(router_module, "redis_client", UntouchableRedis())
    monkeypatch.setattr(router_module, "generate_otp", state.generate)
    monkeypatch.setattr(router_module, "store_otp", state.store)
    monkeypatch.setattr(router_module, "send_otp", state.send)
    monkeypatch.setattr(router_module, "verify_otp", state.verify)
    # The limiter stays ENABLED; only its storage-backed quota check is recorded.
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(limiter, "_check_request_limit", state.recorder)
    monkeypatch.setitem(app.dependency_overrides, get_db, recording_db)
    return state


async def _post(app, path, payload):
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        return await ac.post(path, json=payload)


def _assert_nothing_ran(state):
    state.generate.assert_not_called()
    state.store.assert_not_called()
    state.send.assert_not_called()
    state.verify.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "payload"), OTP_ENDPOINTS)
async def test_otp_endpoints_return_503_in_production(isolated_otp_app, path, payload):
    state = isolated_otp_app

    response = await _post(state.app, path, payload)

    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "otp_unavailable"
    assert body["message"] == "Phone OTP sign-in is not available yet."
    assert state.recorder.calls == 0  # no rate-limit quota consumed
    assert state.db_calls == 0  # get_db was never even resolved
    _assert_nothing_ran(state)  # no OTP generated, stored, sent or verified
    # Redis is UntouchableRedis: any use would have failed the request.


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "payload"), OTP_ENDPOINTS)
async def test_limiter_check_runs_on_otp_endpoints_outside_production(
    isolated_otp_app, path, payload
):
    """Control: the recorder is live on these routes when OTP is available.

    FastAPI resolves every endpoint dependency before calling the endpoint, and
    slowapi checks the quota inside the endpoint wrapper. So outside production
    /verify resolves get_db (an UntouchableSession, never used) before the
    limiter runs; route-level dependencies such as require_otp_available run
    before both, which is what the production test relies on.
    """
    state = isolated_otp_app
    state.production = False

    response = await _post(state.app, path, payload)

    assert response.status_code == 429
    assert state.recorder.calls == 1
    _assert_nothing_ran(state)  # stopped at the limiter, before the endpoint body


def test_otp_overrides_are_restored_after_each_test():
    from packly.core.db import get_db
    from packly.core.ratelimit import limiter
    from packly.main import app

    assert get_db not in app.dependency_overrides
    assert "_check_request_limit" not in vars(limiter)
    assert not isinstance(router_module.redis_client, UntouchableRedis)
