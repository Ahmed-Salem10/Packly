"""A late duplicate of a rotation that has already moved on (design 7.5).

A used token whose successor has also been used is answered 409
``refresh_superseded`` while ``now < used_at + window`` (``used_at`` is the
presented token's own rotation time) and is confirmed reuse after that. The
409 issues nothing, writes nothing, revokes nothing and sets no cookie.

Time is frozen through ``sessions._now`` so every boundary is exact.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from structlog.testing import capture_logs

from packly.core.config import (
    MAX_REFRESH_RECOVERY_SECONDS,
    MIN_REFRESH_RECOVERY_SECONDS,
    get_settings,
)
from packly.core.security import hash_refresh_token
from packly.modules.identity import sessions as sessions_module
from packly.modules.identity.models import RefreshTokens, Sessions, Users
from packly.modules.identity.sessions import (
    InvalidRefreshTokenError,
    RefreshSupersededError,
    SessionService,
)
from tests.identity.auth_helpers import (
    cookie_value,
    logout,
    only_clearing,
    refresh,
    set_cookie_headers,
)

WINDOW = timedelta(seconds=MAX_REFRESH_RECOVERY_SECONDS)
TICK = timedelta(microseconds=1)


class Clock:
    def __init__(self) -> None:
        self.base = datetime.now(UTC).replace(microsecond=0)
        self.now = self.base

    def at(self, offset: timedelta) -> None:
        self.now = self.base + offset


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(sessions_module, "_now", lambda: c.now)
    return c


# ───────────────────────── helpers ─────────────────────────
async def snapshot(db, session_id):
    """Every column of the session row and of all its tokens, read fresh."""
    session_row = (
        await db.execute(
            select(*Sessions.__table__.columns).where(Sessions.id == session_id)
        )
    ).one()
    tokens = (
        await db.execute(
            select(*RefreshTokens.__table__.columns)
            .where(RefreshTokens.session_id == session_id)
            .order_by(RefreshTokens.id)
        )
    ).all()
    return tuple(session_row), [tuple(t) for t in tokens]


async def revoke_reason(db, session_id):
    return await db.scalar(
        select(Sessions.revoke_reason).where(Sessions.id == session_id)
    )


async def used_at(db, token: str):
    return await db.scalar(
        select(RefreshTokens.used_at).where(
            RefreshTokens.token_hash == hash_refresh_token(token)
        )
    )


async def rotate(client, token: str) -> str:
    r = await refresh(client, token)
    assert r.status_code == 200, r.text
    new = cookie_value(r)
    assert new is not None
    return new


async def rotated_chain(client, clock, issued, hops: int) -> list[str]:
    """T0 (rotated at base) → … → T<hops>; each later hop one second apart."""
    tokens = [issued.refresh_token]
    for i in range(hops):
        clock.at(timedelta(seconds=i))
        tokens.append(await rotate(client, tokens[-1]))
    return tokens


def assert_superseded(r):
    assert r.status_code == 409
    assert r.json()["code"] == "refresh_superseded"
    assert r.headers["cache-control"] == "no-store"
    assert set_cookie_headers(r) == []  # neither a new token nor a clearing one
    assert "refresh_token" not in r.text
    assert "access_token" not in r.text


def assert_reuse_revoked(r):
    assert r.status_code == 401
    assert only_clearing(r)


# ───────────────────────── within the window ─────────────────────────
async def test_consumed_successor_within_the_window_is_superseded(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, _t1, t2 = await rotated_chain(client, clock, issued, hops=2)
    before = await snapshot(db_session, issued.session_id)

    clock.at(timedelta(seconds=2))
    r = await refresh(client, t0)

    assert_superseded(r)
    assert await snapshot(db_session, issued.session_id) == before  # no row changed
    assert await revoke_reason(db_session, issued.session_id) is None
    # The live chain is untouched: its current token still rotates.
    assert await rotate(client, t2)


async def test_a_token_several_rotations_behind_is_superseded(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, t1, t2, t3 = await rotated_chain(client, clock, issued, hops=3)
    before = await snapshot(db_session, issued.session_id)

    clock.at(timedelta(seconds=3))
    for stale in (t0, t1):  # three and two rotations behind
        assert_superseded(await refresh(client, stale))
    assert await snapshot(db_session, issued.session_id) == before
    # T2's successor T3 is unused: that is the existing replay, unchanged.
    replay = await refresh(client, t2)
    assert replay.status_code == 200
    assert cookie_value(replay) == t3


@pytest.mark.parametrize(
    "seconds", [MIN_REFRESH_RECOVERY_SECONDS, MAX_REFRESH_RECOVERY_SECONDS]
)
async def test_the_window_ends_exactly_at_used_at_plus_the_configured_window(
    client, db_session, make_user, sign_in, clock, monkeypatch, seconds
):
    monkeypatch.setattr(get_settings(), "session_refresh_recovery_seconds", seconds)
    window = timedelta(seconds=seconds)
    issued = await sign_in(await make_user())
    clock.at(timedelta(0))
    t1 = await rotate(client, issued.refresh_token)  # T0.used_at = base
    clock.at(timedelta(seconds=1))
    await rotate(client, t1)
    assert await used_at(db_session, issued.refresh_token) == clock.base

    clock.at(window - TICK)
    assert_superseded(await refresh(client, issued.refresh_token))
    assert await revoke_reason(db_session, issued.session_id) is None

    clock.at(window)  # strictly less than: the boundary itself is reuse
    assert_reuse_revoked(await refresh(client, issued.refresh_token))
    assert await revoke_reason(db_session, issued.session_id) == "refresh_reuse"


async def test_repeated_stale_requests_never_extend_the_window(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, _t1, _t2 = await rotated_chain(client, clock, issued, hops=2)
    anchor = await used_at(db_session, t0)

    for offset in (timedelta(seconds=2), WINDOW / 2, WINDOW - TICK):
        clock.at(offset)
        assert_superseded(await refresh(client, t0))
        assert await used_at(db_session, t0) == anchor

    clock.at(WINDOW)
    assert_reuse_revoked(await refresh(client, t0))
    assert await revoke_reason(db_session, issued.session_id) == "refresh_reuse"


# ───────────────────────── after the window ─────────────────────────
async def test_after_the_window_a_stale_token_is_confirmed_reuse(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, _t1, t2 = await rotated_chain(client, clock, issued, hops=2)

    clock.at(WINDOW + timedelta(seconds=1))
    assert_reuse_revoked(await refresh(client, t0))
    assert await revoke_reason(db_session, issued.session_id) == "refresh_reuse"
    assert (await refresh(client, t2)).status_code == 401  # the chain is dead


async def test_an_attacker_who_rotated_twice_is_cut_off_when_the_window_ends(
    client, db_session, make_user, sign_in, clock
):
    """The accepted trade-off: detection waits for T0's window, no longer."""
    issued = await sign_in(await make_user())
    victim_cookie = issued.refresh_token
    # The attacker copied T0 and rotates it twice before the victim refreshes.
    clock.at(timedelta(0))
    a1 = await rotate(client, victim_cookie)
    clock.at(timedelta(seconds=1))
    a2 = await rotate(client, a1)

    clock.at(timedelta(seconds=5))
    r = await refresh(client, victim_cookie)
    assert_superseded(r)  # nothing issued to anyone
    assert await revoke_reason(db_session, issued.session_id) is None

    clock.at(WINDOW)  # the victim's browser keeps sending T0
    assert_reuse_revoked(await refresh(client, victim_cookie))
    assert await revoke_reason(db_session, issued.session_id) == "refresh_reuse"
    assert (await refresh(client, a2)).status_code == 401


