"""Liveness (/healthz) and readiness (/readyz).

All tests except ``test_readiness_with_the_test_services`` are DB-free: they
replace the engine / Redis client through monkeypatch, either with objects that
fail on any use or with real clients pointed at a closed loopback port (a real
connection failure, no service needed). The last test uses the guarded test
PostgreSQL and Redis.
"""

import asyncio
import time
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import packly.core.db as core_db
import packly.core.redis as core_redis
from packly.core import health
from packly.main import app

SENTINEL = "SENTINELhealth7c1"
CLOSED_PORT = 1  # nothing listens on 127.0.0.1:1
LEAK_MARKERS = (SENTINEL, "127.0.0.1", "asyncpg", "postgresql", "redis://", "Error")


class Untouchable:
    def __init__(self, what: str) -> None:
        self._what = what

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"{self._what}.{name} must not be used")


class RecordingLog:
    def __init__(self) -> None:
        self.entries: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **kw: Any) -> None:
        self.entries.append((event, kw))


async def get(path: str):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def ok() -> None:
    return None


def assert_no_leak(response) -> None:
    for marker in LEAK_MARKERS:
        assert marker not in response.text
        assert all(marker not in value for value in response.headers.values())


@pytest.fixture
def log(monkeypatch):
    recorder = RecordingLog()
    monkeypatch.setattr(health, "log", recorder)
    return recorder


@pytest.fixture
def unreachable_database(monkeypatch):
    engine = create_async_engine(
        f"postgresql+asyncpg://u:{SENTINEL}@127.0.0.1:{CLOSED_PORT}/x_test",
        poolclass=NullPool,
    )
    monkeypatch.setattr(core_db, "engine", engine)
    yield engine


@pytest.fixture
async def unreachable_redis(monkeypatch):
    client = Redis.from_url(
        f"redis://:{SENTINEL}@127.0.0.1:{CLOSED_PORT}/0",
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    monkeypatch.setattr(core_redis, "redis_client", client)
    yield client
    await client.aclose()


@pytest.fixture(autouse=True)
def short_timeout(monkeypatch):
    # Windows takes about 2 s to refuse a loopback connection; keep tests fast.
    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 1.0)


@pytest.fixture(autouse=True)
def fresh_readiness_cache():
    # Every test starts and ends without a cached readiness result.
    health.reset_readiness_cache()
    yield
    health.reset_readiness_cache()


# ───────────────────────── Liveness ─────────────────────────
async def test_liveness_ignores_dependencies(monkeypatch):
    monkeypatch.setattr(core_db, "engine", Untouchable("engine"))
    monkeypatch.setattr(core_redis, "redis_client", Untouchable("redis"))

    response = await get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


async def test_liveness_while_dependencies_are_down(
    unreachable_database, unreachable_redis
):
    started = time.perf_counter()
    response = await get("/healthz")
    assert response.status_code == 200
    assert time.perf_counter() - started < 0.5  # no dependency call was attempted


# ───────────────────────── Readiness ─────────────────────────
async def test_readiness_ok_when_both_checks_pass(monkeypatch, log):
    monkeypatch.setattr(health, "check_database", ok)
    monkeypatch.setattr(health, "check_redis", ok)

    response = await get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "redis": "ok"},
    }
    assert response.headers["cache-control"] == "no-store"
    assert log.entries == []


async def test_readiness_503_when_postgresql_is_unavailable(
    monkeypatch, log, unreachable_database
):
    monkeypatch.setattr(health, "check_redis", ok)

    response = await get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "redis": "ok"},
    }
    assert_no_leak(response)
    assert [event for event, _ in log.entries] == ["readiness_check_failed"]
    assert log.entries[0][1]["dependency"] == "database"
    assert SENTINEL not in repr(log.entries)


async def test_readiness_503_when_redis_is_unavailable(
    monkeypatch, log, unreachable_redis
):
    monkeypatch.setattr(health, "check_database", ok)

    response = await get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "ok", "redis": "unavailable"},
    }
    assert_no_leak(response)
    assert log.entries[0][1]["dependency"] == "redis"
    assert SENTINEL not in repr(log.entries)


