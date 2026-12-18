"""T-LIFE characterization: the request/session lifecycle as it is today.

Phase 6A test-only work. It **records** the current behaviour of the real
dependency path; it does not implement or assume any proposed lifecycle
change (E6′, E11 and the rest stay unapproved). Where today's behaviour
differs from a proposal, the test asserts today's behaviour.

The real path, untouched:
- ``packly.core.db.get_db``: ``async with sessionlocal() as session: yield``;
- the real ``sessionlocal`` (``autocommit=False, expire_on_commit=False,
  autoflush=False``);
- the real route dependencies (``authenticated_session``, ``OrgAccess``,
  ``get_identity_service``) and the real handlers.

``app.dependency_overrides`` is asserted empty, so no test session replaces
``get_db``. The only change is where ``sessionlocal`` connects:
- its bind is pointed, for this module only, at a dedicated engine on the
  disposable ``packly_e2e`` database, and restored afterwards;
- that engine uses the application's own ``connect_args`` (statement and
  lock timeouts);
- it has ``pool_pre_ping`` as in production, but a pool of exactly ONE
  connection (``pool_size=1, max_overflow=0``). Reuse is therefore
  deterministic, and any second concurrent checkout in a request fails fast
  instead of passing unnoticed.

The module is ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)
and runs ``prepare`` once, like the other database-concurrency modules.

Every observation is an event, not a timing:
- pool ``checkout`` / ``checkin``;
- connection ``begin`` / ``commit`` / ``rollback``;
- each SQL statement's first keyword;
- the moment the ASGI response body is sent.

Waits are on ``pg_stat_activity`` states, with a bounded deadline.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core.config import get_settings
from packly.core.db import engine as app_engine
from packly.core.db import get_db, sessionlocal
from packly.core.ratelimit import limiter
from packly.core.tls import database_connect_args
from packly.main import app
from packly.modules.identity import service as identity_service
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer
from tests.test_e2e_lifecycle import E2E_URL, _prepare

pytestmark = pytest.mark.e2e_db

REQ, SEED, BLOCKER, OBSERVER = (
    "packly_life_req",
    "packly_life_seed",
    "packly_life_blocker",
    "packly_life_observer",
)
WAIT_SECONDS = 10.0
POLL_SECONDS = 0.02


# ───────────────────────── event recorder ─────────────────────────


@dataclass
class Recorder:
    events: list[str] = field(default_factory=list)

    def add(self, name: str) -> None:
        self.events.append(name)

    def clear(self) -> None:
        self.events.clear()

    def count(self, name: str) -> int:
        return self.events.count(name)


def _instrument(engine: AsyncEngine, rec: Recorder) -> None:
    sync = engine.sync_engine
    event.listen(sync.pool, "checkout", lambda *a: rec.add("checkout"))
    event.listen(sync.pool, "checkin", lambda *a: rec.add("checkin"))
    event.listen(sync, "begin", lambda conn: rec.add("begin"))
    event.listen(sync, "commit", lambda conn: rec.add("commit"))
    event.listen(sync, "rollback", lambda conn: rec.add("rollback"))

    def _sql(conn, cursor, statement, parameters, context, executemany):
        rec.add("sql:" + statement.lstrip().split(None, 1)[0].upper())

    event.listen(sync, "before_cursor_execute", _sql)


def _traced(rec: Recorder):
    """The real app, with the moment the last response body chunk is sent."""

    async def asgi(scope, receive, send):
        async def traced_send(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                rec.add("response_sent")

        await app(scope, receive, traced_send)

    return asgi


# ───────────────────────── rig ─────────────────────────


def _named(name: str, **kwargs) -> AsyncEngine:
    return create_async_engine(
        E2E_URL,
        poolclass=NullPool,
        connect_args={"server_settings": {"application_name": name}},
        **kwargs,
    )


@dataclass
class Rig:
    req: AsyncEngine
    seed: AsyncEngine
    blocker: AsyncEngine
    observer: AsyncEngine
    rec: Recorder
    client: AsyncClient
    org_id: uuid.UUID
    owner_token: str
    viewer_token: str
    other_org_id: uuid.UUID


async def _seed(engine: AsyncEngine) -> tuple[uuid.UUID, str, str, uuid.UUID]:
    async with AsyncSession(engine, expire_on_commit=False) as db:
        org = Organizations(name=f"Life {uuid.uuid4().hex[:6]}", type=OrgType.buyer)
        other = Organizations(name=f"Other {uuid.uuid4().hex[:6]}", type=OrgType.buyer)
        db.add_all([org, other])
        await db.flush()
        users = {}
        for role in (MembershipType.owner, MembershipType.viewer):
            n = uuid.uuid4().int % 10**8
            user = await UserRepository(db).create_user(
                phone=f"+2012{n:08d}",
                name=f"Life {role.value}",
                email=f"life{uuid.uuid4().hex[:10]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            db.add(Memberships(user_id=user.id, organization_id=org.id, role=role))
            users[role] = user.id
        org_id, other_id = org.id, other.id
        await db.commit()
        owner = (
            await SessionService(db).login(users[MembershipType.owner])
        ).access_token
        viewer = (
            await SessionService(db).login(users[MembershipType.viewer])
        ).access_token
    return org_id, owner, viewer, other_id


@pytest.fixture(scope="module")
async def rig() -> AsyncIterator[Rig]:
    prepared = _prepare()
    if prepared.returncode != 0:
        pytest.fail(f"prepare failed (exit {prepared.returncode}): {prepared.stderr}")

    settings = get_settings()
    connect_args = database_connect_args(settings)
    connect_args["server_settings"] = {
        **connect_args.get("server_settings", {}),
        "application_name": REQ,
    }
    req = create_async_engine(
        E2E_URL,
        pool_pre_ping=True,
        pool_size=1,
        max_overflow=0,
        pool_timeout=3,
        connect_args=connect_args,
    )
    seed = _named(SEED)
    blocker = _named(BLOCKER)
    observer = _named(OBSERVER, isolation_level="AUTOCOMMIT")
    rec = Recorder()
    _instrument(req, rec)

    assert get_db not in app.dependency_overrides
    original_bind = sessionlocal.kw["bind"]
    assert original_bind is app_engine
    sessionlocal.configure(bind=req)
    previous_enabled = limiter.enabled
    limiter.enabled = False  # per-IP limits live in Redis; not under test here
    org_id, owner, viewer, other = await _seed(seed)
    client = AsyncClient(
        transport=ASGITransport(app=_traced(rec), raise_app_exceptions=False),
        base_url="https://test",
        headers={"Origin": "https://test", "X-Packly-CSRF": "1"},
    )
    try:
        yield Rig(
            req, seed, blocker, observer, rec, client, org_id, owner, viewer, other
        )
    finally:
        await client.aclose()
        sessionlocal.configure(bind=original_bind)
        limiter.enabled = previous_enabled
        await req.dispose()
        await seed.dispose()
        await blocker.dispose()
        async with observer.connect() as conn:
            leftover = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = 'packly_e2e'"
                    " AND application_name IN (:a, :b, :c)"
                ),
                {"a": REQ, "b": SEED, "c": BLOCKER},
            )
        await observer.dispose()
        assert sessionlocal.kw["bind"] is app_engine
        assert leftover == 0, "lifecycle backends left connected"


@pytest.fixture(autouse=True)
def _fresh_events(rig: Rig, request) -> object:
    assert get_db not in app.dependency_overrides  # the real get_db, always
    rig.rec.clear()
    yield
    # Diagnostic record of the observed sequence (shown with ``-rP``).
    print(f"T-LIFE {request.node.name}: {' > '.join(rig.rec.events)}")


# ───────────────────────── observations ─────────────────────────


async def _request_backends(rig: Rig) -> list[sa.Row]:
    async with rig.observer.connect() as conn:
        return list(
            (
                await conn.execute(
                    sa.text(
                        "SELECT pid, state, wait_event_type FROM pg_stat_activity"
                        " WHERE datname = 'packly_e2e' AND application_name = :app"
                    ),
                    {"app": REQ},
                )
            ).all()
        )


@dataclass(frozen=True)
class ConnState:
    pid: int
    isolation: str
    read_only: str
    statement_timeout: str
    lock_timeout: str


async def _pooled_state(rig: Rig) -> ConnState:
    """Check the single pooled connection out again and read its settings."""
    async with rig.req.connect() as conn:
        row = (
            await conn.execute(
                sa.text(
                    "SELECT pg_backend_pid() AS pid,"
                    " current_setting('transaction_isolation') AS iso,"
                    " current_setting('transaction_read_only') AS ro,"
                    " current_setting('statement_timeout') AS st,"
                    " current_setting('lock_timeout') AS lt"
                )
            )
        ).one()
        await conn.rollback()
    return ConnState(row.pid, row.iso, row.ro, row.st, row.lt)


async def _assert_returned_clean(rig: Rig) -> ConnState:
    """After a request: nothing checked out; the one backend is idle (no open
    transaction); the connection carries the application defaults."""
    assert rig.req.pool.checkedout() == 0  # type: ignore[attr-defined]
    backends = await _request_backends(rig)
    assert len(backends) <= 1, backends
    for b in backends:
        assert b.state == "idle", backends
    state = await _pooled_state(rig)
    settings = get_settings()
    assert state.isolation == "read committed"
    assert state.read_only == "off"
    assert state.statement_timeout == f"{settings.db_statement_timeout_ms // 1000}s"
    assert state.lock_timeout == f"{settings.db_lock_timeout_ms // 1000}s"
    return state


def _between(events: list[str], start: str, end: str) -> list[str]:
    i = events.index(start)
    return events[i : events.index(end, i) + 1]


async def _wait_for_lock_wait(rig: Rig) -> int:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    while loop.time() < deadline:
        for b in await _request_backends(rig):
            if b.wait_event_type == "Lock":
                return b.pid
        await asyncio.sleep(POLL_SECONDS)
    pytest.fail("the request never waited on the blocker's lock")


async def _org_name(rig: Rig) -> str:
    async with rig.observer.connect() as conn:
        name = await conn.scalar(
            sa.text("SELECT name FROM organizations WHERE id = :o"), {"o": rig.org_id}
        )
    assert isinstance(name, str)
    return name


# ───────────────────────── scenarios ─────────────────────────


async def test_read_request_uses_one_connection_and_releases_it_after_the_response(
    rig,
):
    """L1/L3/O-10: one GET through auth, OrgAccess and the handler."""
    r = await rig.client.get(
        f"/v1/organizations/{rig.org_id}", headers=bearer(rig.viewer_token)
    )
    assert r.status_code == 200, r.text
    ev = rig.rec.events
    # Every dependency shares ONE session: one checkout, one transaction.
    assert ev.count("checkout") == 1 and ev.count("checkin") == 1
    assert ev.count("begin") == 1
    # The authentication and access queries are plain reads: no write, no
    # commit anywhere in the request.
    assert "commit" not in ev
    assert not {e for e in ev if e.startswith("sql:")} - {"sql:SELECT"}
    # get_db's teardown (session close: ROLLBACK, then check-in) runs AFTER
    # the response body is sent (FastAPI's default "request" scope).
    tail = _between(ev, "response_sent", "checkin")
    assert tail == ["response_sent", "rollback", "checkin"], ev
    await _assert_returned_clean(rig)


async def test_connection_is_reused_across_requests_with_defaults_restored(rig):
    """L4: the next request gets the same backend, at the defaults."""
    first = await rig.client.get(
        f"/v1/organizations/{rig.org_id}", headers=bearer(rig.viewer_token)
    )
    assert first.status_code == 200
    state = await _assert_returned_clean(rig)
    second = await rig.client.get(
        f"/v1/organizations/{rig.org_id}", headers=bearer(rig.viewer_token)
    )
    assert second.status_code == 200
    again = await _assert_returned_clean(rig)
    assert again.pid == state.pid


async def test_write_request_commits_then_reacquires_a_connection_for_the_response(
    rig,
):
    """The commit is the service's own; get_db never commits. Recorded fact:
    after the commit the session releases its connection, and building the
    response re-acquires one for a second, read-only transaction that get_db
    rolls back after the response is sent."""
    name = f"Life renamed {uuid.uuid4().hex[:6]}"
    r = await rig.client.patch(
        f"/v1/organizations/{rig.org_id}",
        json={"name": name},
        headers=bearer(rig.owner_token),
    )
    assert r.status_code == 200, r.text
    ev = rig.rec.events
    assert ev.count("checkout") == 2 and ev.count("checkin") == 2, ev
    assert ev.count("begin") == 2 and ev.count("commit") == 1, ev
    # Transaction 1: the write, committed and checked in before the response.
    first = _between(ev, "checkout", "checkin")
    assert first[-2:] == ["commit", "checkin"], ev
    assert "sql:UPDATE" in first and "sql:INSERT" in first  # row and audit event
    # Transaction 2: reads only, closed by get_db after the response.
    second = ev[len(first) :]
    assert second[:2] == ["checkout", "begin"], ev
    assert {e for e in second if e.startswith("sql:")} == {"sql:SELECT"}, ev
    assert second[-3:] == ["response_sent", "rollback", "checkin"], ev
    assert await _org_name(rig) == name
    await _assert_returned_clean(rig)


async def test_rejected_token_never_checks_a_connection_out(rig):
    """L1: a token that does not decode is refused before any query."""
    r = await rig.client.get(
        f"/v1/organizations/{rig.org_id}", headers=bearer("not-a-token")
    )
    assert r.status_code == 401
    assert rig.rec.events == ["response_sent"]
    await _assert_returned_clean(rig)


async def test_access_refusal_after_queries_still_returns_the_connection_clean(rig):
    """L1: a member of another organization gets 404 after the auth and
    membership queries."""
    r = await rig.client.get(
        f"/v1/organizations/{rig.other_org_id}", headers=bearer(rig.viewer_token)
    )
    assert r.status_code == 404
    ev = rig.rec.events
    assert ev.count("checkout") == 1 and "commit" not in ev
    # Recorded fact: on an error response, get_db's teardown (ROLLBACK and
    # check-in) runs BEFORE the response is sent (the reverse of a success).
    assert ev[-3:] == ["rollback", "checkin", "response_sent"], ev
    await _assert_returned_clean(rig)


async def test_unhandled_exception_mid_handler_rolls_back_and_returns_the_connection(
    rig, monkeypatch
):
    """L5: a 500 after a query in the handler leaves nothing open."""
    original = identity_service.IdentityService.organization_detail

    async def explode(self, org_id, role):
        await original(self, org_id, role)  # real queries first
        raise RuntimeError("injected by T-LIFE")

    monkeypatch.setattr(
        identity_service.IdentityService, "organization_detail", explode
    )
    r = await rig.client.get(
        f"/v1/organizations/{rig.org_id}", headers=bearer(rig.viewer_token)
    )
    assert r.status_code == 500
    ev = rig.rec.events
    assert ev.count("checkout") == 1 and ev.count("checkin") == 1
    assert "commit" not in ev
    assert ev[-3:] == ["rollback", "checkin", "response_sent"], ev
    await _assert_returned_clean(rig)


async def test_lock_timeout_is_a_503_and_the_write_is_not_applied(rig):
    """L5: the per-connection lock_timeout (application connect_args) fires
    while the row is locked; the failed transaction is rolled back."""
    before = await _org_name(rig)
    async with rig.blocker.connect() as blocker:
        await blocker.execute(
            sa.text("SELECT 1 FROM organizations WHERE id = :o FOR UPDATE"),
            {"o": rig.org_id},
        )
        r = await rig.client.patch(
            f"/v1/organizations/{rig.org_id}",
            json={"name": f"Never {uuid.uuid4().hex[:6]}"},
            headers=bearer(rig.owner_token),
        )
        await blocker.rollback()
    assert r.status_code == 503 and r.json()["code"] == "service_unavailable"
    ev = rig.rec.events
    assert ev.count("checkout") == 1 and ev.count("checkin") == 1
    assert "commit" not in ev
    assert ev[-3:] == ["rollback", "checkin", "response_sent"], ev
    assert await _org_name(rig) == before
    await _assert_returned_clean(rig)


async def test_cancelled_request_while_waiting_on_a_lock(rig):
    """L6: the client task is cancelled while the request's query waits on a
    row lock. Recorded facts, including a gap:

    - the request ends with no response and no commit, and the pool has the
      connection back (nothing checked out);
    - GAP: the PostgreSQL backend is NOT cancelled. It keeps waiting on the
      lock (``active``, ``Lock``) after the client is gone, and holds a server
      connection until the lock is released (or the lock or statement
      timeout fires);
    - that connection is discarded, not reused: the next checkout opens a
      new backend, at the application defaults;
    - the abandoned transaction changes nothing.
    """
    before = await _org_name(rig)
    async with rig.blocker.connect() as blocker:
        await blocker.execute(
            sa.text("SELECT 1 FROM organizations WHERE id = :o FOR UPDATE"),
            {"o": rig.org_id},
        )
        task = asyncio.create_task(
            rig.client.patch(
                f"/v1/organizations/{rig.org_id}",
                json={"name": f"Cancelled {uuid.uuid4().hex[:6]}"},
                headers=bearer(rig.owner_token),
            )
        )
        waiting_pid = await _wait_for_lock_wait(rig)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        after_cancel = list(rig.rec.events)
        checked_out = rig.req.pool.checkedout()  # type: ignore[attr-defined]
        still_there = {
            b.pid: (b.state, b.wait_event_type) for b in await _request_backends(rig)
        }
        await blocker.rollback()

    assert "response_sent" not in after_cancel and "commit" not in after_cancel
    assert after_cancel.count("checkout") == 1 and after_cancel.count("checkin") == 1
    assert checked_out == 0
    assert still_there.get(waiting_pid) == ("active", "Lock"), still_there  # GAP

    # Once the lock is free the abandoned backend goes away.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    while any(b.pid == waiting_pid for b in await _request_backends(rig)):
        if loop.time() > deadline:
            pytest.fail(f"backend {waiting_pid} outlived the released lock")
        await asyncio.sleep(POLL_SECONDS)

    assert await _org_name(rig) == before
    state = await _assert_returned_clean(rig)
    assert state.pid != waiting_pid  # discarded, not returned for reuse
