"""Atomic OTP guarantees (utils/otp.py) against the test Redis.

These are the properties that concurrency must not break: no more than
MAX_ATTEMPTS guesses are ever compared against one code, a code is used once,
and no more codes are sent than the cooldown and per-address quotas allow.
Every test deletes exactly the keys it creates.
"""

import asyncio
import uuid

import pytest
from redis.asyncio import BlockingConnectionPool, Redis

import tests
from packly.core.config import get_settings
from packly.core.redis import redis_client
from packly.modules.identity.utils import otp as otp_module
from packly.modules.identity.utils.otp import (
    OTP_SENDS_PER_DAY,
    OTP_SENDS_PER_HOUR,
    SendRefused,
    email_subject,
    issue_otp,
    otp_keys,
    reserve_send,
    verify_otp,
)

RIGHT = "424242"
WRONG = [f"{n:06d}" for n in range(100)]  # never equal to RIGHT


@pytest.fixture
async def subject():
    value = email_subject(f"otp-{uuid.uuid4().hex}@example.com")
    yield value
    keys = otp_keys(value)
    await redis_client.delete(keys.code, keys.cooldown, keys.sends_hour, keys.sends_day)


class InterleavingRedis:
    """Waits before every Redis command, as network latency would.

    Concurrent requests then interleave command by command. A design that
    checks, compares and counts in separate commands (the H1 bug) lets every
    concurrent guess be compared before any is counted; an atomic script
    cannot be interleaved. One connection keeps the arrival order of the
    commands equal to the order they were issued.
    """

    LATENCY = 0.05

    def __init__(self, inner: Redis) -> None:
        self._inner = inner

    def register_script(self, source: str):
        script = self._inner.register_script(source)

        async def call(*args, **kwargs):
            await asyncio.sleep(self.LATENCY)
            return await script(*args, **kwargs)

        return call

    def __getattr__(self, name: str):
        attr = getattr(self._inner, name)

        async def call(*args, **kwargs):
            await asyncio.sleep(self.LATENCY)
            return await attr(*args, **kwargs)

        return call


@pytest.fixture
async def interleaving_redis(monkeypatch):
    pool = BlockingConnectionPool.from_url(
        tests.GUARD.redis_url, max_connections=1, decode_responses=True
    )
    client = Redis(connection_pool=pool)
    monkeypatch.setattr(otp_module, "redis_client", InterleavingRedis(client))
    yield client
    await client.aclose()
    await pool.disconnect()


async def _attempts(subject: str) -> int | None:
    value = await redis_client.hget(otp_keys(subject).code, "a")
    return None if value is None else int(value)


# ───────────────────────── Attempt budget (H1, M4) ─────────────────────────
async def test_right_code_after_max_concurrent_wrong_guesses_is_rejected(
    subject, interleaving_redis
):
    await issue_otp(subject, RIGHT)
    guesses = WRONG[:30] + [RIGHT]  # the right code is submitted last

    results = await asyncio.gather(*(verify_otp(subject, g) for g in guesses))

    assert results[-1] is False
    assert not any(results)
    assert await redis_client.exists(otp_keys(subject).code) == 0


async def test_concurrent_wrong_guesses_exhaust_the_code(subject):
    """Real connection pool, no injected latency: 40 concurrent wrong guesses
    spend the budget, the code is gone and the right code is then refused."""
    for _ in range(10):
        await issue_otp(subject, RIGHT)
        results = await asyncio.gather(*(verify_otp(subject, g) for g in WRONG[:40]))
        assert not any(results)
        assert await redis_client.exists(otp_keys(subject).code) == 0
        assert not await verify_otp(subject, RIGHT)


async def test_valid_code_is_rejected_once_attempts_are_exhausted(subject):
    await issue_otp(subject, RIGHT)
    for guess in WRONG[:4]:
        assert not await verify_otp(subject, guess)
    assert await _attempts(subject) == 4

    assert not await verify_otp(subject, WRONG[4])  # 5th wrong guess

    assert await redis_client.exists(otp_keys(subject).code) == 0
    assert not await verify_otp(subject, RIGHT)


async def test_wrong_guesses_without_consume_still_count(subject):
    await issue_otp(subject, RIGHT)
    for guess in WRONG[:5]:
        assert not await verify_otp(subject, guess, consume=False)
    assert not await verify_otp(subject, RIGHT, consume=False)


