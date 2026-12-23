"""Password sign-in, reset and one-page registration."""

import uuid

import pytest
from sqlalchemy import select

from packly.core.redis import redis_client
from packly.core.security import decode_token
from packly.modules.identity import passwords
from packly.modules.identity.models import (
    Memberships,
    Organizations,
    Sessions,
    Users,
)
from packly.modules.identity.sessions import PasswordChangedError, SessionService
from packly.modules.identity.utils.otp import email_subject
from tests.identity.test_router import (  # noqa: F401 - fixtures
    REGISTER,
    VERIFY,
    _other_code,
    emails,
    request_code,
    sender,
)

LOGIN = "/v1/auth/login"
RESET = "/v1/auth/password/reset"
GOOD = "Carton-2027-box"


@pytest.fixture
async def attempts(emails):  # noqa: F811
    yield
    for email in emails.used:
        await passwords.clear_attempts(email_subject(email))


async def _register(client, sender, email, **extra):  # noqa: F811
    code = await request_code(client, sender, email)
    body = {"email": email, "code": code, "name": "Mona", "password": GOOD, **extra}
    return await client.post(REGISTER, json=body), code


async def test_register_with_password_and_factory_then_sign_in(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    attempts,
    db_session,
):
    email = emails()
    r, _ = await _register(
        client, sender, email, organization={"name": "Box Co", "type": "factory"}
    )
    assert r.status_code == 201, r.text
    user_id = decode_token(r.json()["access_token"]).user_id
    row = (
        await db_session.execute(
            select(Organizations.name, Organizations.type, Memberships.role)
            .join(Memberships, Memberships.organization_id == Organizations.id)
            .where(Memberships.user_id == user_id)
        )
    ).one()
    assert (row.name, row.type.value, row.role.value) == ("Box Co", "factory", "owner")
    stored = await db_session.scalar(
        select(Users.password_hash).where(Users.id == user_id)
    )
    assert stored.startswith("$argon2id$") and GOOD not in stored

    client.cookies.clear()
    ok = await client.post(LOGIN, json={"email": email.upper(), "password": GOOD})
    assert ok.status_code == 200, ok.text
    assert "__Host-packly_rt=" in ok.headers["set-cookie"]
    assert decode_token(ok.json()["access_token"]).user_id == user_id


async def test_every_refusal_looks_the_same(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    attempts,
    make_user,
):
    with_password, unknown = emails(), emails()
    assert (await _register(client, sender, with_password))[0].status_code == 201
    legacy = await make_user()
    emails.used.append(legacy.email)
    bodies = []
    for email in (with_password, unknown, legacy.email):
        r = await client.post(LOGIN, json={"email": email, "password": "wrong-one-1"})
        assert r.status_code == 401
        assert r.headers.get_list("set-cookie") == []
        bodies.append((r.json()["code"], r.json()["message"]))
    assert set(bodies) == {
        ("invalid_credentials", "The email or the password is wrong.")
    }


async def test_attempts_are_limited_per_address_and_reset_still_works(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    attempts,
    make_user,
):
    user = await make_user()
    emails.used.append(user.email)
    for _ in range(passwords.ATTEMPTS):
        r = await client.post(LOGIN, json={"email": user.email, "password": "nope-1"})
        assert r.status_code == 401
    blocked = await client.post(LOGIN, json={"email": user.email, "password": GOOD})
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= passwords.ATTEMPT_WINDOW_SECONDS

    code = await request_code(client, sender, user.email)
    r = await client.post(
        RESET, json={"email": user.email, "code": code, "password": GOOD}
    )
    assert r.status_code == 200, r.text
    ok = await client.post(LOGIN, json={"email": user.email, "password": GOOD})
    assert ok.status_code == 200


