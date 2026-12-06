"""Session concurrency with REAL commits on separate connections.

Design tests T8 (stale read, both window variants), T9 (interleavings), T25
(bulk-revocation lock order), T29 (recovery races) and T30 (two refreshes of
one token). Each test commits real rows in the TEST database and deletes the
users it created at the end (sessions and tokens go by ON DELETE CASCADE).
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core.config import get_settings
from packly.core.security import hash_refresh_token
from packly.modules.identity.models import RefreshTokens, Sessions, Users
from packly.modules.identity.service import IdentityService
from packly.modules.identity.sessions import (
    AccountNotVerifiedError,
    InvalidRefreshTokenError,
    IssuedTokens,
    RefreshSupersededError,
    SessionService,
)
from tests import GUARD

pytestmark = pytest.mark.usefixtures("verified_test_db")

WAIT_LIMIT_SECONDS = 10


@pytest.fixture
async def engine():
    eng = create_async_engine(
        GUARD.database_url,
        poolclass=NullPool,
        # A failed assertion must never leave a test waiting on a lock forever.
        connect_args={"server_settings": {"lock_timeout": "15000"}},
    )
    yield eng
    await eng.dispose()


@pytest.fixture
async def users(engine):
    """Factory of committed, verified users; all deleted afterwards."""
    created: list[uuid.UUID] = []

    async def _make() -> uuid.UUID:
        async with AsyncSession(engine, expire_on_commit=False) as s:
            user = Users(
                name="Concurrency",
                email=f"cc-{uuid.uuid4().hex[:12]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            s.add(user)
            await s.commit()
            created.append(user.id)
            return user.id

    yield _make
    async with AsyncSession(engine) as s:
        if created:
            await s.execute(delete(Users).where(Users.id.in_(created)))
            await s.commit()


@asynccontextmanager
async def session(engine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(engine, expire_on_commit=False) as s:
        yield s


async def backend_pid(s: AsyncSession) -> int:
    """Backend pid of the session's connection.

    No commit: with NullPool a commit releases the connection, and the next
    statement would run on a new backend. The open READ COMMITTED transaction
    is continued by the call under test.
    """
    pid = (await s.execute(text("SELECT pg_backend_pid()"))).scalar_one()
    return int(pid)


async def wait_until_blocked(engine, pid: int) -> None:
    """Return once ``pid`` waits on a lock (pg_locks), or fail after a bound."""
    deadline = asyncio.get_running_loop().time() + WAIT_LIMIT_SECONDS
    async with session(engine) as probe:
        while True:
            waiting = (
                await probe.execute(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE pid = :p AND NOT granted"
                    ),
                    {"p": pid},
                )
            ).scalar_one()
            await probe.commit()
            if waiting:
                return
            assert asyncio.get_running_loop().time() < deadline, "no lock wait seen"
            await asyncio.sleep(0.02)


class Gate:
    """Holds a session's next commit until released (its locks stay held)."""

    def __init__(self, s: AsyncSession):
        self.reached = asyncio.Event()
        self.release = asyncio.Event()
        original = s.commit

        async def gated_commit() -> None:
            self.reached.set()
            await self.release.wait()
            await original()

        s.commit = gated_commit  # type: ignore[method-assign]


async def sign_in(engine, user_id) -> IssuedTokens:
    async with session(engine) as s:
        return await SessionService(s).login(user_id)


async def run_refresh(
    engine, token
) -> IssuedTokens | InvalidRefreshTokenError | RefreshSupersededError:
    async with session(engine) as s:
        try:
            return await SessionService(s).refresh(token)
        except (InvalidRefreshTokenError, RefreshSupersededError) as exc:
            return exc


async def session_state(engine, session_id):
    async with session(engine) as s:
        row = (
            await s.execute(
                select(Sessions.revoked_at, Sessions.revoke_reason).where(
                    Sessions.id == session_id
                )
            )
        ).one()
        unused = await s.scalar(
            select(func.count())
            .select_from(RefreshTokens)
            .where(
                RefreshTokens.session_id == session_id,
                RefreshTokens.used_at.is_(None),
            )
        )
        total = await s.scalar(
            select(func.count())
            .select_from(RefreshTokens)
            .where(RefreshTokens.session_id == session_id)
        )
        return row.revoke_reason, unused, total


