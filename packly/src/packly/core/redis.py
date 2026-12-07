"""The shared Redis client.

Development and test: ``Redis.from_url`` as before.

Production (Step 2.8, H2): the pool is built explicitly from the validated
``rediss://`` URL, never with ``from_url``, because redis-py 8.1 lets URL
query parameters override keyword arguments. Settings already refuse a
production URL with a query string, a missing password or another scheme;
here the connection class always verifies the certificate and host name with
``core.tls.verified_client_context``.
"""

from typing import Any

from redis.asyncio import ConnectionPool, Redis

from packly.core.config import Settings, get_settings
from packly.core.tls import VerifiedSSLConnection, redis_connection_kwargs

_CLIENT_OPTIONS: dict[str, Any] = {
    "decode_responses": True,
    "socket_timeout": 2,
    "socket_connect_timeout": 2,
}


def build_redis_client(settings: Settings) -> Redis:
    if not settings.is_production:
        return Redis.from_url(settings.redis_url, **_CLIENT_OPTIONS)
    pool = ConnectionPool(
        connection_class=VerifiedSSLConnection,
        **redis_connection_kwargs(settings),
        **_CLIENT_OPTIONS,
    )
    return Redis(connection_pool=pool)


redis_client = build_redis_client(get_settings())
