"""Liveness and readiness endpoints.

* ``GET /healthz`` (liveness): the process is up and serving requests. It never
  touches PostgreSQL or Redis, so a dependency outage cannot make it fail.
* ``GET /readyz`` (readiness): PostgreSQL and Redis both answer a trivial
  command within ``READINESS_TIMEOUT_SECONDS``. Checks run concurrently, so the
  endpoint answers within roughly one timeout. 200 when ready, 503 otherwise.

Readiness is cached for ``READINESS_CACHE_TTL_SECONDS`` and computed by at most
one in-flight check per event loop (single flight): a flood of ``/readyz``
requests costs at most one PostgreSQL and one Redis round trip per TTL. Only
the two booleans are cached, never exceptions.

Responses name each dependency and say ``ok`` or ``unavailable``; they never
include connection strings, hosts, credentials or exception text. Failures are
logged with the exception type only.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from packly.core import db as core_db
from packly.core import redis as core_redis

log = structlog.get_logger("health")

READINESS_TIMEOUT_SECONDS = 2.0
READINESS_CACHE_TTL_SECONDS = 1.0
_NO_STORE = {"Cache-Control": "no-store"}

# (database_ok, redis_ok)
Readiness = tuple[bool, bool]

router = APIRouter(tags=["health"])


async def check_database() -> None:
    async with core_db.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis() -> None:
    if not await core_redis.redis_client.ping():
        raise RuntimeError("redis ping returned a falsy value")


async def _passes(name: str, check: Callable[[], Awaitable[None]]) -> bool:
    try:
        async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
            await check()
    # Any failure means "not ready" (incl. TimeoutError); CancelledError propagates.
    except Exception as exc:  # noqa: BLE001
        log.warning("readiness_check_failed", dependency=name, error=type(exc).__name__)
        return False
    return True


async def _check_dependencies() -> Readiness:
    database_ok, redis_ok = await asyncio.gather(
        _passes("database", check_database),
        _passes("redis", check_redis),
    )
    return database_ok, redis_ok


# ───────────────────────── Cache (single flight) ─────────────────────────
@dataclass
class _ReadinessCache:
    """Cache state for one event loop; never shared across loops."""

    loop: asyncio.AbstractEventLoop
    result: Readiness | None = None
    expires_at: float = 0.0
    inflight: asyncio.Task[Readiness] | None = None


_cache: _ReadinessCache | None = None


def reset_readiness_cache() -> None:
    """Forget the cached result (called by the lifespan on startup and shutdown).

    An in-flight check keeps running, but it writes only to the discarded state.
    """
    global _cache
    _cache = None


def _current_cache() -> _ReadinessCache:
    global _cache
    loop = asyncio.get_running_loop()
    if _cache is None or _cache.loop is not loop:
        _cache = _ReadinessCache(loop)
    return _cache


def _start_check(cache: _ReadinessCache) -> asyncio.Task[Readiness]:
    task = cache.loop.create_task(_check_dependencies())

    def finished(done: asyncio.Task[Readiness]) -> None:
        # Registered first, so it runs before any waiting request resumes.
        if cache.inflight is done:
            cache.inflight = None
        if done.cancelled() or done.exception() is not None:
            return  # nothing cached: the next request starts a fresh check
        cache.result = done.result()
        cache.expires_at = cache.loop.time() + READINESS_CACHE_TTL_SECONDS

    task.add_done_callback(finished)
    cache.inflight = task
    return task


async def current_readiness() -> Readiness:
    cache = _current_cache()
    if cache.result is not None and cache.loop.time() < cache.expires_at:
        return cache.result
    task = cache.inflight or _start_check(cache)
    # shield: a request that is cancelled (client gone) must not cancel the
    # check other requests are waiting for; the request itself is still
    # cancelled normally.
    return await asyncio.shield(task)


@router.get("/healthz")
async def liveness() -> JSONResponse:
    return JSONResponse({"status": "ok"}, headers=_NO_STORE)


@router.get("/readyz")
async def readiness() -> JSONResponse:
    try:
        database_ok, redis_ok = await current_readiness()
    # Unexpected failure of the check machinery: not ready, and never details.
    except Exception as exc:  # noqa: BLE001
        log.warning("readiness_failed", error=type(exc).__name__)
        database_ok = redis_ok = False
    ready = database_ok and redis_ok
    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            "status": "ready" if ready else "not_ready",
            "checks": {
                "database": "ok" if database_ok else "unavailable",
                "redis": "ok" if redis_ok else "unavailable",
            },
        },
        headers=_NO_STORE,
    )