async def test_readiness_503_when_both_are_unavailable(
    log, unreachable_database, unreachable_redis
):
    started = time.perf_counter()
    response = await get("/readyz")
    elapsed = time.perf_counter() - started

    assert response.status_code == 503
    assert response.json()["checks"] == {
        "database": "unavailable",
        "redis": "unavailable",
    }
    assert_no_leak(response)
    assert elapsed < 2 * health.READINESS_TIMEOUT_SECONDS  # checks run concurrently
    assert sorted(kw["dependency"] for _, kw in log.entries) == ["database", "redis"]


async def test_readiness_times_out_on_a_hanging_dependency(monkeypatch, log):
    async def hangs() -> None:
        await asyncio.sleep(30)

    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(health, "check_database", hangs)
    monkeypatch.setattr(health, "check_redis", ok)

    started = time.perf_counter()
    response = await get("/readyz")

    assert time.perf_counter() - started < 1.5
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"
    assert log.entries == [
        ("readiness_check_failed", {"dependency": "database", "error": "TimeoutError"})
    ]


async def test_readiness_hides_exception_details(monkeypatch, log):
    async def leaky() -> None:
        raise RuntimeError(f"connect to db.internal:5432 failed, password={SENTINEL}")

    monkeypatch.setattr(health, "check_database", leaky)
    monkeypatch.setattr(health, "check_redis", ok)

    response = await get("/readyz")

    assert response.status_code == 503
    assert "db.internal" not in response.text
    assert_no_leak(response)
    assert log.entries == [
        ("readiness_check_failed", {"dependency": "database", "error": "RuntimeError"})
    ]


async def test_redis_ping_returning_false_is_not_ready(monkeypatch, log):
    class FalsyPing:
        async def ping(self) -> bool:
            return False

    monkeypatch.setattr(core_redis, "redis_client", FalsyPing())
    monkeypatch.setattr(health, "check_database", ok)

    response = await get("/readyz")

    assert response.status_code == 503
    assert response.json()["checks"]["redis"] == "unavailable"


# ───────────────────────── Readiness cache (single flight) ─────────────────────────
class CountingCheck:
    """A dependency check that counts calls, can wait on a gate, and can fail."""

    def __init__(self, gate: asyncio.Event | None = None, fail: bool = False) -> None:
        self.calls = 0
        self.gate, self.fail = gate, fail

    async def __call__(self) -> None:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError(f"db.internal:5432 password={SENTINEL}")


@pytest.fixture
def checks(monkeypatch):
    database, redis = CountingCheck(), CountingCheck()
    monkeypatch.setattr(health, "check_database", database)
    monkeypatch.setattr(health, "check_redis", redis)
    return database, redis


async def wait_until(condition, timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0)


async def test_requests_within_the_ttl_reuse_the_result(checks):
    database, redis = checks
    responses = [await get("/readyz") for _ in range(5)]

    assert [r.status_code for r in responses] == [200] * 5
    assert (database.calls, redis.calls) == (1, 1)


async def test_dependencies_are_checked_again_after_the_ttl(checks, monkeypatch):
    database, redis = checks
    monkeypatch.setattr(health, "READINESS_CACHE_TTL_SECONDS", 0.05)

    assert (await get("/readyz")).status_code == 200
    await asyncio.sleep(0.1)
    assert (await get("/readyz")).status_code == 200

    assert (database.calls, redis.calls) == (2, 2)


async def test_concurrent_requests_share_one_check(checks):
    database, redis = checks
    gate = asyncio.Event()
    database.gate = redis.gate = gate

    requests = [asyncio.create_task(get("/readyz")) for _ in range(25)]
    await wait_until(lambda: database.calls == 1 and redis.calls == 1)
    await asyncio.sleep(0.05)  # let every request reach the cache
    assert (database.calls, redis.calls) == (1, 1)

    gate.set()
    responses = await asyncio.gather(*requests)
    assert {r.status_code for r in responses} == {200}
    assert (database.calls, redis.calls) == (1, 1)


async def test_both_dependency_checks_run_concurrently(monkeypatch):
    async def hangs() -> None:
        await asyncio.sleep(30)

    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(health, "check_database", hangs)
    monkeypatch.setattr(health, "check_redis", hangs)

    started = time.perf_counter()
    response = await get("/readyz")
    elapsed = time.perf_counter() - started

    assert response.status_code == 503
    assert 0.3 <= elapsed < 0.55  # one timeout, not two in sequence


