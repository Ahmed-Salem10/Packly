"""Phase 3, Step 3.6: async limits, quotas and the circuit breaker
(real test Redis; every key is unique to the test and removed)."""

import asyncio
import uuid

import httpx
import pytest
from fastapi import Depends, FastAPI
from redis.exceptions import RedisError

from packly.core import metrics, protection, user_limits
from packly.core.errors import AppError, register_exception_handlers
from packly.core.protection import CircuitBreaker, CircuitOpen
from packly.core.ratelimit import limiter
from packly.core.redis import redis_client


@pytest.fixture
async def keys():
    created: list[str] = []
    yield created
    if created:
        await redis_client.delete(*created)


@pytest.fixture
def limits_on():
    previous = limiter.enabled
    limiter.enabled = True
    yield
    limiter.enabled = previous


# ───────────────────────── sliding window ─────────────────────────
async def test_sliding_window_counts_and_refuses(keys):
    key = f"rl:test:{uuid.uuid4().hex}"
    keys.append(key)
    results = [await protection.sliding_window_hit(key, 3, 60) for _ in range(4)]
    assert [allowed for allowed, _ in results] == [True, True, True, False]
    assert 1 <= results[-1][1] <= 60


async def test_sliding_window_is_atomic_under_concurrency(keys):
    key = f"rl:test:{uuid.uuid4().hex}"
    keys.append(key)
    results = await asyncio.gather(
        *(protection.sliding_window_hit(key, 5, 60) for _ in range(40))
    )
    assert sum(allowed for allowed, _ in results) == 5
    assert await redis_client.zcard(key) == 5  # refusals consumed nothing


def _app(dependency) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/t", dependencies=[Depends(dependency)])
    async def target():
        return {"ok": True}

    return app


async def _post(app: FastAPI, n: int) -> list[httpx.Response]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        return [await client.post("/t") for _ in range(n)]


async def test_ip_limit_dependency_answers_429_with_retry_after(keys, limits_on):
    scope = f"t{uuid.uuid4().hex[:8]}"
    keys.append(f"rl:{scope}:127.0.0.1")
    before = metrics.RATE_LIMITED.value(limiter=scope)
    responses = await _post(_app(protection.async_ip_limit(2, 60, scope=scope)), 3)
    assert [r.status_code for r in responses] == [200, 200, 429]
    assert responses[-1].json()["code"] == "rate_limited"
    assert int(responses[-1].headers["Retry-After"]) >= 1
    assert metrics.RATE_LIMITED.value(limiter=scope) == before + 1


async def test_ip_limit_is_off_with_the_other_ip_limits(keys):
    previous = limiter.enabled
    limiter.enabled = False
    try:
        scope = f"t{uuid.uuid4().hex[:8]}"
        responses = await _post(_app(protection.async_ip_limit(1, 60, scope=scope)), 3)
        assert {r.status_code for r in responses} == {200}
        assert await redis_client.exists(f"rl:{scope}:127.0.0.1") == 0
    finally:
        limiter.enabled = previous


async def test_ip_limit_fails_closed_when_redis_is_down(monkeypatch, limits_on):
    async def down(*_a, **_k):
        raise RedisError("down")

    monkeypatch.setattr(protection, "sliding_window_hit", down)
    [response] = await _post(_app(protection.async_ip_limit(5, 60, scope="down")), 1)
    assert response.status_code == 503


def test_the_webhook_is_counted_by_one_limiter_only():
    """No double counting: the webhook has the async limit and no slowapi limit."""
    from packly.runtime.email.webhook import router

    route = next(
        r for r in router.routes if getattr(r, "path", "") == "/v1/webhooks/resend"
    )
    names = [d.call.__name__ for d in route.dependant.dependencies]  # type: ignore[attr-defined]
    assert names.count("async_ip_limit_webhook") == 1
    assert not any(
        name.endswith("resend_webhook")
        for name in limiter._route_limits
    )


# ───────────────────────── quotas ─────────────────────────
async def test_quota_refuses_with_quota_exceeded(keys):
    subject = uuid.uuid4()
    windows = (user_limits.Window("hour", 2, 3600),)
    keys.extend(user_limits.keys_for("t_quota", subject, windows))
    await protection.require_quota("t_quota", subject, windows)
    await protection.require_quota("t_quota", subject, windows)
    with pytest.raises(AppError) as refused:
        await protection.require_quota("t_quota", subject, windows)
    assert refused.value.status == 429 and refused.value.code == "quota_exceeded"
    assert int(refused.value.headers["Retry-After"]) >= 1  # type: ignore[index]
    other = uuid.uuid4()  # another tenant is unaffected
    keys.extend(user_limits.keys_for("t_quota", other, windows))
    await protection.require_quota("t_quota", other, windows)


# ───────────────────────── circuit breaker ─────────────────────────
@pytest.fixture
async def breaker(keys):
    b = CircuitBreaker(f"t{uuid.uuid4().hex[:8]}", threshold=3, cooldown_s=0.5)
    keys.extend(b._keys)
    return b


async def test_breaker_opens_after_consecutive_transient_failures(breaker):
    for _ in range(2):
        await breaker.before_call()
        await breaker.record(transient_failure=True)
    await breaker.before_call()  # still closed after 2
    await breaker.record(transient_failure=True)  # 3rd: opens
    with pytest.raises(CircuitOpen) as open_:
        await breaker.before_call()
    assert open_.value.retry_after >= 0.5 - 0.01 or open_.value.retry_after >= 1
    assert metrics.CIRCUIT_OPEN.value(provider=breaker.provider) == 1


async def test_a_success_resets_the_failure_count(breaker):
    await breaker.record(transient_failure=True)
    await breaker.record(transient_failure=True)
    await breaker.record(transient_failure=False)
    await breaker.record(transient_failure=True)
    await breaker.before_call()  # 1 failure since the success: closed


async def test_half_open_lets_one_probe_through_then_closes_on_success(breaker):
    for _ in range(3):
        await breaker.record(transient_failure=True)
    await asyncio.sleep(0.6)
    await breaker.before_call()  # the probe
    with pytest.raises(CircuitOpen):
        await breaker.before_call()  # a second caller during the probe
    await breaker.record(transient_failure=False)
    await breaker.before_call()
    await breaker.before_call()
    assert metrics.CIRCUIT_OPEN.value(provider=breaker.provider) == 0


async def test_failed_probe_reopens(breaker):
    for _ in range(3):
        await breaker.record(transient_failure=True)
    await asyncio.sleep(0.6)
    await breaker.before_call()
    await breaker.record(transient_failure=True)
    with pytest.raises(CircuitOpen):
        await breaker.before_call()


async def test_breaker_lets_calls_through_when_redis_is_down(breaker, monkeypatch):
    async def down(_op):
        raise RedisError("down")

    monkeypatch.setattr(breaker, "_call", down)
    await breaker.before_call()  # no exception: the breaker is not a second outage
    await breaker.record(transient_failure=True)