async def live_sessions(engine, user_id) -> int | None:
    async with session(engine) as s:
        return await s.scalar(
            select(func.count())
            .select_from(Sessions)
            .where(Sessions.user_id == user_id, Sessions.revoked_at.is_(None))
        )


async def gated(
    engine, action: Callable[[AsyncSession], Awaitable]
) -> tuple[asyncio.Task, Gate]:
    """Start ``action`` on its own connection; it stops at its commit."""
    ready: asyncio.Future = asyncio.get_running_loop().create_future()

    async def run():
        async with session(engine) as s:
            gate = Gate(s)
            ready.set_result(gate)
            try:
                return await action(s)
            except Exception as exc:  # noqa: BLE001 - returned for assertions
                return exc

    task = asyncio.create_task(run())
    gate = await ready
    await asyncio.wait_for(gate.reached.wait(), WAIT_LIMIT_SECONDS)
    return task, gate


# ───────────────────────── T8: stale read, two connections ─────────────────
@pytest.mark.parametrize("window_open", [True, False])
async def test_waiting_refresh_sees_the_committed_rotation(
    engine, users, monkeypatch, window_open
):
    if not window_open:
        monkeypatch.setattr(get_settings(), "session_refresh_recovery_seconds", 0)
    user_id = await users()
    first = await sign_in(engine, user_id)
    token_hash = hash_refresh_token(first.refresh_token)

    async with session(engine) as b:
        b_pid = await backend_pid(b)
        # B: step-1 lookup plus a stale ORM copy in its identity map.
        stale = (
            await b.execute(
                select(RefreshTokens).where(RefreshTokens.token_hash == token_hash)
            )
        ).scalar_one()
        assert stale.used_at is None

        a_task, a_gate = await gated(
            engine, lambda s: SessionService(s).refresh(first.refresh_token)
        )
        b_task = asyncio.create_task(SessionService(b).refresh(first.refresh_token))
        await wait_until_blocked(engine, b_pid)
        a_gate.release.set()
        a_result = await a_task
        assert isinstance(a_result, IssuedTokens) and not a_result.replayed
        try:
            b_result = await b_task
        except InvalidRefreshTokenError as exc:
            b_result = exc

    reason, unused, total = await session_state(engine, first.session_id)
    if window_open:
        assert isinstance(b_result, IssuedTokens)
        assert b_result.replayed
        assert b_result.refresh_token == a_result.refresh_token
        assert reason is None
        assert (unused, total) == (1, 2)  # B inserted nothing
    else:
        assert isinstance(b_result, InvalidRefreshTokenError)
        assert reason == "refresh_reuse"
        assert total == 2  # B issued nothing


# ───────────────────────── T30: one token, two refreshes at once ─────────────
async def test_two_simultaneous_refreshes_rotate_once(engine, users):
    user_id = await users()
    first = await sign_in(engine, user_id)
    results = await asyncio.gather(
        run_refresh(engine, first.refresh_token),
        run_refresh(engine, first.refresh_token),
    )
    assert all(isinstance(r, IssuedTokens) for r in results)
    assert sorted(r.replayed for r in results) == [False, True]
    assert results[0].refresh_token == results[1].refresh_token
    reason, unused, total = await session_state(engine, first.session_id)
    assert (reason, unused, total) == (None, 1, 2)


# ───────────────────────── T29: recovery races ─────────────────────────
async def test_two_simultaneous_retries_both_get_the_successor(engine, users):
    user_id = await users()
    first = await sign_in(engine, user_id)
    rotated = await run_refresh(engine, first.refresh_token)
    assert isinstance(rotated, IssuedTokens)
    results = await asyncio.gather(
        *(run_refresh(engine, first.refresh_token) for _ in range(5))
    )
    assert all(isinstance(r, IssuedTokens) and r.replayed for r in results)
    assert {r.refresh_token for r in results} == {rotated.refresh_token}
    assert await session_state(engine, first.session_id) == (None, 1, 2)


