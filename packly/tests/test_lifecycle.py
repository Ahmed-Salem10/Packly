"""Application lifespan: startup, shutdown, cleanup and partial failure.

DB-free. The real engine and Redis client are replaced (through monkeypatch) by
fakes that record dispose()/aclose() and fail on any other use, so these tests
also prove that startup never connects to PostgreSQL or Redis.
"""

import asyncio
from collections.abc import MutableMapping
from typing import Any

import pytest

import packly.core.db as core_db
import packly.core.redis as core_redis
from packly.core import health, lifecycle
from packly.core.config import ConfigError
from packly.main import app

SENTINEL = "SENTINEL-lifecycle-9f3"


class FakeEngine:
    def __init__(self, events: list[str], fail: bool = False) -> None:
        self.events, self.fail = events, fail

    async def dispose(self) -> None:
        self.events.append("database.dispose")
        if self.fail:
            raise RuntimeError(f"db.internal:5432 password={SENTINEL}")

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"engine.{name} must not be used by the lifespan")


class FakeRedis:
    def __init__(self, events: list[str], fail: bool = False) -> None:
        self.events, self.fail = events, fail

    async def aclose(self) -> None:
        self.events.append("redis.aclose")
        if self.fail:
            raise RuntimeError(f"cache.internal:6379 password={SENTINEL}")

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"redis.{name} must not be used by the lifespan")


class RecordingLog:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, dict[str, Any]]] = []

    def info(self, event: str, **kw: Any) -> None:
        self.entries.append(("info", event, kw))

    def error(self, event: str, **kw: Any) -> None:
        self.entries.append(("error", event, kw))

    def events(self) -> list[str]:
        return [event for _, event, _ in self.entries]

    def text(self) -> str:
        return repr(self.entries)


@pytest.fixture
def fakes(monkeypatch):
    events: list[str] = []
    log = RecordingLog()
    engine, redis = FakeEngine(events), FakeRedis(events)
    monkeypatch.setattr(core_db, "engine", engine)
    monkeypatch.setattr(core_redis, "redis_client", redis)
    monkeypatch.setattr(lifecycle, "log", log)
    return events, log, engine, redis


async def test_startup_and_shutdown_close_each_resource_once(fakes):
    events, log, engine, redis = fakes

    async with app.router.lifespan_context(app):
        assert events == []  # nothing is closed (or opened) while serving
        assert "startup_complete" in log.events()
        # The lifespan reuses the existing singletons; it creates no new clients.
        assert core_db.engine is engine and core_redis.redis_client is redis

    # Reverse order of RESOURCES: Redis first, then the database engine.
    assert events == ["redis.aclose", "database.dispose"]
    assert log.events()[-1] == "shutdown_complete"
    assert ("info", "resource_closed", {"resource": "database"}) in log.entries
    assert ("info", "resource_closed", {"resource": "redis"}) in log.entries


async def test_partial_startup_failure_still_closes_resources(fakes, monkeypatch):
    events, log, _, _ = fakes

    def broken_settings():
        raise ConfigError("JWT_SECRET_KEY must be at least 32 characters (production).")

    monkeypatch.setattr(lifecycle, "get_settings", broken_settings)

    with pytest.raises(ConfigError):
        async with app.router.lifespan_context(app):
            pytest.fail("the application must not start")

    assert events == ["redis.aclose", "database.dispose"]
    assert ("error", "startup_failed", {"error": "ConfigError"}) in log.entries
    assert "startup_complete" not in log.events()


@pytest.mark.parametrize("failing", ["database", "redis"])
async def test_one_failing_close_does_not_block_the_others(fakes, monkeypatch, failing):
    events, log, engine, redis = fakes
    (engine if failing == "database" else redis).fail = True

    async with app.router.lifespan_context(app):
        pass  # shutdown must complete without raising

    assert events == ["redis.aclose", "database.dispose"]
    assert (
        "error",
        "resource_close_failed",
        {"resource": failing, "error": "RuntimeError"},
    ) in log.entries
    assert log.events()[-1] == "shutdown_complete"
    assert SENTINEL not in log.text()  # exception messages are never logged


async def test_closers_target_the_application_singletons(fakes):
    events, _, _, _ = fakes
    await lifecycle.close_database()
    await lifecycle.close_redis()
    assert events == ["database.dispose", "redis.aclose"]


async def test_lifespan_resets_the_readiness_cache(fakes, monkeypatch):
    async def ok() -> None:
        return None

    monkeypatch.setattr(health, "check_database", ok)
    monkeypatch.setattr(health, "check_redis", ok)
    await health.current_readiness()  # cached from "an earlier lifespan"
    assert health._cache is not None and health._cache.result is not None

    async with app.router.lifespan_context(app):
        assert health._cache is None  # nothing carried into this lifespan
        await health.current_readiness()
        assert health._cache is not None

    assert health._cache is None  # nothing outlives it


def test_resources_registered_in_startup_order():
    assert [name for name, _ in lifecycle.RESOURCES] == ["database", "redis"]


class AsgiLifespan:
    """Drives the app's ASGI lifespan protocol the way uvicorn does."""

    def __init__(self) -> None:
        self.inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.sent: list[MutableMapping[str, Any]] = []
        self.task: asyncio.Task[None] | None = None

    async def _receive(self) -> dict[str, Any]:
        return await self.inbox.get()

    async def _send(self, message: MutableMapping[str, Any]) -> None:
        self.sent.append(message)

    def types(self) -> list[str]:
        return [m["type"] for m in self.sent]

    async def _wait_for(self, count: int) -> None:
        async with asyncio.timeout(5):
            while len(self.sent) < count:
                await asyncio.sleep(0.01)

    async def startup(self) -> None:
        scope = {"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}
        self.task = asyncio.create_task(app(scope, self._receive, self._send))
        await self.inbox.put({"type": "lifespan.startup"})
        await self._wait_for(1)

    async def shutdown(self) -> None:
        assert self.task is not None
        await self.inbox.put({"type": "lifespan.shutdown"})
        await self._wait_for(2)
        await self.task


async def test_app_runs_the_packly_lifespan(fakes):
    """FastAPI wraps the app's lifespan, so check behaviour, not identity."""
    events, log, _, _ = fakes
    server = AsgiLifespan()

    await server.startup()
    assert server.types() == ["lifespan.startup.complete"]
    assert "startup_complete" in log.events()
    assert events == []

    await server.shutdown()
    assert server.types() == ["lifespan.startup.complete", "lifespan.shutdown.complete"]
    assert events == ["redis.aclose", "database.dispose"]


async def test_app_reports_startup_failure_to_the_server(fakes, monkeypatch):
    events, _, _, _ = fakes

    def broken_settings():
        raise ConfigError(f"DATABASE_URL must use ... {SENTINEL}")

    monkeypatch.setattr(lifecycle, "get_settings", broken_settings)
    server = AsgiLifespan()

    await server.startup()
    with pytest.raises(ConfigError):
        await server.task  # type: ignore[misc]

    assert server.types() == ["lifespan.startup.failed"]
    assert events == ["redis.aclose", "database.dispose"]
