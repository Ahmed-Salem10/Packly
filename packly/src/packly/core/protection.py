"""Operational protection (Phase 3, Step 3.6, design 11).

* :func:`async_ip_limit` -- a per-IP sliding-window limit as a FastAPI
  dependency on the ASYNC Redis client (one Lua call, Redis's own clock,
  atomic: concurrent requests never exceed the limit, a refused request
  consumes nothing). Used for new limits (the provider webhook). The
  existing sign-in and flood limits keep their implementation (decision
  D3.10, docs/phase-3/step-3.6-decisions.md): each request is counted by
  exactly one limiter.
* :func:`require_quota` -- per-subject (organization or user) product quotas
  over :mod:`packly.core.user_limits`, refused with 429 ``quota_exceeded``.
* :class:`CircuitBreaker` -- per-provider breaker in Redis shared by every
  process: opens after N consecutive transient failures, lets one probe
  through after the cool-down (half-open), closes on success.

Every refusal is counted in ``rate_limited_total{limiter}``.
"""

import math
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import Request
from redis.exceptions import RedisError
from slowapi.util import get_remote_address

from packly.core import user_limits
from packly.core.db_errors import service_unavailable
from packly.core.errors import AppError
from packly.core.metrics import CIRCUIT_OPEN, RATE_LIMITED
from packly.core.redis import redis_client

log = structlog.get_logger("protection")

# KEYS[1] = the window's sorted set; ARGV = window ms, limit, unique member.
# Returns {1, 0} when counted or {0, retry_after_ms}.
_SLIDING = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - window)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window - now}
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return {1, 0}
"""


def _refused(code: str, message: str, retry_after: int, limiter_name: str) -> AppError:
    RATE_LIMITED.inc(limiter=limiter_name)
    return AppError(
        code, message, status=429, headers={"Retry-After": str(retry_after)}
    )


async def sliding_window_hit(key: str, limit: int, seconds: int) -> tuple[bool, int]:
    """Count one hit; ``(allowed, retry_after_seconds)``."""
    allowed, retry_ms = await redis_client.register_script(_SLIDING)(
        keys=[key], args=[seconds * 1000, limit, uuid.uuid4().hex]
    )
    return int(allowed) == 1, max(1, math.ceil(int(retry_ms) / 1000))


def async_ip_limit(
    limit: int, seconds: int, *, scope: str
) -> Callable[[Request], Awaitable[None]]:
    """Per-IP limit dependency; off when the IP limits are off (tests), and
    503 when Redis is unavailable (fail closed, like the existing limits)."""
    from packly.core.ratelimit import limiter

    async def _limit(request: Request) -> None:
        if not limiter.enabled:
            return
        key = f"rl:{scope}:{get_remote_address(request)}"
        try:
            allowed, retry = await sliding_window_hit(key, limit, seconds)
        except RedisError:
            raise service_unavailable() from None
        if not allowed:
            raise _refused(
                "rate_limited", "Too many requests. Try again later.", retry, scope
            )

    _limit.__name__ = f"async_ip_limit_{scope}"
    return _limit


async def require_quota(
    action: str, subject: uuid.UUID, windows: tuple[user_limits.Window, ...]
) -> None:
    """Count one unit of a product quota or refuse with 429 quota_exceeded
    (design 11: per-tenant quotas for expensive work)."""
    try:
        decision = await user_limits.consume(action, subject, windows)
    except RedisError:
        raise service_unavailable() from None
    if not decision.allowed:
        raise _refused(
            "quota_exceeded",
            "Quota exceeded. Try again later.",
            decision.retry_after,
            action,
        )


# ───────────────────────── circuit breaker ─────────────────────────
# KEYS[1] = state hash (failures, open_until ms), KEYS[2] = probe lock.
# ARGV[1] = op ('allow'|'failure'|'success'), ARGV[2] = threshold,
# ARGV[3] = cool-down ms. 'allow' returns {allowed, retry_ms, open}.
_BREAKER = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local op = ARGV[1]
local cool = tonumber(ARGV[3])
if op == 'success' then
  redis.call('DEL', KEYS[1], KEYS[2])
  return {1, 0, 0}
end
if op == 'failure' then
  local failures = redis.call('HINCRBY', KEYS[1], 'failures', 1)
  redis.call('PEXPIRE', KEYS[1], cool * 10)
  if failures >= tonumber(ARGV[2]) then
    redis.call('HSET', KEYS[1], 'open_until', now + cool)
    redis.call('DEL', KEYS[2])
    return {0, cool, 1}
  end
  return {1, 0, 0}
end
local open_until = tonumber(redis.call('HGET', KEYS[1], 'open_until') or '0')
if open_until == 0 then return {1, 0, 0} end
if now < open_until then return {0, open_until - now, 1} end
if redis.call('SET', KEYS[2], '1', 'NX', 'PX', cool) then
  return {1, 0, 1}
end
return {0, cool, 1}
"""


class CircuitOpen(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__("circuit_open")
        self.retry_after = retry_after


class CircuitBreaker:
    """Shared breaker for one external provider. If Redis itself is
    unavailable the breaker lets calls through (it protects the provider;
    it must not become a second outage) and logs the condition."""

    def __init__(
        self, provider: str, *, threshold: int = 5, cooldown_s: float = 60.0
    ) -> None:
        self.provider, self.threshold, self.cooldown_ms = (
            provider,
            threshold,
            int(cooldown_s * 1000),
        )
        self._keys = [f"cb:{provider}", f"cb:{provider}:probe"]

    async def _call(self, op: str) -> list[int]:
        result = await redis_client.register_script(_BREAKER)(
            keys=self._keys, args=[op, self.threshold, self.cooldown_ms]
        )
        return [int(v) for v in result]

    async def before_call(self) -> None:
        """Raise CircuitOpen while the breaker refuses calls."""
        try:
            allowed, retry_ms, is_open = await self._call("allow")
        except RedisError:
            log.warning("circuit_breaker_unavailable", provider=self.provider)
            return
        CIRCUIT_OPEN.set(is_open, provider=self.provider)
        if not allowed:
            RATE_LIMITED.inc(limiter=f"circuit:{self.provider}")
            raise CircuitOpen(max(1.0, retry_ms / 1000))

    async def record(self, *, transient_failure: bool) -> None:
        try:
            _, _, is_open = await self._call(
                "failure" if transient_failure else "success"
            )
        except RedisError:
            return
        CIRCUIT_OPEN.set(is_open, provider=self.provider)
        if is_open and transient_failure:
            log.warning("circuit_opened", provider=self.provider)