async def test_retry_racing_the_successor_rotation_never_forks(engine, users):
    for _ in range(5):
        user_id = await users()
        first = await sign_in(engine, user_id)
        rotated = await run_refresh(engine, first.refresh_token)
        assert isinstance(rotated, IssuedTokens)
        retry, next_rotation = await asyncio.gather(
            run_refresh(engine, first.refresh_token),
            run_refresh(engine, rotated.refresh_token),
        )
        reason, unused, total = await session_state(engine, first.session_id)
        assert isinstance(next_rotation, IssuedTokens)
        if isinstance(retry, IssuedTokens):  # retry ran first: replay of S
            assert retry.replayed and retry.refresh_token == rotated.refresh_token
            assert reason is None and unused == 1
        else:  # rotation first: S consumed inside T's window, superseded (7.5)
            assert isinstance(retry, RefreshSupersededError)
            assert reason is None and unused == 1
        assert total == 3  # never two successors of one parent


# ───────────────────────── T9: interleavings ─────────────────────────
async def test_late_request_waits_for_the_rotation_then_is_superseded(engine, users):
    """Design 7.5 under real locks: T1 → T2 holds its commit; a late T0 waits
    on the session row, then sees T1 used (committed) and is answered 409."""
    user_id = await users()
    first = await sign_in(engine, user_id)
    t1 = await run_refresh(engine, first.refresh_token)
    assert isinstance(t1, IssuedTokens)

    task, gate = await gated(
        engine, lambda s: SessionService(s).refresh(t1.refresh_token)
    )
    async with session(engine) as late:
        pid = await backend_pid(late)
        stale = asyncio.create_task(SessionService(late).refresh(first.refresh_token))
        await wait_until_blocked(engine, pid)  # lock 1, held by the rotation
        gate.release.set()
        t2 = await task
        with pytest.raises(RefreshSupersededError):
            await stale
    assert isinstance(t2, IssuedTokens) and not t2.replayed
    assert await session_state(engine, first.session_id) == (None, 1, 3)
    again = await run_refresh(engine, t2.refresh_token)
    assert isinstance(again, IssuedTokens)


async def test_late_request_waits_for_logout_then_is_refused(engine, users):
    """A logout committed first ends the session: 401, never a 409."""
    user_id = await users()
    first = await sign_in(engine, user_id)
    t1 = await run_refresh(engine, first.refresh_token)
    assert isinstance(t1, IssuedTokens)
    t2 = await run_refresh(engine, t1.refresh_token)
    assert isinstance(t2, IssuedTokens)

    task, gate = await gated(
        engine, lambda s: SessionService(s).logout(t2.refresh_token)
    )
    async with session(engine) as late:
        pid = await backend_pid(late)
        stale = asyncio.create_task(SessionService(late).refresh(first.refresh_token))
        await wait_until_blocked(engine, pid)
        gate.release.set()
        await task
        with pytest.raises(InvalidRefreshTokenError) as exc:
            await stale
    assert exc.value.reason == "session_ended"
    reason, _, _ = await session_state(engine, first.session_id)
    assert reason == "logout"


async def test_logout_after_a_superseded_request_still_revokes(engine, users):
    """The 409 holds its locks only for its read and leaves nothing behind."""
    user_id = await users()
    first = await sign_in(engine, user_id)
    t1 = await run_refresh(engine, first.refresh_token)
    assert isinstance(t1, IssuedTokens)
    t2 = await run_refresh(engine, t1.refresh_token)
    assert isinstance(t2, IssuedTokens)
    results = await asyncio.gather(
        *(run_refresh(engine, first.refresh_token) for _ in range(5))
    )
    assert all(isinstance(r, RefreshSupersededError) for r in results)
    assert await session_state(engine, first.session_id) == (None, 1, 3)
    async with session(engine) as s:
        await SessionService(s).logout(t2.refresh_token)
    reason, _, _ = await session_state(engine, first.session_id)
    assert reason == "logout"


