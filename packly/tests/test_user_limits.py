"""Per-user organization-creation limits (O4: 5 per hour, 20 per day; 4.3 item 9).

Runs against the TEST Redis; every key a test creates is deleted afterwards.
"""

import asyncio
import uuid

import pytest

from packly.core import user_limits as ul
from packly.core.redis import redis_client

ACTION = ul.ORGANIZATION_CREATE_ACTION
WINDOWS = ul.ORGANIZATION_CREATE


@pytest.fixture
async def user():
    """A fresh user id whose limit keys are removed after the test."""
    users: list[uuid.UUID] = []

    def make() -> uuid.UUID:
        users.append(uuid.uuid4())
        return users[-1]

    yield make
    keys = [k for u in users for k in ul.keys_for(ACTION, u, WINDOWS)]
    if keys:
        await redis_client.delete(*keys)
    for u in users:
        assert [k async for k in redis_client.scan_iter(match=f"*{u}*")] == []


async def _counts(user_id: uuid.UUID) -> list[int]:
    values = await redis_client.mget(ul.keys_for(ACTION, user_id, WINDOWS))
    return [int(v or 0) for v in values]


def test_values_match_the_approved_limits():
    assert [(w.limit, w.seconds) for w in WINDOWS] == [(5, 3600), (20, 86400)]


async def test_sixth_creation_in_an_hour_is_refused(user):
    u = user()
    results = [await ul.consume(ACTION, u, WINDOWS) for _ in range(6)]
    assert [r.allowed for r in results] == [True] * 5 + [False]
    assert 1 <= results[-1].retry_after <= 3600


async def test_a_refused_attempt_consumes_nothing(user):
    u = user()
    for _ in range(5):
        await ul.consume(ACTION, u, WINDOWS)
    for _ in range(3):
        assert not (await ul.consume(ACTION, u, WINDOWS)).allowed
    assert await _counts(u) == [5, 5]


async def test_daily_limit_applies_when_the_hour_has_room(user):
    u = user()
    hour_key, day_key = ul.keys_for(ACTION, u, WINDOWS)
    await redis_client.set(day_key, 20, ex=50_000)
    decision = await ul.consume(ACTION, u, WINDOWS)
    assert not decision.allowed
    assert 3600 < decision.retry_after <= 50_000
    assert await redis_client.exists(hour_key) == 0  # nothing counted


async def test_windows_get_their_ttl_when_they_start(user):
    u = user()
    await ul.consume(ACTION, u, WINDOWS)
    hour_key, day_key = ul.keys_for(ACTION, u, WINDOWS)
    assert 0 < await redis_client.ttl(hour_key) <= 3600
    assert 3600 < await redis_client.ttl(day_key) <= 86400


async def test_users_have_independent_budgets(user):
    a, b = user(), user()
    for _ in range(5):
        await ul.consume(ACTION, a, WINDOWS)
    assert not (await ul.consume(ACTION, a, WINDOWS)).allowed
    assert (await ul.consume(ACTION, b, WINDOWS)).allowed


async def test_concurrent_attempts_never_exceed_the_limit(user):
    u = user()
    results = await asyncio.gather(*(ul.consume(ACTION, u, WINDOWS) for _ in range(30)))
    assert sum(r.allowed for r in results) == 5
    assert await _counts(u) == [5, 5]


async def test_keys_hold_the_user_id_only(user):
    u = user()
    await ul.consume(ACTION, u, WINDOWS)
    assert ul.keys_for(ACTION, u, WINDOWS) == [
        f"ul:{ACTION}:{u}:hour",
        f"ul:{ACTION}:{u}:day",
    ]
