"""One-time sign-in codes, stored in Redis.

Security model (Phase 1):

* codes: 6 digits from ``secrets``; only an HMAC (``OTP_SECRET_KEY``) is
  stored, for ``OTP_TTL`` seconds (default 300);
* each code has its own budget of ``MAX_ATTEMPTS`` wrong guesses (default 5).
  When the budget is spent the code is deleted, so even the right code is
  rejected afterwards. Nothing else is locked: an attacker's wrong guesses
  never block the address owner, who can request a new code;
* issuing a new code replaces the previous one (invalidating it) and starts a
  new attempt budget;
* a correct code works once;
* sending is limited per address: one code every ``OTP_COOLDOWN_SECONDS``, at
  most ``OTP_SENDS_PER_HOUR`` per hour and ``OTP_SENDS_PER_DAY`` per day
  (fixed windows starting at the first request). This also bounds guessing:
  at most 5 x 10 = 50 guesses per address per day.

Every check-and-update runs inside one Redis Lua script, so concurrent
requests cannot evaluate more guesses or send more codes than the limits.

Redis keys never contain the address: the subject is an HMAC of the
normalized email, so keys reveal neither who signed in nor whether an
account exists.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Literal

from packly.core.config import get_settings
from packly.core.redis import redis_client

OTP_COOLDOWN_SECONDS = 60
OTP_SENDS_PER_HOUR = 5
OTP_SENDS_PER_DAY = 10
_HOUR = 3600
_DAY = 86400


@dataclass(frozen=True)
class OTPKeys:
    code: str  # hash: h = HMAC of the code, a = wrong attempts
    cooldown: str
    sends_hour: str
    sends_day: str


class SendRefused(Exception):
    """A new code may not be sent now (cooldown or per-address quota)."""

    def __init__(
        self, reason: Literal["cooldown", "hourly", "daily"], retry_after: int
    ):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


def _hmac(message: str) -> str:
    key = get_settings().otp_secret_key.get_secret_value().encode()
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


def email_subject(normalized_email: str) -> str:
    """Opaque, stable Redis identifier for one normalized email address."""
    return "email:" + _hmac(f"subject:{normalized_email}")[:32]


def otp_keys(subject: str) -> OTPKeys:
    return OTPKeys(
        code=f"otp:code:{subject}",
        cooldown=f"otp:cooldown:{subject}",
        sends_hour=f"otp:sends:hour:{subject}",
        sends_day=f"otp:sends:day:{subject}",
    )


def generate_otp() -> str:
    """Generate a cryptographically secure 6-digit OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _hash_otp(subject: str, otp: str) -> str:
    """The raw OTP is never stored in Redis."""
    return _hmac(f"{subject}:{otp}")


# KEYS: cooldown, sends_hour, sends_day
# ARGV: cooldown_s, hour_limit, hour_window, day_limit, day_window
# Returns {status, retry_after}: 0 allowed, 1 cooldown, 2 hourly, 3 daily.
_RESERVE_SEND = """
local cooldown = tonumber(ARGV[1])
local function retry(key)
  local ttl = redis.call('TTL', key)
  if ttl < 1 then return 1 end
  return ttl
end
if cooldown > 0 and redis.call('EXISTS', KEYS[1]) == 1 then
  return {1, retry(KEYS[1])}
end
if tonumber(redis.call('GET', KEYS[2]) or '0') >= tonumber(ARGV[2]) then
  return {2, retry(KEYS[2])}
end
if tonumber(redis.call('GET', KEYS[3]) or '0') >= tonumber(ARGV[4]) then
  return {3, retry(KEYS[3])}
end
if cooldown > 0 then
  redis.call('SET', KEYS[1], '1', 'EX', cooldown)
end
if redis.call('INCR', KEYS[2]) == 1 then
  redis.call('EXPIRE', KEYS[2], ARGV[3])
end
if redis.call('INCR', KEYS[3]) == 1 then
  redis.call('EXPIRE', KEYS[3], ARGV[5])
end
return {0, 0}
"""