async def test_refresh_and_logout_interleaved(engine, users):
    user_id = await users()
    first = await sign_in(engine, user_id)
    task, gate = await gated(
        engine, lambda s: SessionService(s).refresh(first.refresh_token)
    )
    async with session(engine) as other:
        pid = await backend_pid(other)
        logout = asyncio.create_task(SessionService(other).logout(first.refresh_token))
        await wait_until_blocked(engine, pid)
        gate.release.set()
        await task
        await logout
    reason, _, _ = await session_state(engine, first.session_id)
    assert reason == "logout"


async def test_email_change_during_a_refresh(engine, users):
    user_id = await users()
    first = await sign_in(engine, user_id)
    task, gate = await gated(
        engine, lambda s: SessionService(s).refresh(first.refresh_token)
    )
    async with session(engine) as other:
        pid = await backend_pid(other)
        change = asyncio.create_task(
            IdentityService(other).change_email(
                user_id, f"cc-new-{uuid.uuid4().hex[:8]}@example.com"
            )
        )
        await wait_until_blocked(engine, pid)
        gate.release.set()
        assert isinstance(await task, IssuedTokens)
        await change
    assert await live_sessions(engine, user_id) == 0


async def test_email_change_before_sign_in_completes(engine, users):
    user_id = await users()
    change_task, gate = await gated(
        engine,
        lambda s: IdentityService(s).change_email(
            user_id, f"cc-new-{uuid.uuid4().hex[:8]}@example.com"
        ),
    )
    async with session(engine) as other:
        pid = await backend_pid(other)
        login = asyncio.create_task(SessionService(other).login(user_id))
        await wait_until_blocked(engine, pid)  # FOR SHARE waits on FOR UPDATE
        gate.release.set()
        await change_task
        with pytest.raises(AccountNotVerifiedError):
            await login
    assert await live_sessions(engine, user_id) == 0


async def test_sign_in_before_email_change_completes(engine, users):
    user_id = await users()
    login_task, gate = await gated(engine, lambda s: SessionService(s).login(user_id))
    async with session(engine) as other:
        pid = await backend_pid(other)
        change = asyncio.create_task(
            IdentityService(other).change_email(
                user_id, f"cc-new-{uuid.uuid4().hex[:8]}@example.com"
            )
        )
        await wait_until_blocked(engine, pid)
        gate.release.set()
        assert isinstance(await login_task, IssuedTokens)
        await change
    assert await live_sessions(engine, user_id) == 0


# ───────────────────────── T25: bulk revocation lock order ─────────────────
async def test_logout_all_and_email_change_do_not_deadlock(engine, users):
    user_id = await users()
    for _ in range(3):
        await sign_in(engine, user_id)
    first_task, gate = await gated(
        engine, lambda s: SessionService(s).logout_all(user_id)
    )
    async with session(engine) as other:
        pid = await backend_pid(other)
        change = asyncio.create_task(
            IdentityService(other).change_email(
                user_id, f"cc-new-{uuid.uuid4().hex[:8]}@example.com"
            )
        )
        await wait_until_blocked(engine, pid)  # waits on the users row
        gate.release.set()
        assert await first_task == 3
        await change  # completes without a deadlock error
    assert await live_sessions(engine, user_id) == 0


async def test_second_bulk_revocation_waits_on_the_users_row(engine, users):
    user_id = await users()
    await sign_in(engine, user_id)
    task, gate = await gated(engine, lambda s: SessionService(s).logout_all(user_id))
    async with session(engine) as other:
        pid = await backend_pid(other)
        second = asyncio.create_task(SessionService(other).logout_all(user_id))
        await wait_until_blocked(engine, pid)
        async with session(engine) as probe:
            relation = (
                await probe.execute(
                    text(
                        "SELECT l.locktype, c.relname FROM pg_locks l "
                        "LEFT JOIN pg_class c ON c.oid = l.relation "
                        "WHERE l.pid = :p AND NOT l.granted"
                    ),
                    {"p": pid},
                )
            ).all()
        gate.release.set()
        assert await task == 1
        assert await second == 0
    # A row lock wait shows as a wait on the holder's transaction id; the
    # statement waiting is the users FOR UPDATE (nothing else runs first).
    assert relation and relation[0].locktype in ("transactionid", "tuple")
