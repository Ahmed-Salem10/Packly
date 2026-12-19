"""Email OTP sign-in and registration (Phase 1), through the HTTP API.

Uses the test Redis for real (codes, attempts, cooldowns, send quotas) and a
fake email sender injected with ``dependency_overrides``: no email is ever
sent and no network is used (Resend is only ever reached through
``httpx.MockTransport``). Every test deletes exactly the Redis keys it can
create.
"""

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import HTTPException
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select, update

from packly.core.redis import redis_client
from packly.core.security import decode_token, hash_refresh_token
from packly.main import app
from packly.modules.identity import router as router_module
from packly.modules.identity.email_sender import (
    EmailDeliveryError,
    ResendEmailSender,
    get_email_sender,
)
from packly.modules.identity.models import RefreshTokens, Sessions, Users
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.service import IdentityService
from packly.modules.identity.sessions import SessionService
from packly.modules.identity.utils import otp as otp_module
from packly.modules.identity.utils.otp import (
    OTP_COOLDOWN_SECONDS,
    email_subject,
    otp_keys,
)
from tests.identity.auth_helpers import SET_RE, cookie_value

# Phase 7.2: injected provider failures must not open the shared breaker
# for the next test.
pytestmark = pytest.mark.usefixtures("reset_email_breaker")

REQUEST = "/v1/auth/email/otp/request"
VERIFY = "/v1/auth/email/otp/verify"
REGISTER = "/v1/auth/register"
REFRESH = "/v1/auth/refresh"