async def test_a_failed_check_is_cached_as_unavailable(checks, log):
    database, redis = checks
    database.fail = True

    first, second = await get("/readyz"), await get("/readyz")

    for response in (first, second):
        assert response.status_code == 503
        assert response.json()["checks"] == {"database": "unavailable", "redis": "ok"}
        assert_no_leak(response)
    assert (database.calls, redis.calls) == (1, 1)
    assert log.entries == [
        ("readiness_check_failed", {"dependency": "database", "error": "RuntimeError"})
    ]


async def test_an_unexpected_error_is_not_cached_and_not_exposed(
    checks, log, monkeypatch
):
    real = health._check_dependencies
    attempts = 0

    async def broken_once() -> tuple[bool, bool]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError(f"internal failure {SENTINEL}")
        return await real()

    monkeypatch.setattr(health, "_check_dependencies", broken_once)

    first = await get("/readyz")
    assert first.status_code == 503
    assert first.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "redis": "unavailable"},
    }
    assert_no_leak(first)
    assert log.entries == [("readiness_failed", {"error": "RuntimeError"})]

    second = await get("/readyz")  # the error was not cached
    assert second.status_code == 200
    assert attempts == 2


async def test_a_cancelled_request_does_not_cancel_the_shared_check(checks):
    database, redis = checks
    gate = asyncio.Event()
    database.gate = gate

    waiter = asyncio.create_task(health.current_readiness())
    await wait_until(lambda: database.calls == 1)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    cache = health._cache
    assert cache is not None and cache.inflight is not None
    assert not cache.inflight.done()  # still running for everyone else

    gate.set()
    await wait_until(lambda: cache.inflight is None)
    assert await health.current_readiness() == (True, True)
    assert (database.calls, redis.calls) == (1, 1)  # its result was cached


async def test_a_cancelled_check_does_not_lock_or_poison_the_cache(checks):
    database, _ = checks
    gate = asyncio.Event()
    database.gate = gate

    waiter = asyncio.create_task(health.current_readiness())
    await wait_until(lambda: database.calls == 1)
    cache = health._cache
    assert cache is not None and cache.inflight is not None
    cache.inflight.cancel()  # e.g. the event loop shutting down
    with pytest.raises(asyncio.CancelledError):
        await waiter

    assert cache.inflight is None and cache.result is None
    database.gate = None
    assert await health.current_readiness() == (True, True)  # a fresh check
    assert database.calls == 2


async def test_a_cancelled_endpoint_request_leaves_the_shared_check_running(checks):
    """Endpoint level: cancel one in-flight /readyz request while another waits.

    The request is cancelled in-process (its task is cancelled while the app is
    awaiting the shared check). That is what a server does when it cancels a
    request task; it is NOT a faithful reproduction of a TCP client disconnect,
    whose effect on the handler depends on the server and middleware in use.
    """
    database, redis = checks
    gate = asyncio.Event()
    database.gate = gate

    cancelled = asyncio.create_task(get("/readyz"))
    survivor = asyncio.create_task(get("/readyz"))
    await wait_until(lambda: database.calls == 1)
    await asyncio.sleep(0.05)  # both requests are now waiting on the same check

    cache = health._cache
    assert cache is not None and cache.inflight is not None
    shared_check = cache.inflight

    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert not shared_check.done()  # the shared check was not cancelled

    gate.set()
    response = await survivor  # the other request still gets the result
    assert response.status_code == 200
    assert response.json()["status"] == "ready"

    cached = await get("/readyz")  # and the result was cached
    assert cached.status_code == 200
    assert (database.calls, redis.calls) == (1, 1)


def test_the_cache_is_never_shared_across_event_loops(checks):
    database, _ = checks
    assert asyncio.run(health.current_readiness()) == (True, True)
    assert asyncio.run(health.current_readiness()) == (True, True)
    assert database.calls == 2  # a new loop never reuses another loop's state


async def test_reset_discards_the_cached_result(checks):
    database, _ = checks
    await health.current_readiness()
    health.reset_readiness_cache()
    await health.current_readiness()
    assert database.calls == 2


# ───────────────────────── Real test services ─────────────────────────
@pytest.mark.usefixtures("verified_test_db")
async def test_readiness_with_the_test_services():
    """Uses the application's own engine and Redis client (guarded test targets)."""
    response = await get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "redis": "ok"},
    }