# ───────────────────────── every earlier check still wins ─────────────────
async def test_a_logged_out_session_is_401_not_superseded(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, _t1, t2 = await rotated_chain(client, clock, issued, hops=2)
    assert (await logout(client, t2)).status_code == 204

    clock.at(timedelta(seconds=2))
    r = await refresh(client, t0)
    assert r.status_code == 401 and only_clearing(r)
    assert await revoke_reason(db_session, issued.session_id) == "logout"


async def test_an_expired_session_is_401_not_superseded(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, _t1, _t2 = await rotated_chain(client, clock, issued, hops=2)
    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == issued.session_id)
        .values(expires_at=clock.base + timedelta(seconds=1))
    )
    await db_session.commit()

    clock.at(timedelta(seconds=2))
    r = await refresh(client, t0)
    assert r.status_code == 401 and only_clearing(r)


async def test_a_reuse_revoked_session_stays_401(
    client, db_session, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, t1, _t2 = await rotated_chain(client, clock, issued, hops=2)
    await db_session.execute(
        update(Sessions)
        .where(Sessions.id == issued.session_id)
        .values(revoked_at=clock.base, revoke_reason="refresh_reuse")
    )
    await db_session.commit()

    clock.at(timedelta(seconds=2))
    for stale in (t0, t1):
        r = await refresh(client, stale)
        assert r.status_code == 401 and only_clearing(r)


async def test_an_unverified_user_is_revoked_not_superseded(
    client, db_session, make_user, sign_in, clock
):
    user = await make_user()
    issued = await sign_in(user)
    t0, _t1, _t2 = await rotated_chain(client, clock, issued, hops=2)
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email_verified_at=None)
    )
    await db_session.commit()

    clock.at(timedelta(seconds=2))
    r = await refresh(client, t0)
    assert r.status_code == 401 and only_clearing(r)
    assert await revoke_reason(db_session, issued.session_id) == "email_unverified"


