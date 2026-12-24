"""Step 2.1 sessions over HTTP: layer 1, rotation, recovery, logout, cookie.

Design tests T2, T3 (part), T5, T6, T7, T10, T11, T12, T15, T24, T26, T27,
T28. Runs inside the rolled-back per-test transaction; the real-commit
concurrency cases are in test_sessions_concurrency.py.
"""

import base64
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from starlette.responses import Response

from packly.core import recovery_crypto
from packly.core.config import get_settings
from packly.core.security import create_access_token, decode_token, hash_refresh_token
from packly.modules.identity import cookies
from packly.modules.identity import sessions as sessions_module
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    RefreshTokens,
    Sessions,
    Users,
)
from packly.modules.identity.repository import SessionRepository
from packly.modules.identity.service import IdentityService
from packly.modules.identity.sessions import (
    AccountNotVerifiedError,
    InvalidRefreshTokenError,
    IsolationError,
    SessionService,
)
from tests.identity.auth_helpers import (
    SET_RE,
    bearer,
    cookie_value,
    logout,
    only_clearing,
    refresh,
    set_cookie_headers,
)


# ───────────────────────── helpers ─────────────────────────
async def session_row(db, session_id):
    return (
        await db.execute(
            select(
                Sessions.revoked_at, Sessions.revoke_reason, Sessions.expires_at
            ).where(Sessions.id == session_id)
        )
    ).one()


