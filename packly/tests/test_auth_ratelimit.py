"""Refresh rate limits (D26, T32): 10/min per token hash, 120/min per IP,
each enforced atomically by one Lua script and independently of the other.
Runs against the TEST Redis; every key it creates is deleted afterwards.
"""

import asyncio
import uuid

import pytest

from packly.core import auth_ratelimit as rl
from packly.core.ratelimit import limiter
from packly.core.redis import redis_client
from packly.core.security import hash_refresh_token
from tests.identity.auth_helpers import cookie_value, refresh


@pytest.fixture
async def enabled():
    """Turn the limiter on for one test and remove every key it made."""
    tracked: list[tuple[str | None, str]] = []

    def track(token_hash, ip):
        tracked.append((token_hash, ip))

    previous = limiter.enabled
    limiter.enabled = True
    yield track
    limiter.enabled = previous
    names = set()
    for token_hash, ip in tracked:
        if token_hash:
            names.add(rl.TOKEN_KEY.format(token_hash))
        names.add(rl.IP_KEY.format(ip))
    if names:
        await redis_client.delete(*names)


def fresh_ip() -> str:
    n = uuid.uuid4().int
    return f"10.{n % 250}.{(n >> 8) % 250}.{(n >> 16) % 250}"


async def test_eleventh_refresh_with_one_token_is_refused(enabled):
    token_hash = hash_refresh_token(uuid.uuid4().hex)
    ip = fresh_ip()
    enabled(token_hash, ip)
    results = [await rl.check_refresh_limits(token_hash, ip) for _ in range(11)]
    assert [r.allowed for r in results] == [True] * 10 + [False]
    assert 1 <= results[-1].retry_after <= rl.WINDOW_SECONDS


async def test_ip_limit_applies_even_with_fresh_tokens(enabled):
    ip = fresh_ip()
    allowed = []
    for _ in range(121):
        token_hash = hash_refresh_token(uuid.uuid4().hex)
        enabled(token_hash, ip)
        allowed.append((await rl.check_refresh_limits(token_hash, ip)).allowed)
    assert allowed == [True] * 120 + [False]


async def test_limits_are_independent(enabled):
    """A token over its limit does not consume another token's budget."""
    ip = fresh_ip()
    hot = hash_refresh_token(uuid.uuid4().hex)
    cold = hash_refresh_token(uuid.uuid4().hex)
    enabled(hot, ip)
    enabled(cold, ip)
    for _ in range(12):
        await rl.check_refresh_limits(hot, ip)
    assert (await rl.check_refresh_limits(cold, ip)).allowed


async def test_concurrent_requests_never_exceed_either_limit(enabled):
    ip = fresh_ip()
    token_hash = hash_refresh_token(uuid.uuid4().hex)
    enabled(token_hash, ip)
    results = await asyncio.gather(
        *(rl.check_refresh_limits(token_hash, ip) for _ in range(30))
    )
    assert sum(r.allowed for r in results) == rl.REFRESH_PER_TOKEN

    ip2 = fresh_ip()
    hashes = [hash_refresh_token(uuid.uuid4().hex) for _ in range(150)]
    for h in hashes:
        enabled(h, ip2)
    # Waves of 50 concurrent calls: the shared Redis client's connection pool
    # is the bound on concurrency here, not the limiter.
    results = []
    for start in range(0, len(hashes), 50):
        wave = hashes[start : start + 50]
        results += await asyncio.gather(
            *(rl.check_refresh_limits(h, ip2) for h in wave)
        )
    assert sum(r.allowed for r in results) == rl.REFRESH_PER_IP


async def test_keys_contain_the_hash_never_the_token(enabled):
    token = uuid.uuid4().hex + uuid.uuid4().hex
    token_hash = hash_refresh_token(token)
    ip = fresh_ip()
    enabled(token_hash, ip)
    await rl.check_refresh_limits(token_hash, ip)
    assert await redis_client.exists(rl.TOKEN_KEY.format(token_hash)) == 1
    found = [k async for k in redis_client.scan_iter(match=f"*{token}*")]
    assert found == []


async def test_disabled_limiter_touches_no_key():
    previous = limiter.enabled
    limiter.enabled = False
    try:
        token_hash = hash_refresh_token(uuid.uuid4().hex)
        assert (await rl.check_refresh_limits(token_hash, fresh_ip())).allowed
        assert await redis_client.exists(rl.TOKEN_KEY.format(token_hash)) == 0
    finally:
        limiter.enabled = previous


async def test_429_keeps_the_cookie(client, enabled, make_user, sign_in):
    issued = await sign_in(await make_user())
    token_hash = hash_refresh_token(issued.refresh_token)
    ip = "127.0.0.1"
    enabled(token_hash, ip)
    # Pre-fill this token's budget; the IP key is shared with other tests,
    # so it is deleted afterwards like the token key.
    await redis_client.set(rl.TOKEN_KEY.format(token_hash), rl.REFRESH_PER_TOKEN, ex=60)
    limiter.enabled = True  # the client fixture turned it off
    r = await refresh(client, issued.refresh_token)
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    assert "set-cookie" not in r.headers


async def test_superseded_requests_count_against_the_token_limit(
    client, enabled, make_user, sign_in
):
    """A stale token answered 409 still spends its budget: the 11th is 429."""
    issued = await sign_in(await make_user())
    t1 = cookie_value(await refresh(client, issued.refresh_token))
    assert t1 is not None
    assert (await refresh(client, t1)).status_code == 200
    token_hash = hash_refresh_token(issued.refresh_token)
    ip = "127.0.0.1"
    enabled(token_hash, ip)
    await redis_client.delete(rl.TOKEN_KEY.format(token_hash))
    limiter.enabled = True  # the client fixture turned it off

    codes = [
        (await refresh(client, issued.refresh_token)).status_code
        for _ in range(rl.REFRESH_PER_TOKEN + 1)
    ]
    assert codes == [409] * rl.REFRESH_PER_TOKEN + [429]
