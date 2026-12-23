"""Password hashing and the sign-in attempt limit.

* Hashes are Argon2id in the PHC string format (OWASP's 19 MiB, 2 passes, 1
  lane), with a random 16-byte salt each. The parameters travel in the hash,
  so they can be raised later without invalidating stored passwords.
* Hashing is CPU and memory work: it runs in a thread, at most
  ``_MAX_PARALLEL`` at a time per process, so a burst of sign-ins cannot
  exhaust the container's memory.
* ``verify_password(None, ...)`` spends the same work on a dummy hash, so the
  answer's timing does not say whether an account or a password exists.
* Attempts are limited per address, whatever the client IP. The limit never
  blocks the emailed code or Google, so an attacker who fills it cannot lock
  the owner out.
"""

import asyncio
import os
import secrets
from functools import lru_cache

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from packly.core.redis import redis_client

MIN_LENGTH = 8
MAX_LENGTH = 128
_MEMORY_KIB = 19 * 1024
_ITERATIONS = 2
_LANES = 1
_MAX_PARALLEL = 4
_slots = asyncio.Semaphore(_MAX_PARALLEL)

# Passwords every guessing list starts with, compared in lower case.
_COMMON = frozenset(
    {
        "password",
        "password1",
        "password123",
        "passw0rd",
        "p@ssw0rd",
        "qwerty123",
        "qwertyuiop",
        "1q2w3e4r",
        "1qaz2wsx",
        "abcd1234",
        "abc12345",
        "a1234567",
        "aa123456",
        "admin123",
        "iloveyou",
        "welcome1",
        "11223344",
        "packly123",
        "packly1234",
    }
)

ATTEMPTS = 10
ATTEMPT_WINDOW_SECONDS = 15 * 60
_KEY = "auth:pw:{}"

# Counts the attempt and answers {allowed, retry_after} in one atomic step.
_COUNT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
if count > tonumber(ARGV[1]) then
  return {0, math.max(redis.call('TTL', KEYS[1]), 1)}
end
return {1, 0}
"""


def password_problem(password: str, email: str | None = None) -> str | None:
    """Why the password is refused, or None. Never contains the password."""
    if len(password) < MIN_LENGTH:
        return f"The password must be at least {MIN_LENGTH} characters."
    if len(password) > MAX_LENGTH:
        return f"The password must be at most {MAX_LENGTH} characters."
    lowered = password.lower()
    sequence = "01234567890123456789"
    if (
        lowered in _COMMON
        or len(set(password)) < 3
        or password in sequence
        or password in sequence[::-1]
    ):
        return "This password is too easy to guess."
    if email and lowered in (email.lower(), email.lower().partition("@")[0]):
        return "The password must not be the email address."
    return None


def _hash(password: str) -> str:
    kdf = Argon2id(
        salt=os.urandom(16),
        length=32,
        iterations=_ITERATIONS,
        lanes=_LANES,
        memory_cost=_MEMORY_KIB,
    )
    return kdf.derive_phc_encoded(password.encode("utf-8"))


def _verify(stored: str, password: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode("utf-8"), stored)
    except InvalidKey:
        return False
    return True


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hash(secrets.token_urlsafe(16))


async def hash_password(password: str) -> str:
    async with _slots:
        return await asyncio.to_thread(_hash, password)


async def verify_password(stored: str | None, password: str) -> bool:
    async with _slots:
        if stored is None:
            await asyncio.to_thread(lambda: _verify(_dummy_hash(), password))
            return False
        return await asyncio.to_thread(_verify, stored, password)


async def count_attempt(subject: str) -> int:
    """Count one password attempt; the seconds to wait, or 0 when allowed."""
    allowed, retry = await redis_client.register_script(_COUNT)(
        keys=[_KEY.format(subject)], args=[ATTEMPTS, ATTEMPT_WINDOW_SECONDS]
    )
    return 0 if int(allowed) == 1 else int(retry)


async def clear_attempts(subject: str) -> None:
    await redis_client.delete(_KEY.format(subject))