async def test_new_code_invalidates_the_previous_one_and_resets_the_budget(subject):
    await issue_otp(subject, "111111")
    for guess in WRONG[:4]:
        await verify_otp(subject, guess)

    await issue_otp(subject, RIGHT)

    assert await _attempts(subject) == 0
    assert not await verify_otp(subject, "111111")  # replaced
    for guess in WRONG[:3]:
        await verify_otp(subject, guess)
    assert await verify_otp(subject, RIGHT)


async def test_attempt_counter_lives_exactly_as_long_as_its_code(subject):
    """L5: the budget is a field of the code, so it cannot expire separately."""
    await issue_otp(subject, RIGHT)
    await verify_otp(subject, WRONG[0])
    key = otp_keys(subject).code
    assert await redis_client.hgetall(key) == {
        "h": await redis_client.hget(key, "h"),
        "a": "1",
    }
    assert 0 < await redis_client.ttl(key) <= get_settings().otp_ttl


async def test_concurrent_use_of_one_code_succeeds_once(subject):
    await issue_otp(subject, RIGHT)
    results = await asyncio.gather(*(verify_otp(subject, RIGHT) for _ in range(10)))
    assert results.count(True) == 1


async def test_non_consuming_check_keeps_the_code(subject):
    await issue_otp(subject, RIGHT)
    assert await verify_otp(subject, RIGHT, consume=False)
    assert await verify_otp(subject, RIGHT, consume=True)
    assert not await verify_otp(subject, RIGHT)


async def test_stored_value_is_an_hmac_not_the_code(subject):
    await issue_otp(subject, RIGHT)
    stored = await redis_client.hget(otp_keys(subject).code, "h")
    assert stored is not None and RIGHT not in stored and len(stored) == 64


# ───────────────────────── Send limits (M3) ─────────────────────────
async def _reserve_many(subject: str, n: int, **kwargs) -> list[SendRefused | None]:
    async def one():
        try:
            await reserve_send(subject, **kwargs)
        except SendRefused as refused:
            return refused
        return None

    return await asyncio.gather(*(one() for _ in range(n)))


async def test_concurrent_requests_respect_the_cooldown(subject):
    results = await _reserve_many(subject, 20)
    assert results.count(None) == 1
    assert {r.reason for r in results if r is not None} == {"cooldown"}
    assert int(await redis_client.get(otp_keys(subject).sends_hour)) == 1


async def test_concurrent_requests_never_exceed_five_per_hour(subject):
    results = await _reserve_many(subject, 30, cooldown_seconds=0)

    assert results.count(None) == OTP_SENDS_PER_HOUR == 5
    refused = [r for r in results if r is not None]
    assert {r.reason for r in refused} == {"hourly"}
    assert all(0 < r.retry_after <= 3600 for r in refused)
    keys = otp_keys(subject)
    assert int(await redis_client.get(keys.sends_hour)) == 5
    assert 0 < await redis_client.ttl(keys.sends_hour) <= 3600


async def test_concurrent_requests_never_exceed_ten_per_day(subject):
    keys = otp_keys(subject)
    granted = 0
    for _ in range(4):  # four "hours": the hourly window is reset in between
        results = await _reserve_many(subject, 30, cooldown_seconds=0)
        granted += results.count(None)
        await redis_client.delete(keys.sends_hour)

    assert granted == OTP_SENDS_PER_DAY == 10
    with pytest.raises(SendRefused) as excinfo:
        await reserve_send(subject, cooldown_seconds=0)
    assert excinfo.value.reason == "daily"
    assert 0 < excinfo.value.retry_after <= 86400
    assert int(await redis_client.get(keys.sends_day)) == 10
    assert 0 < await redis_client.ttl(keys.sends_day) <= 86400


async def test_refused_requests_are_not_counted(subject):
    await reserve_send(subject)
    for _ in range(5):
        with pytest.raises(SendRefused):
            await reserve_send(subject)
    keys = otp_keys(subject)
    assert int(await redis_client.get(keys.sends_hour)) == 1
    assert int(await redis_client.get(keys.sends_day)) == 1


async def test_keys_never_contain_the_address():
    email = "visible.person@example.com"
    keys = otp_keys(email_subject(email))
    for key in (keys.code, keys.cooldown, keys.sends_hour, keys.sends_day):
        assert "visible" not in key and "example" not in key
