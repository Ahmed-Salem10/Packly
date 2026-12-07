"""Per-user action limits in Redis (Phase 2 plan 1.6, O4).

One Lua script checks every window of an action and, only if all have room,
counts the attempt in all of them: atomic, so concurrent requests never exceed
any limit, and a refused attempt consumes nothing. Fixed windows; a key's TTL
is set when its window starts. Keys hold the user id only.

Unlike the IP limits (slowapi, ``auth_ratelimit``), these are not switched off
with ``limiter.enabled``: they are product rules, not flood control.
"""

import uuid
from dataclasses import dataclass

from packly.core.redis import redis_client


@dataclass(frozen=True)
class Window:
    name: str
    limit: int
    seconds: int


@dataclass(frozen=True)
class LimitDecision:
    allowed: bool
    retry_after: int = 0


ORGANIZATION_CREATE_ACTION = "org_create"
ORGANIZATION_CREATE = (
    Window("hour", 5, 3600),
    Window("day", 20, 86400),
)

# Invitation creation (O4): 30 per hour per ORGANIZATION; the subject of
# these keys is the organization id (Step 2.6 design 4).
INVITATION_CREATE_ACTION = "invite_create"
INVITATION_CREATE = (Window("hour", 30, 3600),)

KEY = "ul:{action}:{user}:{window}"

# KEYS = one counter per window; ARGV = limit_1, seconds_1, limit_2, ...
# Returns {1, 0} when counted, or {0, retry_after} when any window is full.
_SCRIPT = """
local retry = 0
for i, key in ipairs(KEYS) do
  local count = tonumber(redis.call('GET', key) or '0')
  if count >= tonumber(ARGV[2 * i - 1]) then
    local ttl = redis.call('TTL', key)
    if ttl < 1 then ttl = tonumber(ARGV[2 * i]) end
    if ttl > retry then retry = ttl end
  end
end
if retry > 0 then return {0, retry} end
for i, key in ipairs(KEYS) do
  if redis.call('INCR', key) == 1 then
    redis.call('EXPIRE', key, tonumber(ARGV[2 * i]))
  end
end
return {1, 0}
"""


def keys_for(action: str, user_id: uuid.UUID, windows: tuple[Window, ...]) -> list[str]:
    return [KEY.format(action=action, user=user_id, window=w.name) for w in windows]


async def consume(
    action: str, user_id: uuid.UUID, windows: tuple[Window, ...]
) -> LimitDecision:
    """Count one attempt if every window has room; otherwise refuse it."""
    args: list[int] = []
    for w in windows:
        args += [w.limit, w.seconds]
    allowed, retry = await redis_client.register_script(_SCRIPT)(
        keys=keys_for(action, user_id, windows), args=args
    )
    if int(allowed) != 1:
        from packly.core.metrics import RATE_LIMITED

        RATE_LIMITED.inc(limiter=action)
    if int(allowed) == 1:
        return LimitDecision(True)
    return LimitDecision(False, max(int(retry), 1))