async def token_rows(db, session_id):
    return (
        (
            await db.execute(
                select(RefreshTokens)
                .where(RefreshTokens.session_id == session_id)
                .order_by(RefreshTokens.created_at, RefreshTokens.used_at.nulls_last())
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def chain(db, session_id):
    """Tokens of a session in chain order (root first)."""
    rows = list(await token_rows(db, session_id))
    by_parent = {t.parent_id: t for t in rows}
    ordered, parent = [], None
    while parent in by_parent:
        ordered.append(by_parent[parent])
        parent = by_parent[parent].id
    assert len(ordered) == len(rows)
    return ordered


async def unused_count(db, session_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(RefreshTokens)
        .where(RefreshTokens.session_id == session_id, RefreshTokens.used_at.is_(None))
    )


async def recovery_rows(db, session_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(RefreshTokens)
        .where(
            RefreshTokens.session_id == session_id,
            RefreshTokens.recovery_ciphertext.is_not(None),
        )
    )


async def me_status(client, access: str) -> int:
    return (await client.get("/v1/me", headers=bearer(access))).status_code


async def make_org(db, user, org_type=OrgType.buyer, role=MembershipType.owner):
    org = Organizations(name=f"Org {uuid.uuid4().hex[:8]}", type=org_type, address="x")
    db.add(org)
    await db.flush()
    db.add(Memberships(user_id=user.id, organization_id=org.id, role=role))
    await db.commit()
    return org


def assert_generic_401(r):
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json()["code"] == "unauthorized"
    assert r.json()["message"] == "Not authenticated"


async def expire_recovery(db, session_id):
    await db.execute(
        update(RefreshTokens)
        .where(
            RefreshTokens.session_id == session_id,
            RefreshTokens.recovery_ciphertext.is_not(None),
        )
        .values(recovery_expires_at=datetime.now(UTC) - timedelta(microseconds=1))
    )
    await db.commit()


# ───────────────────────── sign-in ─────────────────────────
async def test_sign_in_creates_uuid4_session_and_token(db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    assert issued.session_id.version == 4  # T11
    tokens = await token_rows(db_session, issued.session_id)
    assert len(tokens) == 1
    assert tokens[0].id.version == 4
    assert tokens[0].parent_id is None
    assert tokens[0].token_hash == hash_refresh_token(issued.refresh_token)
    assert tokens[0].recovery_ciphertext is None
    row = await session_row(db_session, issued.session_id)
    assert row.revoked_at is None
    now = datetime.now(UTC)
    assert timedelta(days=29, hours=23) < row.expires_at - now <= timedelta(days=30)
    assert tokens[0].expires_at - now <= timedelta(days=7)


async def test_sign_in_refuses_unverified_and_missing_users(db_session, make_user):
    service = SessionService(db_session)
    legacy_id = (await make_user(email_verified=False)).id
    with pytest.raises(AccountNotVerifiedError):
        await service.login(legacy_id)
    with pytest.raises(AccountNotVerifiedError):
        await service.login(uuid.uuid4())
    count = await db_session.scalar(
        select(func.count()).select_from(Sessions).where(Sessions.user_id == legacy_id)
    )
    assert count == 0


# ───────────────────────── layer 1 (T2, T3) ─────────────────────────
async def test_me_with_a_live_session(client, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    r = await client.get("/v1/me", headers=bearer(issued.access_token))
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"user", "memberships", "staff"}
    assert body["user"] == {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
    }
    assert body["memberships"] == []
    assert body["staff"] is None


@pytest.mark.parametrize("path", ["/v1/me", "/v1/admin/factories"])
async def test_layer1_refusals_are_generic_401(
    client, db_session, make_user, sign_in, path
):
    user = await make_user()
    other = await make_user()
    issued = await sign_in(user)
    other_issued = await sign_in(other)

    async def get(token):
        return await client.get(path, headers=bearer(token))

    assert_generic_401(await client.get(path))
    assert_generic_401(await get("not-a-jwt"))
    assert_generic_401(
        await get(create_access_token(user.id, issued.session_id, ttl=-1))
    )
    assert_generic_401(await get(create_access_token(user.id, uuid.uuid4())))
    # Someone else's session id with my user id.
    assert_generic_401(await get(create_access_token(user.id, other_issued.session_id)))

    await SessionRepository(db_session).revoke_session(
        issued.session_id, "logout", datetime.now(UTC)
    )
    await db_session.commit()
    assert_generic_401(await get(issued.access_token))

    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == other_issued.session_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    assert_generic_401(await get(other_issued.access_token))


@pytest.mark.parametrize("path", ["/v1/me", "/v1/admin/factories"])
async def test_unverified_and_deleted_users_get_401(
    client, db_session, make_user, sign_in, path
):
    user = await make_user()
    issued = await sign_in(user)
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email_verified_at=None)
    )
    await db_session.commit()
    assert_generic_401(await client.get(path, headers=bearer(issued.access_token)))

    gone = await make_user()
    gone_issued = await sign_in(gone)
    await db_session.execute(delete(Users).where(Users.id == gone.id))
    await db_session.commit()
    assert_generic_401(await client.get(path, headers=bearer(gone_issued.access_token)))
    remaining = await db_session.scalar(
        select(func.count())
        .select_from(Sessions)
        .where(Sessions.id == gone_issued.session_id)
    )
    assert remaining == 0  # ON DELETE CASCADE


async def test_refresh_cookie_alone_never_authenticates(client, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    cookie = {"Cookie": f"__Host-packly_rt={issued.refresh_token}"}
    client.cookies.clear()
    assert_generic_401(await client.get("/v1/me", headers=cookie))
    assert_generic_401(
        await client.get("/v1/me", headers={**cookie, "Authorization": "Bearer nope"})
    )
    assert_generic_401(await client.post("/v1/auth/logout-all", headers=cookie))
    assert_generic_401(await client.get("/v1/admin/factories", headers=cookie))


# ───────────────────────── /me from the database (T15) ─────────────────────────
async def test_me_reflects_database_memberships_at_once(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    buyer = await make_org(db_session, user)
    factory = await make_org(db_session, user, OrgType.factory, MembershipType.viewer)
    staff = await make_org(db_session, user, OrgType.staff, MembershipType.member)

    body = (await client.get("/v1/me", headers=bearer(issued.access_token))).json()
    assert [m["organization"]["id"] for m in body["memberships"]] == [
        str(buyer.id),
        str(factory.id),
    ]
    assert body["memberships"][0] == {
        "organization": {
            "id": str(buyer.id),
            "name": buyer.name,
            "type": "buyer",
            "verified": False,
            "logo_file_id": None,
        },
        "role": "owner",
    }
    assert body["staff"] == {"role": "member", "organization_id": str(staff.id)}
    assert str(staff.id) not in str(body["memberships"])

    # Demotion and removal are visible on the next request, same token.
    await db_session.execute(
        update(Memberships)
        .where(Memberships.organization_id == buyer.id)
        .values(role=MembershipType.viewer)
    )
    await db_session.execute(
        delete(Memberships).where(Memberships.organization_id == factory.id)
    )
    await db_session.commit()
    body = (await client.get("/v1/me", headers=bearer(issued.access_token))).json()
    assert [(m["organization"]["id"], m["role"]) for m in body["memberships"]] == [
        (str(buyer.id), "viewer")
    ]


# ───────────────────────── rotation (T7, T10, T12) ─────────────────────────
async def test_refresh_rotates_and_sets_exact_cookie(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)

    r = await refresh(client, issued.refresh_token)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    headers = set_cookie_headers(r)
    assert len(headers) == 1
    match = SET_RE.match(headers[0])
    assert match, headers[0]
    successor = match.group(1)
    assert successor != issued.refresh_token
    assert 0 < int(match.group(2)) <= 7 * 86400
    assert issued.refresh_token not in r.text and successor not in r.text
    assert decode_token(body["access_token"]).session_id == issued.session_id

    assert await me_status(client, body["access_token"]) == 200
    tokens = await chain(db_session, issued.session_id)
    assert [t.used_at is not None for t in tokens] == [True, False]
    assert tokens[1].token_hash == hash_refresh_token(successor)
    assert tokens[1].recovery_ciphertext is not None
    assert tokens[1].recovery_version == 1
    assert len(tokens[1].recovery_nonce) == 12
    assert tokens[0].recovery_ciphertext is None

    # The successor rotates too, and its own recovery data is erased.
    r2 = await refresh(client, successor)
    assert r2.status_code == 200
    tokens = await chain(db_session, issued.session_id)
    assert len(tokens) == 3
    assert tokens[1].used_at is not None and tokens[1].recovery_ciphertext is None
    assert await unused_count(db_session, issued.session_id) == 1


async def test_rotation_transaction_is_read_committed(db_session):
    repo = SessionRepository(db_session)
    assert await repo.transaction_isolation() == "read committed"


async def test_refresh_refuses_other_isolation_levels(db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    service = SessionService(db_session)

    async def serializable() -> str:
        return "serializable"

    service.repo.transaction_isolation = serializable  # type: ignore[method-assign]
    with pytest.raises(IsolationError):
        await service.refresh(issued.refresh_token)


@pytest.mark.parametrize("token", [None, "", "x" * 64, "y" * 200])
async def test_refresh_without_a_valid_cookie_is_401_and_clears(client, token):
    r = await refresh(client, token)
    assert_generic_401(r)
    assert only_clearing(r)
    assert r.headers["cache-control"] == "no-store"


async def test_refresh_ignores_any_body(client, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    client.cookies.clear()
    r = await client.post(
        "/v1/auth/refresh", json={"refresh_token": issued.refresh_token}
    )
    assert_generic_401(r)


async def test_absolute_expiry_is_not_extended(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    before = (await session_row(db_session, issued.session_id)).expires_at
    assert (await refresh(client, issued.refresh_token)).status_code == 200
    assert (await session_row(db_session, issued.session_id)).expires_at == before
    newest = (await chain(db_session, issued.session_id))[-1]
    assert newest.expires_at <= before


async def test_token_lifetime_is_capped_by_the_session_end(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    soon = datetime.now(UTC) + timedelta(hours=1)
    await db_session.execute(
        update(Sessions).where(Sessions.id == issued.session_id).values(expires_at=soon)
    )
    await db_session.commit()
    r = await refresh(client, issued.refresh_token)
    assert int(SET_RE.match(set_cookie_headers(r)[0]).group(2)) <= 3600
    assert (await chain(db_session, issued.session_id))[-1].expires_at == soon


async def test_session_expires_absolutely(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == issued.session_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    r = await refresh(client, issued.refresh_token)
    assert_generic_401(r)
    assert only_clearing(r)


async def test_idle_timeout_revokes(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    await db_session.execute(
        update(RefreshTokens)
        .where(RefreshTokens.session_id == issued.session_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    assert_generic_401(await refresh(client, issued.refresh_token))
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "idle_timeout"


async def test_unverified_owner_refresh_revokes(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email_verified_at=None)
    )
    await db_session.commit()
    assert_generic_401(await refresh(client, issued.refresh_token))
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "email_unverified"


async def test_reuse_after_window_revokes_only_that_session(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    victim = await sign_in(user)
    other = await sign_in(user)

    first = await refresh(client, victim.refresh_token)
    assert first.status_code == 200
    successor = cookie_value(first)
    new_access = first.json()["access_token"]
    await expire_recovery(db_session, victim.session_id)

    replay = await refresh(client, victim.refresh_token)
    assert_generic_401(replay)
    assert only_clearing(replay)
    row = await session_row(db_session, victim.session_id)
    assert row.revoke_reason == "refresh_reuse"
    # That session is dead: its successor and every access token of it.
    assert (await refresh(client, successor)).status_code == 401
    assert await me_status(client, new_access) == 401
    assert await me_status(client, victim.access_token) == 401
    # The user's other session is untouched.
    assert await me_status(client, other.access_token) == 200
    assert (await refresh(client, other.refresh_token)).status_code == 200
    assert await recovery_rows(db_session, victim.session_id) == 0


async def test_database_refuses_two_unused_tokens_and_two_successors(
    db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    root = (await token_rows(db_session, issued.session_id))[0]
    repo = SessionRepository(db_session)
    now = datetime.now(UTC)

    with pytest.raises(IntegrityError, match="uq_refresh_tokens_one_active"):
        async with db_session.begin_nested():
            await repo.create_token(
                token_id=uuid.uuid4(),
                session_id=issued.session_id,
                token_hash="a" * 64,
                expires_at=now + timedelta(days=1),
            )

    await repo.mark_used(root.id, now)
    child = uuid.uuid4()
    await repo.create_token(
        token_id=child,
        session_id=issued.session_id,
        token_hash="b" * 64,
        expires_at=now + timedelta(days=1),
        parent_id=root.id,
    )
    await repo.mark_used(child, now)
    with pytest.raises(IntegrityError, match="uq_refresh_tokens_parent_id"):
        async with db_session.begin_nested():
            await repo.create_token(
                token_id=uuid.uuid4(),
                session_id=issued.session_id,
                token_hash="c" * 64,
                expires_at=now + timedelta(days=1),
                parent_id=root.id,
            )


# ───────────────────────── recovery (T26, T27, T28) ─────────────────────────
async def test_retry_within_window_replays_the_same_successor(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    first = await refresh(client, issued.refresh_token)
    successor = cookie_value(first)
    snapshot = [
        (t.id, t.expires_at, t.used_at, t.recovery_expires_at, t.recovery_nonce)
        for t in await chain(db_session, issued.session_id)
    ]
    session_before = await session_row(db_session, issued.session_id)

    for _ in range(2):  # a second retry returns S again
        again = await refresh(client, issued.refresh_token)
        assert again.status_code == 200
        assert again.headers["cache-control"] == "no-store"
        assert cookie_value(again) == successor
        access = again.json()["access_token"]
        assert decode_token(access).session_id == issued.session_id
        assert await me_status(client, access) == 200

    after = [
        (t.id, t.expires_at, t.used_at, t.recovery_expires_at, t.recovery_nonce)
        for t in await chain(db_session, issued.session_id)
    ]
    assert after == snapshot  # no new row, nothing changed
    assert await session_row(db_session, issued.session_id) == session_before
    assert (await refresh(client, successor)).status_code == 200


async def test_retry_after_successor_was_consumed_is_superseded_then_reuse(
    client, db_session, make_user, sign_in, monkeypatch
):
    user = await make_user()
    issued = await sign_in(user)
    successor = cookie_value(await refresh(client, issued.refresh_token))
    assert (await refresh(client, successor)).status_code == 200

    # Inside the presented token's own window: 409, nothing changes (7.5).
    superseded = await refresh(client, issued.refresh_token)
    assert superseded.status_code == 409
    assert superseded.json()["code"] == "refresh_superseded"
    assert set_cookie_headers(superseded) == []
    assert (await session_row(db_session, issued.session_id)).revoke_reason is None

    # Once that window has passed it is confirmed reuse, exactly as before.
    later = datetime.now(UTC) + timedelta(
        seconds=get_settings().session_refresh_recovery_seconds
    )
    monkeypatch.setattr(sessions_module, "_now", lambda: later)
    assert_generic_401(await refresh(client, issued.refresh_token))
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "refresh_reuse"


async def test_retry_after_logout_recovers_nothing(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    await refresh(client, issued.refresh_token)
    assert (await logout(client, issued.refresh_token)).status_code == 204
    assert_generic_401(await refresh(client, issued.refresh_token))
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "logout"


async def test_retry_after_absolute_expiry_recovers_nothing(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    await refresh(client, issued.refresh_token)
    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == issued.session_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    assert_generic_401(await refresh(client, issued.refresh_token))


async def test_retry_when_owner_became_unverified_recovers_nothing(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    await refresh(client, issued.refresh_token)
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email_verified_at=None)
    )
    await db_session.commit()
    assert_generic_401(await refresh(client, issued.refresh_token))
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "email_unverified"


def _flip_first(data: bytes) -> bytes:
    return bytes([data[0] ^ 1]) + data[1:]


def _flip_last(data: bytes) -> bytes:
    return data[:-1] + bytes([data[-1] ^ 0x80])


@pytest.mark.parametrize("kind", ["ciphertext", "tag", "expiry", "nonce", "version"])
async def test_tampered_recovery_data_is_confirmed_reuse(
    client, db_session, make_user, sign_in, monkeypatch, kind
):
    user = await make_user()
    issued = await sign_in(user)
    await refresh(client, issued.refresh_token)
    row = (await chain(db_session, issued.session_id))[1]
    values = {
        "ciphertext": {"recovery_ciphertext": _flip_first(row.recovery_ciphertext)},
        "tag": {"recovery_ciphertext": _flip_last(row.recovery_ciphertext)},
        "expiry": {
            "recovery_expires_at": row.recovery_expires_at + timedelta(microseconds=1)
        },
        "nonce": {"recovery_nonce": _flip_first(row.recovery_nonce)},
    }
    if kind == "version":
        # The CHECK admits only version 1 in storage; an unknown version can
        # only come from a different code version, simulated here.
        monkeypatch.setattr(recovery_crypto, "RECOVERY_VERSION", 2)
    else:
        await db_session.execute(
            update(RefreshTokens)
            .where(RefreshTokens.id == row.id)
            .values(**values[kind])
        )
        await db_session.commit()

    r = await refresh(client, issued.refresh_token)
    assert_generic_401(r)
    for word in ("tag", "decrypt", "cipher", "nonce", "aes"):
        assert word not in r.text.lower()
    row_after = await session_row(db_session, issued.session_id)
    assert row_after.revoke_reason == "refresh_reuse"


async def test_secret_change_between_seal_and_open_is_reuse(
    client, db_session, make_user, sign_in, monkeypatch
):
    user = await make_user()
    issued = await sign_in(user)
    await refresh(client, issued.refresh_token)
    monkeypatch.setattr(get_settings(), "jwt_secret_key", SecretStr("z" * 48))
    service = SessionService(db_session)
    with pytest.raises(InvalidRefreshTokenError) as exc:
        await service.refresh(issued.refresh_token)
    assert exc.value.reason == "recovery_failed"
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "refresh_reuse"


async def test_a_different_parent_token_cannot_open(db_session, make_user, sign_in):
    """Ciphertext moved into another chain is detected (T27)."""
    user = await make_user()
    a = await sign_in(user)
    b = await sign_in(user)
    service = SessionService(db_session)
    await service.refresh(a.refresh_token)
    await service.refresh(b.refresh_token)
    sealed_a = (await chain(db_session, a.session_id))[1]
    successor_b = (await chain(db_session, b.session_id))[1]
    await db_session.execute(
        update(RefreshTokens)
        .where(RefreshTokens.id == successor_b.id)
        .values(
            recovery_ciphertext=sealed_a.recovery_ciphertext,
            recovery_nonce=sealed_a.recovery_nonce,
            recovery_expires_at=sealed_a.recovery_expires_at,
        )
    )
    await db_session.commit()
    with pytest.raises(InvalidRefreshTokenError) as exc:
        await service.refresh(b.refresh_token)
    assert exc.value.reason == "recovery_failed"


async def test_no_plaintext_token_is_stored(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    successor = cookie_value(await refresh(client, issued.refresh_token))
    forms: list[bytes] = []
    for token in (issued.refresh_token, successor):
        raw = token.encode()
        forms += [
            raw,
            base64.b64encode(raw),
            raw.hex().encode(),
            base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)),
        ]
    for table in ("sessions", "refresh_tokens"):
        for row in (await db_session.execute(text(f"SELECT * FROM {table}"))).all():
            for value in row:
                blob = value if isinstance(value, bytes) else str(value).encode()
                for form in forms:
                    assert form not in blob


async def test_recovery_cleared_by_every_revocation(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    one = await sign_in(user)
    await refresh(client, one.refresh_token)
    assert await recovery_rows(db_session, one.session_id) == 1
    await logout(client, one.refresh_token)
    assert await recovery_rows(db_session, one.session_id) == 0

    two = await sign_in(user)
    await refresh(client, two.refresh_token)
    r = await client.post("/v1/auth/logout-all", headers=bearer(two.access_token))
    assert r.status_code == 204
    assert await recovery_rows(db_session, two.session_id) == 0

    three = await sign_in(user)
    await refresh(client, three.refresh_token)
    await IdentityService(db_session).change_email(
        user.id, f"n{uuid.uuid4().hex[:8]}@example.com"
    )
    assert await recovery_rows(db_session, three.session_id) == 0
    row = await session_row(db_session, three.session_id)
    assert row.revoke_reason == "email_changed"


async def test_expired_recovery_is_erased_by_the_next_refresh(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    successor = cookie_value(await refresh(client, issued.refresh_token))
    await expire_recovery(db_session, issued.session_id)
    # Next refresh of the session (step 3a) erases it before anything else.
    third = await refresh(client, successor)
    assert third.status_code == 200
    rows = await chain(db_session, issued.session_id)
    assert [t.recovery_ciphertext is not None for t in rows] == [False, False, True]


async def test_database_rejects_inconsistent_recovery_columns(
    db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    row = (await token_rows(db_session, issued.session_id))[0]
    later = datetime.now(UTC) + timedelta(seconds=30)
    full = {
        "recovery_ciphertext": b"x" * 80,
        "recovery_nonce": b"n" * 12,
        "recovery_expires_at": later,
        "recovery_version": 1,
    }
    bad = [
        {**full, "used_at": datetime.now(UTC)},  # recovery on a used token
        {**full, "recovery_nonce": b"n" * 11},  # wrong nonce length
        {**full, "recovery_version": 2},  # unknown version
        {"recovery_ciphertext": b"x" * 80},  # partial
    ]
    for values in bad:
        with pytest.raises(IntegrityError):
            async with db_session.begin_nested():
                await db_session.execute(
                    update(RefreshTokens)
                    .where(RefreshTokens.id == row.id)
                    .values(**values)
                )


# ───────────────────────── logout (T5, T6, T24) ─────────────────────────
async def test_logout_with_unused_token(client, db_session, make_user, sign_in):
    user = await make_user()
    issued = await sign_in(user)
    r = await logout(client, issued.refresh_token)
    assert r.status_code == 204
    assert only_clearing(r)
    assert r.headers["cache-control"] == "no-store"
    assert await me_status(client, issued.access_token) == 401
    assert (await refresh(client, issued.refresh_token)).status_code == 401
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "logout"
    again = await logout(client, issued.refresh_token)
    assert again.status_code == 204 and only_clearing(again)


async def test_logout_with_used_token_revokes_its_session(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    issued = await sign_in(user)
    first = await refresh(client, issued.refresh_token)
    r = await logout(client, issued.refresh_token)  # the USED token
    assert r.status_code == 204 and only_clearing(r)
    row = await session_row(db_session, issued.session_id)
    assert row.revoke_reason == "logout"
    assert await me_status(client, first.json()["access_token"]) == 401


@pytest.mark.parametrize("token", [None, "u" * 64])
async def test_logout_without_known_token_revokes_nothing(
    client, db_session, make_user, sign_in, token
):
    user = await make_user()
    issued = await sign_in(user)
    r = await logout(client, token)
    assert r.status_code == 204 and only_clearing(r)
    row = await session_row(db_session, issued.session_id)
    assert row.revoked_at is None


async def test_logout_all_ends_every_session_of_the_user_only(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    bystander = await make_user()
    a, b = await sign_in(user), await sign_in(user)
    c = await sign_in(bystander)
    r = await client.post("/v1/auth/logout-all", headers=bearer(a.access_token))
    assert r.status_code == 204
    assert only_clearing(r)
    for issued in (a, b):
        assert await me_status(client, issued.access_token) == 401
        row = await session_row(db_session, issued.session_id)
        assert row.revoke_reason == "logout_all"
    assert await me_status(client, c.access_token) == 200


# ───────────────────────── development cookie (T12) ─────────────────────────
def test_development_cookie_name_and_attributes(monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_cookie_secure", False)
    response = Response()
    cookies.set_refresh_cookie(
        response, "t" * 64, datetime.now(UTC) + timedelta(days=1)
    )
    cookies.clear_refresh_cookie(response)
    created, cleared = response.headers.getlist("set-cookie")
    assert created.startswith("packly_rt=" + "t" * 64 + "; HttpOnly; Max-Age=")
    assert created.endswith("; Path=/; SameSite=strict")
    assert "Secure" not in created and "Domain" not in created
    assert cleared.startswith('packly_rt=""; expires=')
    assert cleared.endswith("; HttpOnly; Max-Age=0; Path=/; SameSite=strict")


# ───────────────────────── cleanup command (14.4) ─────────────────────────
async def test_cleanup_deletes_only_long_ended_sessions(
    client, db_session, make_user, sign_in
):
    user = await make_user()
    live = await sign_in(user)
    old_revoked = await sign_in(user)
    recent_revoked = await sign_in(user)
    old_expired = await sign_in(user)
    long_ago = datetime.now(UTC) - timedelta(days=31)
    repo = SessionRepository(db_session)
    await repo.revoke_session(old_revoked.session_id, "logout", long_ago)
    await repo.revoke_session(recent_revoked.session_id, "logout", datetime.now(UTC))
    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == old_expired.session_id)
        .values(expires_at=long_ago)
    )
    await refresh(client, live.refresh_token)
    await expire_recovery(db_session, live.session_id)

    deleted, cleared = await SessionService(db_session).cleanup()

    remaining = set(
        (
            await db_session.execute(
                select(Sessions.id).where(Sessions.user_id == user.id)
            )
        ).scalars()
    )
    assert remaining == {live.session_id, recent_revoked.session_id}
    assert deleted >= 2 and cleared >= 1
    assert await recovery_rows(db_session, live.session_id) == 0
    with pytest.raises(ValueError):
        await SessionService(db_session).cleanup(0)
