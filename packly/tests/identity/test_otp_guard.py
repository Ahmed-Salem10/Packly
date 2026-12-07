"""Step 2.8 (H7, D8): guards for the sign-in code comparison rationale.

The comparison ``stored == ARGV[1]`` inside ``_VERIFY`` is kept (no code
change). The rationale (docs/security/audit-2026-12-07.md, I1, and the comment
beside ``_VERIFY``) depends on exactly these properties; each test protects
one of them. Already covered in tests/identity/test_otp.py and not repeated:
a correct code works once under concurrency, and the right code is refused
after MAX_ATTEMPTS concurrent wrong guesses.
"""

import hashlib
import re
import uuid

import pytest

from packly.core.config import get_settings
from packly.core.redis import redis_client
from packly.modules.identity.utils import otp as otp_module
from packly.modules.identity.utils.otp import (
    email_subject,
    issue_otp,
    otp_keys,
    verify_otp,
)

HEX64 = re.compile(r"[0-9a-f]{64}")
CODE = "730519"

# SHA-256 of the _VERIFY source the rationale was written for. Changing the
# script fails this test: re-check the H7 rationale, then update the value.
VERIFY_SCRIPT_SHA256 = (
    "ee2f1ba487236118d02720f792e1107ce43394f8ab49294fe8a79cdb578ff5de"
)


@pytest.fixture
async def subject():
    value = email_subject(f"guard-{uuid.uuid4().hex}@example.com")
    yield value
    keys = otp_keys(value)
    await redis_client.delete(keys.code, keys.cooldown, keys.sends_hour, keys.sends_day)


def test_the_reviewed_verify_script_is_unchanged():
    digest = hashlib.sha256(otp_module._VERIFY.encode()).hexdigest()
    assert digest == VERIFY_SCRIPT_SHA256


async def test_only_hmacs_reach_the_verify_script(subject, monkeypatch):
    calls: list[list] = []
    real_register = redis_client.register_script

    def spying_register(source):
        script = real_register(source)
        if source != otp_module._VERIFY:
            return script

        async def call(*, keys, args):
            calls.append(list(args))
            return await script(keys=keys, args=args)

        return call

    monkeypatch.setattr(otp_module.redis_client, "register_script", spying_register)
    await issue_otp(subject, CODE)
    assert await verify_otp(subject, "000000", consume=False) is False
    assert await verify_otp(subject, CODE) is True
    assert len(calls) == 2
    for candidate, _max, _consume in calls:
        assert HEX64.fullmatch(candidate)
        assert CODE not in candidate and "000000" not in candidate


async def test_the_raw_code_is_never_stored(subject):
    await issue_otp(subject, CODE)
    stored = await redis_client.hgetall(otp_keys(subject).code)
    assert set(stored) == {"h", "a"}
    assert HEX64.fullmatch(stored["h"]) and stored["a"] == "0"
    for key in otp_keys(subject).__dict__.values():
        assert CODE not in key
    assert all(CODE not in value for value in stored.values())


async def test_the_budget_is_checked_before_comparing(subject):
    await issue_otp(subject, CODE)
    key = otp_keys(subject).code
    await redis_client.hset(key, "a", get_settings().max_attempts)
    assert await verify_otp(subject, CODE) is False  # correct, but over budget
    assert await redis_client.exists(key) == 0  # and the code is gone


async def test_a_wrong_guess_is_counted_in_the_same_step(subject):
    await issue_otp(subject, CODE)
    key = otp_keys(subject).code
    maximum = get_settings().max_attempts
    for attempt in range(1, maximum):
        assert await verify_otp(subject, "000000") is False
        assert await redis_client.hget(key, "a") == str(attempt)
    assert await verify_otp(subject, "000000") is False
    assert await redis_client.exists(key) == 0  # deleted at max, never above
