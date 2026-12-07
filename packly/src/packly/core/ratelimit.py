"""Rate limiting (slowapi over limits' Redis storage).

The storage is a SYNCHRONOUS redis-py client, and slowapi calls it directly
from async endpoints, so every rate-limit check runs on the event loop. The
socket timeouts below bound how long one check can block the loop when Redis is
slow or unreachable; they do not make the limiter non-blocking. With Redis
unavailable a check raises instead of hanging (slowapi does not swallow errors).
"""

import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from limits import RateLimitItem, parse
from redis.connection import ConnectionPool
from redis.exceptions import RedisError
from slowapi import Limiter
from slowapi.util import get_remote_address

from packly.core.config import Settings, get_settings
from packly.core.db_errors import service_unavailable
from packly.core.errors import AppError
from packly.core.metrics import RATE_LIMITED
from packly.core.tls import VerifiedSyncSSLConnection, redis_connection_kwargs

# Passed through slowapi's documented ``storage_options`` to limits' RedisStorage,
# which passes them to ``redis.from_url``. Seconds.
REDIS_STORAGE_OPTIONS: dict[str, float] = {
    "socket_connect_timeout": 1.0,
    "socket_timeout": 1.0,
}

settings = get_settings()


def storage_options_for(settings: Settings) -> dict[str, Any]:
    """limits' RedisStorage options.

    Production (Step 2.8, H2): a ready-made pool whose connections verify the
    certificate and host name exactly like the application client
    (``core.tls``); limits then never calls ``redis.from_url``. Elsewhere the
    URL is used as before.
    """
    options: dict[str, Any] = dict(REDIS_STORAGE_OPTIONS)
    if settings.is_production:
        pool_kwargs: dict[str, Any] = {
            **redis_connection_kwargs(settings),
            **REDIS_STORAGE_OPTIONS,
        }
        options = {
            "connection_pool": ConnectionPool(
                connection_class=VerifiedSyncSSLConnection, **pool_kwargs
            )
        }
    return options


def build_limiter(storage_uri: str, options: dict[str, Any] | None = None) -> Limiter:
    return Limiter(
        key_func=get_remote_address,
        storage_uri=storage_uri,
        # slowapi annotates this as Dict[str, str]; redis-py needs numbers.
        storage_options=options if options is not None else dict(REDIS_STORAGE_OPTIONS),  # type: ignore[arg-type]
        strategy="moving-window",
        headers_enabled=True,
    )


limiter = build_limiter(settings.redis_url, storage_options_for(settings))


def ip_flood_limit(limit: str, *, scope: str) -> Callable[[Request], Awaitable[None]]:
    """A per-IP flood limit as a FastAPI dependency (Step 2.5 design 13.4, U7).

    Registered as the FIRST route dependency, it runs before authentication
    and before any database access; a refused request runs nothing else. It
    uses slowapi's own storage through ``limiter.limiter`` (moving window,
    keyed by ``scope`` and the client address as uvicorn's proxy-headers
    middleware resolved it) and is off whenever ``limiter.enabled`` is.

    Flood control only, never an authorization or abuse guarantee: users
    behind one NAT address share the budget, and the address is only as
    trustworthy as ``FORWARDED_ALLOW_IPS`` (design 13.4, risk R8).
    """
    item: RateLimitItem = parse(limit)

    async def _ip_flood_limit(request: Request) -> None:
        if not limiter.enabled:
            return
        address = get_remote_address(request)
        strategy = limiter.limiter
        try:
            if strategy.hit(item, scope, address):
                return
            stats = strategy.get_window_stats(item, scope, address)
        except RedisError:
            raise service_unavailable() from None
        retry_after = max(1, math.ceil(stats.reset_time - time.time()))
        RATE_LIMITED.inc(limiter=scope)
        raise AppError(
            "rate_limited",
            "Too many requests. Try again later.",
            status=429,
            headers={"Retry-After": str(retry_after)},
        )

    _ip_flood_limit.__name__ = f"ip_flood_limit_{scope}"
    return _ip_flood_limit


# One budget shared by the three member mutations (U7: 30 per minute per IP).
MEMBERS_FLOOD_LIMIT = parse("30/minute")
members_flood_limit = ip_flood_limit("30/minute", scope="members")

# Step 2.6 design 4: the invitation mutations share one per-IP budget.
invitations_flood_limit = ip_flood_limit("30/minute", scope="invitations")

# Step 2.7 design 4.3: the staff verification change, per IP.
admin_flood_limit = ip_flood_limit("30/minute", scope="admin")