async def test_reset_ends_other_sessions_and_uses_the_code_once(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    attempts,
    make_user,
    db_session,
):
    user = await make_user()
    user_id, email = user.id, user.email
    emails.used.append(email)
    old = await SessionService(db_session).login(user_id)
    code = await request_code(client, sender, email)
    wrong = await client.post(
        RESET, json={"email": email, "code": _other_code(code), "password": GOOD}
    )
    assert wrong.status_code == 401
    r = await client.post(RESET, json={"email": email, "code": code, "password": GOOD})
    assert r.status_code == 200
    reason = await db_session.scalar(
        select(Sessions.revoke_reason).where(Sessions.id == old.session_id)
    )
    assert reason == "password_reset"
    again = await client.post(
        RESET, json={"email": email, "code": code, "password": GOOD}
    )
    assert again.status_code == 401


async def test_reset_for_an_unknown_address_needs_the_code_to_say_so(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
):
    email = emails()
    code = await request_code(client, sender, email)
    guess = {"email": email, "code": _other_code(code), "password": GOOD}
    assert (await client.post(RESET, json=guess)).status_code == 401
    r = await client.post(RESET, json={**guess, "code": code})
    assert (r.status_code, r.json()["code"]) == (404, "registration_required")


async def test_unverified_account_stays_closed(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    make_user,
    db_session,
):
    user = await make_user(email_verified=False)
    user_id, email = user.id, user.email
    emails.used.append(email)
    code = await request_code(client, sender, email)
    r = await client.post(RESET, json={"email": email, "code": code, "password": GOOD})
    assert (r.status_code, r.json()["code"]) == (403, "email_not_verified")
    stored = await db_session.scalar(
        select(Users.password_hash).where(Users.id == user_id)
    )
    assert stored is None


async def test_taken_phone_keeps_the_code(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
):
    phone = f"010{uuid.uuid4().int % 10**8:08d}"
    first, second = emails(), emails()
    assert (await _register(client, sender, first, phone=phone))[0].status_code == 201
    r, code = await _register(client, sender, second, phone=phone)
    assert r.status_code == 409
    body = {"email": second, "code": code, "name": "Mona", "password": GOOD}
    assert (await client.post(REGISTER, json=body)).status_code == 201
    assert (
        await client.post(VERIFY, json={"email": second, "code": code})
    ).status_code == 401


@pytest.mark.parametrize(
    "password", ["short1", "12345678", "aaaaaaaaaa", "Password123", "x" * 129]
)
async def test_weak_passwords_are_refused_before_the_code(
    client,
    sender,  # noqa: F811
    emails,  # noqa: F811
    password,
):
    email = emails()
    r, code = await _register(client, sender, email, password=password)
    assert (r.status_code, r.json()["code"]) == (422, "weak_password")
    assert password not in r.text
    body = {"email": email, "code": code, "name": "Mona", "password": GOOD}
    assert (await client.post(REGISTER, json=body)).status_code == 201


async def test_password_changed_during_sign_in_opens_no_session(make_user, db_session):
    user = await make_user()
    user_id = user.id
    service = SessionService(db_session)
    await service.reset_password(user_id, "new-hash")
    with pytest.raises(PasswordChangedError):
        await service.login(user_id, checked_password_hash="old-hash")
    rows = await db_session.execute(
        select(Sessions.id).where(Sessions.user_id == user_id)
    )
    assert rows.all() == []


async def test_attempt_counter_expires():
    subject = f"email:test-{uuid.uuid4().hex}"
    assert await passwords.count_attempt(subject) == 0
    ttl = await redis_client.ttl(f"auth:pw:{subject}")
    await passwords.clear_attempts(subject)
    assert 0 < ttl <= passwords.ATTEMPT_WINDOW_SECONDS


async def test_unicode_password_round_trip():
    stored = await passwords.hash_password("كلمة-مرور-قوية")
    assert await passwords.verify_password(stored, "كلمة-مرور-قوية")
    assert not await passwords.verify_password(stored, "كلمة-مرور-قويه")
    assert not await passwords.verify_password(None, "anything-1")