# KEYS: code.  ARGV: hash, ttl.  Replaces any previous code and its budget.
_ISSUE = """
redis.call('DEL', KEYS[1])
redis.call('HSET', KEYS[1], 'h', ARGV[1], 'a', 0)
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""

# KEYS: code.  ARGV: candidate hash, max_attempts, consume (1/0).
# Returns 1 when the code is correct (and deleted if consume), else 0.
# The attempt budget is checked BEFORE comparing, and a wrong guess is
# counted in the same atomic step, so no more than max_attempts guesses are
# ever compared against one code.
#
# The comparison (Step 2.8, H7, D8; audit I1). Verified in Redis 7.4.12
# source: KEYS/ARGV and the HGET reply become Lua strings via
# lua_pushlstring; in its bundled Lua 5.1, `==` on two strings compares object
# pointers (luaV_equalval), and bytes are compared (memcmp) only while a new
# string is interned, against an equal-length string in the same hash bucket.
# So any byte comparison involves only two HMAC-SHA256 hex values, never the
# code; whether memcmp's timing depends on the data was not measured. The
# attacker submits codes, not HMACs, and does not hold OTP_SECRET_KEY (an
# assumption about HMAC, not a proof). Comparing in Python would split this
# script and break the atomic check-count-consume step. Guarded by
# tests/identity/test_otp_guard.py; changing this script fails that test.
_VERIFY = """
local stored = redis.call('HGET', KEYS[1], 'h')
if not stored then
  return 0
end
local max = tonumber(ARGV[2])
if tonumber(redis.call('HGET', KEYS[1], 'a') or '0') >= max then
  redis.call('DEL', KEYS[1])
  return 0
end
if stored == ARGV[1] then
  if ARGV[3] == '1' then
    redis.call('DEL', KEYS[1])
  end
  return 1
end
if redis.call('HINCRBY', KEYS[1], 'a', 1) >= max then
  redis.call('DEL', KEYS[1])
end
return 0
"""

_REFUSAL_REASONS: dict[int, Literal["cooldown", "hourly", "daily"]] = {
    1: "cooldown",
    2: "hourly",
    3: "daily",
}


async def reserve_send(
    subject: str, *, cooldown_seconds: int = OTP_COOLDOWN_SECONDS
) -> None:
    """Atomically check and count one send. Raises ``SendRefused``.

    Call before sending. ``cooldown_seconds=0`` disables only the cooldown
    (used by tests to exercise the hourly/daily quotas).
    """
    keys = otp_keys(subject)
    status, retry_after = await redis_client.register_script(_RESERVE_SEND)(
        keys=[keys.cooldown, keys.sends_hour, keys.sends_day],
        args=[cooldown_seconds, OTP_SENDS_PER_HOUR, _HOUR, OTP_SENDS_PER_DAY, _DAY],
    )
    if int(status) != 0:
        raise SendRefused(_REFUSAL_REASONS[int(status)], int(retry_after))


async def release_cooldown(subject: str) -> None:
    """After a failed delivery: allow an immediate retry.

    The hourly/daily quota stays counted, so failures cannot be used to send
    more codes than the limits allow.
    """
    await redis_client.delete(otp_keys(subject).cooldown)


async def issue_otp(subject: str, otp: str) -> None:
    """Store a delivered code, invalidating the previous one."""
    await redis_client.register_script(_ISSUE)(
        keys=[otp_keys(subject).code],
        args=[_hash_otp(subject, otp), get_settings().otp_ttl],
    )


async def verify_otp(subject: str, otp: str, *, consume: bool = True) -> bool:
    """True only for the current, correct code within its attempt budget.

    ``consume=False`` checks a correct code without using it up (it stays
    valid until it expires, is consumed or is replaced). Wrong guesses always
    count, whatever ``consume`` is.
    """
    result = await redis_client.register_script(_VERIFY)(
        keys=[otp_keys(subject).code],
        args=[
            _hash_otp(subject, otp),
            get_settings().max_attempts,
            "1" if consume else "0",
        ],
    )
    return int(result) == 1
