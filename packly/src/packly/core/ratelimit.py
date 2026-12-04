"""Rate limiting (slowapi over limits' Redis storage).

The storage is a SYNCHRONOUS redis-py client, and slowapi calls it directly
from async endpoints, so every rate-limit check runs on the event loop. The
socket timeouts below bound how long one check can block the loop when Redis is
slow or unreachable; they do not make the limiter non-blocking. With Redis
unavailable a check raises instead of hanging (slowapi does not swallow errors).
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from packly.core.config import get_settings

# Passed through slowapi's documented ``storage_options`` to limits' RedisStorage,
# which passes them to ``redis.from_url``. Seconds.
REDIS_STORAGE_OPTIONS: dict[str, float] = {
    "socket_connect_timeout": 1.0,
    "socket_timeout": 1.0,
}

settings = get_settings()


def build_limiter(storage_uri: str) -> Limiter:
    return Limiter(
        key_func=get_remote_address,
        storage_uri=storage_uri,
        # slowapi annotates this as Dict[str, str]; redis-py needs numbers.
        storage_options=dict(REDIS_STORAGE_OPTIONS),  # type: ignore[arg-type]
        strategy="moving-window",
        headers_enabled=True,
    )


limiter = build_limiter(settings.redis_url)
