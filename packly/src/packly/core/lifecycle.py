"""Application lifespan: controlled startup and clean shutdown.

The database engine and the Redis client are module-level singletons
(``packly.core.db.engine``, ``packly.core.redis.redis_client``) that connect
lazily on first use. The lifespan does not create second copies; it owns their
shutdown. Cleanup is registered first, so a failure in any later startup step
still closes everything. Startup never connects to PostgreSQL or Redis (that is
the readiness check's job) and never runs migrations.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from fastapi import FastAPI

from packly.core import db as core_db
from packly.core import redis as core_redis
from packly.core.config import get_settings
from packly.core.health import reset_readiness_cache

log = structlog.get_logger("lifecycle")


async def close_database() -> None:
    """Close every pooled connection of the application engine."""
    await core_db.engine.dispose()


async def close_redis() -> None:
    """Close the Redis client and its connection pool."""
    await core_redis.redis_client.aclose()


# (name, closer) in startup order; closed in reverse order on shutdown.
RESOURCES: list[tuple[str, Callable[[], Awaitable[None]]]] = [
    ("database", close_database),
    ("redis", close_redis),
]


async def _close(name: str, closer: Callable[[], Awaitable[None]]) -> None:
    """Close one resource; a failure is logged and never stops the others."""
    try:
        await closer()
    except Exception as exc:  # noqa: BLE001 - one failed close must not stop the rest
        # Type only: messages can contain hosts or connection details.
        log.error("resource_close_failed", resource=name, error=type(exc).__name__)
    else:
        log.info("resource_closed", resource=name)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with AsyncExitStack() as stack:
        for name, closer in RESOURCES:
            stack.push_async_callback(_close, name, closer)
        # Runs first on shutdown: no cached readiness outlives this lifespan.
        stack.callback(reset_readiness_cache)
        reset_readiness_cache()  # nor survives into it from an earlier one

        try:
            settings = get_settings()  # validated configuration (ConfigError if bad)
        except Exception as exc:
            log.error("startup_failed", error=type(exc).__name__)
            raise  # the exit stack still closes the resources registered above
        if settings.metrics_port is not None:  # Step 3.3: internal port only
            from packly.core.internal_server import InternalServer, metrics_handler

            server = InternalServer(
                {"/metrics": metrics_handler},
                settings.metrics_host,
                settings.metrics_port,
            )
            await server.start()
            stack.push_async_callback(server.stop)
        log.info("startup_complete", app_env=settings.app_env)

        yield

        log.info("shutdown_started")
    log.info("shutdown_complete")