async def test_an_unknown_token_is_401_not_superseded(
    client, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    await rotated_chain(client, clock, issued, hops=2)
    r = await refresh(client, "x" * 43)
    assert r.status_code == 401 and only_clearing(r)


async def test_tampered_recovery_data_is_still_confirmed_reuse_inside_the_window(
    client, db_session, make_user, sign_in, clock
):
    """Sealed data exists only on an unused successor, so the 409 never sees it.

    T1's successor T2 is unused and carries the sealed copy: presenting T1
    must still fail its integrity check and revoke, as before this change.
    """
    issued = await sign_in(await make_user())
    _t0, t1, t2 = await rotated_chain(client, clock, issued, hops=2)
    sealed = await db_session.scalar(
        select(RefreshTokens.recovery_ciphertext).where(
            RefreshTokens.token_hash == hash_refresh_token(t2)
        )
    )
    assert sealed is not None
    await db_session.execute(
        update(RefreshTokens)
        .where(RefreshTokens.token_hash == hash_refresh_token(t2))
        .values(recovery_ciphertext=bytes([sealed[0] ^ 1]) + sealed[1:])
    )
    await db_session.commit()

    clock.at(timedelta(seconds=2))
    service = SessionService(db_session)
    with pytest.raises(InvalidRefreshTokenError) as exc:
        await service.refresh(t1)
    assert exc.value.reason == "recovery_failed"
    assert await revoke_reason(db_session, issued.session_id) == "refresh_reuse"


async def test_the_superseded_path_rolls_back_its_recovery_cleanup(
    db_session, make_user, sign_in, clock
):
    """clear_expired_recovery runs before the decision; a 409 must undo it."""
    issued = await sign_in(await make_user())
    service = SessionService(db_session)
    clock.at(timedelta(0))
    t1 = (await service.refresh(issued.refresh_token)).refresh_token
    clock.at(timedelta(seconds=1))
    t2 = (await service.refresh(t1)).refresh_token
    # T2's sealed copy has expired but is still stored (cleanup is lazy).
    await db_session.execute(
        update(RefreshTokens)
        .where(RefreshTokens.token_hash == hash_refresh_token(t2))
        .values(recovery_expires_at=clock.base + timedelta(seconds=1, microseconds=1))
    )
    await db_session.commit()
    before = await snapshot(db_session, issued.session_id)

    clock.at(timedelta(seconds=2))
    with pytest.raises(RefreshSupersededError):
        await service.refresh(issued.refresh_token)

    assert await snapshot(db_session, issued.session_id) == before


# ───────────────────────── telemetry ─────────────────────────
async def test_superseded_is_logged_without_tokens_or_ids(
    client, make_user, sign_in, clock
):
    issued = await sign_in(await make_user())
    t0, t1, t2 = await rotated_chain(client, clock, issued, hops=2)
    clock.at(timedelta(seconds=2))
    with capture_logs() as log_events:
        assert_superseded(await refresh(client, t0))

    events = [e for e in log_events if e["event"] == "auth.refresh_superseded"]
    assert events == [{"event": "auth.refresh_superseded", "log_level": "info"}]
    text = repr(log_events)
    for value in (t0, t1, t2, str(issued.session_id)):
        assert value not in text
    for value in (t0, t1, t2):
        assert hash_refresh_token(value) not in text