class FakeEmailSender:
    """Records codes instead of sending them; can be told to fail."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.error: Exception | None = None

    async def send_otp(self, to: str, code: str, ttl_seconds: int) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append((to, code))

    def code_for(self, email: str) -> str:
        codes = [code for to, code in self.sent if to == email]
        assert codes, f"no code was sent to {email}"
        return codes[-1]


def _keys(email: str) -> list[str]:
    keys = otp_keys(email_subject(email))
    return [keys.code, keys.cooldown, keys.sends_hour, keys.sends_day]


def _code_key(email: str) -> str:
    return otp_keys(email_subject(email)).code


async def _end_cooldown(email: str) -> None:
    """What waiting OTP_COOLDOWN_SECONDS does."""
    await redis_client.delete(otp_keys(email_subject(email)).cooldown)


def _other_code(code: str) -> str:
    return "000000" if code != "000000" else "111111"


class EmailFactory:
    """Fresh addresses for one test. ``used`` lists every address whose Redis
    keys must be deleted afterwards (the ``sender`` fixture does it)."""

    def __init__(self) -> None:
        self.used: list[str] = []

    def __call__(self, local: str = "user") -> str:
        email = f"{local}-{uuid.uuid4().hex[:10]}@example.com"
        self.used.append(email)
        return email


@pytest.fixture
def emails() -> EmailFactory:
    return EmailFactory()


@pytest.fixture
async def sender(client, emails):
    fake = FakeEmailSender()
    app.dependency_overrides[get_email_sender] = lambda: fake
    yield fake
    # client's teardown clears dependency_overrides; Redis cleanup is ours.
    keys = [key for email in emails.used for key in _keys(email)]
    if keys:
        await redis_client.delete(*keys)


@pytest.fixture
async def redis_down(monkeypatch):
    """Point the OTP store at a port where nothing listens (no real service)."""
    dead = Redis(
        host="127.0.0.1",
        port=1,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        decode_responses=True,
    )
    monkeypatch.setattr(otp_module, "redis_client", dead)
    yield dead
    await dead.aclose()


async def request_code(client, sender, email: str) -> str:
    r = await client.post(REQUEST, json={"email": email})
    assert r.status_code == 202, r.text
    return sender.code_for(email)


async def sign_in(client, sender, email: str) -> dict:
    """Body plus the refresh token taken from the cookie (never from a body)."""
    code = await request_code(client, sender, email)
    r = await client.post(VERIFY, json={"email": email, "code": code})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {**r.json(), "refresh_token": cookie_value(r)}


# ───────────────────────── Request ─────────────────────────
async def test_request_response_is_identical_for_known_and_unknown_email(
    client, sender, emails, make_user
):
    known = await make_user()
    unknown = emails()
    emails.used.append(known.email)

    r_known = await client.post(REQUEST, json={"email": known.email})
    r_unknown = await client.post(REQUEST, json={"email": unknown})

    assert r_known.status_code == r_unknown.status_code == 202
    assert r_known.json() == r_unknown.json()
    # Both addresses receive a code: the work done does not depend on the account.
    assert [to for to, _ in sender.sent] == [known.email, unknown]


async def test_request_stores_only_an_hmac_with_the_configured_ttl(
    client, sender, emails
):
    email = emails()
    code = await request_code(client, sender, email)

    stored = await redis_client.hget(_code_key(email), "h")
    assert stored is not None and code not in stored
    assert 0 < await redis_client.ttl(_code_key(email)) <= 300
    assert all(email not in key for key in _keys(email))


async def test_request_cooldown_blocks_a_second_code(client, sender, emails):
    email = emails()
    await request_code(client, sender, email)

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= OTP_COOLDOWN_SECONDS
    assert len(sender.sent) == 1


async def test_concurrent_requests_send_exactly_one_code(client, sender, emails):
    email = emails()

    responses = await asyncio.gather(
        *(client.post(REQUEST, json={"email": email}) for _ in range(10))
    )

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [202] + [429] * 9
    assert len(sender.sent) == 1


async def test_sixth_request_in_an_hour_is_refused(client, sender, emails):
    email = emails()
    for _ in range(5):
        await request_code(client, sender, email)
        await _end_cooldown(email)

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 429
    assert "Too many codes" in r.json()["message"]
    assert 0 < int(r.headers["Retry-After"]) <= 3600
    assert len(sender.sent) == 5


async def test_eleventh_request_in_a_day_is_refused(client, sender, emails):
    email = emails()
    hour_key = otp_keys(email_subject(email)).sends_hour
    for i in range(10):
        await request_code(client, sender, email)
        await _end_cooldown(email)
        if i % 5 == 4:
            await redis_client.delete(hour_key)  # an hour passes

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 429
    assert 3600 < int(r.headers["Retry-After"]) <= 86400
    assert len(sender.sent) == 10


async def test_limits_are_identical_for_known_and_unknown_addresses(
    client, sender, emails, make_user
):
    known = await make_user()
    emails.used.append(known.email)
    unknown = emails()
    for email in (known.email, unknown):
        await request_code(client, sender, email)

    r_known = await client.post(REQUEST, json={"email": known.email})
    r_unknown = await client.post(REQUEST, json={"email": unknown})

    assert r_known.status_code == r_unknown.status_code == 429
    assert r_known.json()["message"] == r_unknown.json()["message"]


async def test_attacker_guesses_never_block_the_owner(
    client, sender, make_user, emails
):
    """M4: no address lock. Exhausting a code only kills that code."""
    user = await make_user()
    emails.used.append(user.email)
    first = await request_code(client, sender, user.email)
    for _ in range(5):
        r = await client.post(
            VERIFY, json={"email": user.email, "code": _other_code(first)}
        )
        assert r.status_code == 401

    await _end_cooldown(user.email)
    second = await request_code(client, sender, user.email)
    r = await client.post(VERIFY, json={"email": user.email, "code": second})

    assert r.status_code == 200


async def test_new_code_invalidates_the_previous_code(
    client, sender, make_user, emails
):
    user = await make_user()
    emails.used.append(user.email)
    first = await request_code(client, sender, user.email)
    await _end_cooldown(user.email)
    second = await request_code(client, sender, user.email)

    if first != second:
        r = await client.post(VERIFY, json={"email": user.email, "code": first})
        assert r.status_code == 401
    r = await client.post(VERIFY, json={"email": user.email, "code": second})
    assert r.status_code == 200


async def test_invalid_email_is_rejected(client, sender):
    r = await client.post(REQUEST, json={"email": "not-an-email"})
    assert r.status_code == 422
    assert sender.sent == []


async def test_non_ascii_email_is_rejected(client, sender):
    r = await client.post(REQUEST, json={"email": "müller@example.com"})
    assert r.status_code == 422
    assert sender.sent == []


# ───────────────────────── Provider failures ─────────────────────────
async def test_provider_failure_returns_503_stores_no_code_and_allows_a_retry(
    client, sender, emails
):
    email = emails()
    sender.error = EmailDeliveryError("email provider returned HTTP 500")

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 503
    assert r.json()["code"] == "email_unavailable"
    keys = otp_keys(email_subject(email))
    assert await redis_client.exists(keys.code, keys.cooldown) == 0
    # The failed attempt still counts towards the quota (cannot be abused).
    assert int(await redis_client.get(keys.sends_hour)) == 1

    sender.error = None
    assert (await client.post(REQUEST, json={"email": email})).status_code == 202


async def test_provider_failure_keeps_the_previous_code_valid(
    client, sender, make_user, emails
):
    """L4: a code is stored only after delivery, so a failure replaces nothing."""
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)
    await _end_cooldown(user.email)
    sender.error = EmailDeliveryError("email provider request failed (ReadTimeout)")

    assert (await client.post(REQUEST, json={"email": user.email})).status_code == 503

    r = await client.post(VERIFY, json={"email": user.email, "code": code})
    assert r.status_code == 200


async def test_provider_failure_response_is_identical_for_known_and_unknown(
    client, sender, emails, make_user
):
    known = await make_user()
    emails.used.append(known.email)
    sender.error = EmailDeliveryError("email provider returned HTTP 503")

    r_known = await client.post(REQUEST, json={"email": known.email})
    r_unknown = await client.post(REQUEST, json={"email": emails()})

    def without_request_id(body: dict) -> dict:
        return {k: v for k, v in body.items() if k != "request_id"}

    assert r_known.status_code == r_unknown.status_code == 503
    assert without_request_id(r_known.json()) == without_request_id(r_unknown.json())


async def test_unexpected_send_error_stores_nothing_and_releases_the_cooldown(
    client, sender, emails
):
    email = emails()
    sender.error = RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await client.post(REQUEST, json={"email": email})

    keys = otp_keys(email_subject(email))
    assert await redis_client.exists(keys.code, keys.cooldown) == 0


async def test_real_resend_sender_failure_maps_to_503(client, sender, emails):
    """The Resend client itself (mock transport) wired through the endpoint."""
    email = emails()
    resend = ResendEmailSender(
        "re_fake_key_never_sent",
        "Packly <no-reply@example.invalid>",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    app.dependency_overrides[get_email_sender] = lambda: resend

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 503
    assert r.json()["code"] == "email_unavailable"
    assert await redis_client.exists(_code_key(email)) == 0


async def test_codes_keys_and_addresses_never_reach_the_logs(
    client, sender, emails, caplog, capsys
):
    """L7: the real Resend sender (mock transport) logs, so this can fail."""
    caplog.set_level(logging.DEBUG)
    api_key = f"re_fake_{uuid.uuid4().hex}"
    delivered: list[str] = []
    fail = False

    def handler(request: httpx.Request) -> httpx.Response:
        delivered.append(json.loads(request.content)["text"])
        return httpx.Response(500 if fail else 200, json={"id": "fake"})

    resend = ResendEmailSender(
        api_key,
        "Packly <no-reply@example.invalid>",
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_email_sender] = lambda: resend
    email = emails()

    assert (await client.post(REQUEST, json={"email": email})).status_code == 202
    code = re.search(r"\b(\d{6})\b", delivered[-1]).group(1)  # type: ignore[union-attr]
    r = await client.post(VERIFY, json={"email": email, "code": code})
    assert r.status_code == 404  # unknown address, code checked

    fail = True
    await _end_cooldown(email)
    assert (await client.post(REQUEST, json={"email": email})).status_code == 503
    failed_code = re.search(r"\b(\d{6})\b", delivered[-1]).group(1)  # type: ignore[union-attr]

    captured = capsys.readouterr()
    everything = caplog.text + captured.out + captured.err
    assert "handed to Resend" in caplog.text  # the sender did log
    assert "not delivered" in caplog.text
    for secret in (code, failed_code, api_key, email):
        assert secret not in everything


# ───────────────────────── Redis failures ─────────────────────────
async def test_request_with_redis_down_is_503_and_sends_nothing(
    client, sender, redis_down
):
    r = await client.post(REQUEST, json={"email": "down@example.com"})

    assert r.status_code == 503
    assert r.json()["code"] == "otp_unavailable"
    assert sender.sent == []


async def test_verify_with_redis_down_is_503(client, sender, make_user, redis_down):
    user = await make_user()

    r = await client.post(VERIFY, json={"email": user.email, "code": "123456"})

    assert r.status_code == 503
    assert "access_token" not in r.text


async def test_register_with_redis_down_is_503_and_creates_nothing(
    client, sender, db_session, redis_down
):
    email = f"down-{uuid.uuid4().hex[:10]}@example.com"

    r = await client.post(
        REGISTER, json={"email": email, "code": "123456", "name": "Nobody"}
    )

    assert r.status_code == 503
    assert await IdentityService(db_session).get_user_by_email(email) is None


async def test_store_failure_after_delivery_is_503(client, sender, emails, monkeypatch):
    async def broken_issue(subject: str, otp: str) -> None:
        raise RedisConnectionError("store lost")

    monkeypatch.setattr(router_module, "issue_otp", broken_issue)
    email = emails()

    r = await client.post(REQUEST, json={"email": email})

    assert r.status_code == 503
    assert r.json()["code"] == "otp_unavailable"
    assert await redis_client.exists(_code_key(email)) == 0


# ───────────────────────── Verify (sign in) ─────────────────────────
async def test_verify_signs_in_an_existing_verified_user(
    client, sender, make_user, emails
):
    user = await make_user()
    emails.used.append(user.email)

    body = await sign_in(client, sender, user.email)

    assert decode_token(body["access_token"]).user_id == user.id
    me = await client.get(
        "/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["user"]["email"] == user.email


async def test_verify_sets_the_refresh_cookie_and_no_body_token(
    client, sender, make_user, emails
):
    """T12: exact cookie, no refresh token in the body, no-store."""
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)
    r = await client.post(VERIFY, json={"email": user.email, "code": code})
    assert r.status_code == 200
    headers = r.headers.get_list("set-cookie")
    assert len(headers) == 1 and SET_RE.match(headers[0]), headers
    assert set(r.json()) == {"access_token", "token_type", "expires_in"}
    assert cookie_value(r) not in r.text
    assert r.headers["cache-control"] == "no-store"


async def test_email_lookup_is_case_insensitive(client, sender, make_user, emails):
    user = await make_user()
    emails.used.append(user.email)

    code = await request_code(client, sender, user.email)
    r = await client.post(
        VERIFY, json={"email": f"  {user.email.upper()} ", "code": code}
    )

    assert r.status_code == 200, r.text
    assert decode_token(r.json()["access_token"]).user_id == user.id


async def test_a_code_works_only_once(client, sender, make_user, emails):
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)

    first = await client.post(VERIFY, json={"email": user.email, "code": code})
    again = await client.post(VERIFY, json={"email": user.email, "code": code})

    assert first.status_code == 200
    assert again.status_code == 401


async def test_expired_code_is_rejected(client, sender, make_user, emails):
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)
    await redis_client.delete(_code_key(user.email))  # what the TTL does

    r = await client.post(VERIFY, json={"email": user.email, "code": code})

    assert r.status_code == 401


async def test_valid_code_is_rejected_after_five_wrong_attempts(
    client, sender, make_user, emails
):
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)
    wrong = _other_code(code)

    statuses = [
        (
            await client.post(VERIFY, json={"email": user.email, "code": wrong})
        ).status_code
        for _ in range(5)
    ]
    r = await client.post(VERIFY, json={"email": user.email, "code": code})

    assert statuses == [401] * 5
    assert r.status_code == 401
    assert await redis_client.exists(_code_key(user.email)) == 0


async def test_unverified_account_cannot_sign_in(client, sender, make_user, emails):
    unverified = await make_user(email_verified=False)
    emails.used.append(unverified.email)
    code = await request_code(client, sender, unverified.email)

    r = await client.post(VERIFY, json={"email": unverified.email, "code": code})

    assert r.status_code == 403
    body = r.json()
    assert body["code"] == "email_not_verified"
    assert "support" not in body["message"].lower()
    assert "re-verif" not in body["message"].lower()
    assert "access_token" not in r.text


async def test_unknown_email_with_wrong_code_looks_like_a_known_one(
    client, sender, make_user, emails
):
    known = await make_user()
    emails.used.append(known.email)
    unknown = emails()
    codes = {
        email: await request_code(client, sender, email)
        for email in (known.email, unknown)
    }

    r_known = await client.post(
        VERIFY, json={"email": known.email, "code": _other_code(codes[known.email])}
    )
    r_unknown = await client.post(
        VERIFY, json={"email": unknown, "code": _other_code(codes[unknown])}
    )

    def without_request_id(body: dict) -> dict:
        return {k: v for k, v in body.items() if k != "request_id"}

    assert r_known.status_code == r_unknown.status_code == 401
    assert without_request_id(r_known.json()) == without_request_id(r_unknown.json())


async def test_verify_rejects_an_organization_id(client, sender, make_user, emails):
    """Organization selection at sign-in is removed (design 5.6): the old
    field is now an unknown field, 422 (replaces the two Phase 1 tests that
    selected or refused an organization at verify)."""
    user = await make_user()
    emails.used.append(user.email)
    code = await request_code(client, sender, user.email)

    r = await client.post(
        VERIFY,
        json={"email": user.email, "code": code, "organization_id": str(uuid.uuid4())},
    )

    assert r.status_code == 422
    assert r.headers.get_list("set-cookie") == []


# ───────────────────────── Sessions (M1) ─────────────────────────
async def _refresh(client, token: str):
    client.cookies.clear()
    r = await client.post(REFRESH, headers={"Cookie": f"__Host-packly_rt={token}"})
    client.cookies.clear()
    return r


async def test_refresh_rotation_and_reuse_detection_after_email_sign_in(
    client, sender, db_session, make_user, emails
):
    user = await make_user()
    emails.used.append(user.email)
    tokens = await sign_in(client, sender, user.email)

    rotated = await _refresh(client, tokens["refresh_token"])
    assert rotated.status_code == 200
    newer = cookie_value(rotated)
    assert newer is not None and newer != tokens["refresh_token"]
    assert "refresh_token" not in rotated.json()

    # Once the recovery window has passed, presenting the old token is
    # confirmed reuse: the session (and so the newer token) is revoked.
    await db_session.execute(
        update(RefreshTokens)
        .where(RefreshTokens.recovery_ciphertext.is_not(None))
        .where(RefreshTokens.token_hash == hash_refresh_token(newer))
        .values(recovery_expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    reused = await _refresh(client, tokens["refresh_token"])
    assert reused.status_code == 401
    after = await _refresh(client, newer)
    assert after.status_code == 401


async def _session_for(db_session, user) -> str:
    """A session whose owner lost verification after signing in."""
    issued = await SessionService(db_session).login(user.id)
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email_verified_at=None)
    )
    await db_session.commit()
    return issued.refresh_token


async def _revoked(db_session, user_id) -> list[bool]:
    """Read straight from the database (columns, not cached ORM objects)."""
    rows = await db_session.execute(
        select(Sessions.revoked_at).where(Sessions.user_id == user_id)
    )
    return [revoked_at is not None for (revoked_at,) in rows]


async def test_refresh_of_an_unverified_account_is_401_and_revokes_the_session(
    client, db_session, make_user
):
    unverified = await make_user()
    unverified_id = unverified.id
    refresh_token = await _session_for(db_session, unverified)

    r = await _refresh(client, refresh_token)

    assert r.status_code == 401
    assert "access_token" not in r.text
    assert await _revoked(db_session, unverified_id) == [True]
    again = await _refresh(client, refresh_token)
    assert again.status_code == 401


async def test_email_change_unverifies_and_blocks_refresh(
    client, sender, db_session, make_user, emails
):
    user = await make_user()
    emails.used.append(user.email)
    user_id = user.id
    tokens = await sign_in(client, sender, user.email)

    await IdentityService(db_session).change_email(
        user_id, f"New-{uuid.uuid4().hex[:8]}@Example.com"
    )
    updated = await UserRepository(db_session).get_user_by_id(user_id)
    await db_session.refresh(updated)
    assert updated is not None
    assert updated.email_verified_at is None
    assert updated.email == updated.email.lower()

    r = await _refresh(client, tokens["refresh_token"])
    assert r.status_code == 401
    me = await client.get(
        "/v1/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.status_code == 401


# ───────────────────────── Registration ─────────────────────────
async def test_unknown_email_needs_registration_and_keeps_the_code(
    client, sender, emails, db_session
):
    email = emails()
    code = await request_code(client, sender, email)

    r = await client.post(VERIFY, json={"email": email, "code": code})
    assert r.status_code == 404
    assert r.json()["code"] == "registration_required"

    created = await client.post(
        REGISTER, json={"email": email, "code": code, "name": "New Person"}
    )
    assert created.status_code == 201, created.text
    user = await IdentityService(db_session).get_user_by_email(email)
    assert user is not None
    assert user.email_verified_at is not None  # proven by the code
    assert user.phone is None
    assert decode_token(created.json()["access_token"]).user_id == user.id

    again = await client.post(VERIFY, json={"email": email, "code": code})
    assert again.status_code == 401


async def test_register_with_a_wrong_code_is_401_and_creates_nothing(
    client, sender, emails, db_session
):
    email = emails()
    code = await request_code(client, sender, email)

    r = await client.post(
        REGISTER, json={"email": email, "code": _other_code(code), "name": "Nobody"}
    )

    assert r.status_code == 401
    assert await IdentityService(db_session).get_user_by_email(email) is None
    # The right code still works afterwards (one attempt was spent).
    ok = await client.post(REGISTER, json={"email": email, "code": code, "name": "Me"})
    assert ok.status_code == 201


async def test_register_without_any_code_requested_is_401(client, sender, emails):
    r = await client.post(
        REGISTER, json={"email": emails(), "code": "123456", "name": "No Code"}
    )
    assert r.status_code == 401


async def test_code_for_one_address_does_not_register_another(
    client, sender, emails, db_session
):
    mine, other = emails(), emails()
    code = await request_code(client, sender, mine)

    r = await client.post(REGISTER, json={"email": other, "code": code, "name": "X"})

    assert r.status_code == 401
    assert await IdentityService(db_session).get_user_by_email(other) is None


async def test_register_with_an_existing_email_in_another_case_is_409(
    client, sender, make_user, emails
):
    existing = await make_user()
    emails.used.append(existing.email)
    code = await request_code(client, sender, existing.email)

    r = await client.post(
        REGISTER,
        json={"email": existing.email.upper(), "code": code, "name": "Copy"},
    )

    assert r.status_code == 409


async def test_register_accepts_an_optional_phone(client, sender, emails):
    email = emails()
    code = await request_code(client, sender, email)
    phone_digits = f"10{uuid.uuid4().int % 10**8:08d}"

    r = await client.post(
        REGISTER,
        json={
            "email": email,
            "code": code,
            "name": "With Phone",
            "phone": f"0{phone_digits}",
        },
    )

    assert r.status_code == 201, r.text
    me = await client.get(
        "/v1/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )
    assert me.json()["user"]["phone"] == f"+20{phone_digits}"


# ───────────────────────── Rate limits ─────────────────────────
class LimiterCheckRecorder:
    """Stands in for slowapi's quota check (which would hit the limiter storage)."""

    def __init__(self):
        self.calls = 0

    def __call__(self, request, endpoint_func, in_middleware):
        self.calls += 1
        raise HTTPException(status_code=429, detail="recorded limiter check")


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (REQUEST, {"email": "a@example.com"}),
        (VERIFY, {"email": "a@example.com", "code": "123456"}),
        (REGISTER, {"email": "a@example.com", "code": "123456", "name": "A"}),
    ],
)
async def test_per_ip_rate_limit_runs_on_every_auth_endpoint(
    client, sender, monkeypatch, path, payload
):
    from packly.core.ratelimit import limiter

    recorder = LimiterCheckRecorder()
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(limiter, "_check_request_limit", recorder)

    r = await client.post(path, json=payload)

    assert r.status_code == 429
    assert recorder.calls == 1
    assert sender.sent == []  # stopped before any work


def test_phone_otp_endpoints_are_gone():
    paths = set(app.openapi()["paths"])
    assert "/v1/auth/otp/request" not in paths
    assert "/v1/auth/otp/verify" not in paths
    assert {REQUEST, VERIFY, REGISTER} <= paths
