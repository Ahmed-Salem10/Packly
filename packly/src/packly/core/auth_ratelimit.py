"""Refresh rate limits (D26): per refresh-token hash and per client IP.

Two fixed-window counters, both updated by ONE atomic Lua script per request,
so concurrent requests can never exceed either limit, and each limit is
compared against its own counter only (independent budgets). Keys contain the
SHA-256 of the token, never the token. Disabled together with the slowapi
limiter (``limiter.enabled``), which the test client turns off.
"""

from dataclasses import dataclass

from packly.core.ratelimit import limiter
from packly.core.redis import redis_client

REFRESH_PER_TOKEN = 10
REFRESH_PER_IP = 120
WINDOW_SECONDS = 60

TOKEN_KEY = "rl:refresh:token:{}"
IP_KEY = "rl:refresh:ip:{}"

# KEYS[1..n], ARGV = window, limit_1..limit_n. Returns the 1-based index of the
# first exceeded key and its remaining TTL, or {0, 0}.
_SCRIPT = """
local window = tonumber(ARGV[1])
local exceeded, retry = 0, 0
for i, key in ipairs(KEYS) do
  local count = redis.call('INCR', key)
  if count == 1 then redis.call('EXPIRE', key, window) end
  if exceeded == 0 and count > tonumber(ARGV[i + 1]) then
    exceeded = i
    retry = redis.call('TTL', key)
  end
end
return {exceeded, retry}
"""


@dataclass(frozen=True)
class LimitResult:
    allowed: bool
    retry_after: int = 0


async def check_refresh_limits(token_hash: str | None, client_ip: str) -> LimitResult:
    if not limiter.enabled:
        return LimitResult(True)
    keys = [IP_KEY.format(client_ip)]
    limits = [REFRESH_PER_IP]
    if token_hash:
        keys.insert(0, TOKEN_KEY.format(token_hash))
        limits.insert(0, REFRESH_PER_TOKEN)
    exceeded, retry = await redis_client.register_script(_SCRIPT)(
        keys=keys, args=[WINDOW_SECONDS, *limits]
    )
    if int(exceeded) == 0:
        return LimitResult(True)
    return LimitResult(False, max(int(retry), 1))
