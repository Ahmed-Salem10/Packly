"""Step 2.5.3: real concurrency of member mutations (design 10, 15.4, 15.7).

Every scenario of design 10.7 runs two real HTTP requests through the ASGI
app, each on its own connection and transaction to ``packly_e2e`` (real
commits). Contention is PROVEN, not assumed:

1. a blocker connection holds the organization row lock;
2. both requests are started;
3. an observer sees, in ``pg_stat_activity``, exactly the two request
   backends waiting on a lock with the organization ``FOR UPDATE`` query,
   each blocked only by the blocker or by the other request, at least one by
   the blocker directly (the second waiter queues on the tuple lock the first
   one holds);
4. the blocker rolls back (it changed nothing) and the requests finish.

Then the response pair must be one of the scenario's serial outcomes, with no
5xx, and the final owners and the organization's audit events must match.

Lifecycle (design 15.7): the module is entirely ``e2e_db`` (deselected unless
``PACKLY_RUN_E2E_DB_TESTS=1``). A module fixture runs ``prepare`` ONCE before
opening any connection, then three NullPool engines with distinct
``application_name`` values; teardown disposes them and checks that none of
their backends remains. Committed audit events exist only in ``packly_e2e``,
which the next ``prepare`` destroys whole; ``packly_test``'s audit count is
checked unchanged. Run locally only with no end-to-end backend running::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_members_concurrency.py
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core.db import get_db
from packly.core.ratelimit import limiter
from packly.main import app
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests import GUARD
from tests.identity.auth_helpers import bearer
from tests.test_e2e_lifecycle import E2E_URL, _prepare

pytestmark = pytest.mark.e2e_db

REQ, BLOCKER, OBSERVER = (
    "packly_conc_req",
    "packly_conc_blocker",
    "packly_conc_observer",
)
WAIT_SECONDS = 10.0
POLL_SECONDS = 0.02


def _engine(name: str, **kwargs) -> AsyncEngine:
    return create_async_engine(
        E2E_URL,
        poolclass=NullPool,
        connect_args={"server_settings": {"application_name": name}},
        **kwargs,
    )


async def _test_db_audit_count() -> int:
    engine = create_async_engine(GUARD.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(sa.text("SELECT count(*) FROM audit_events"))
    finally:
        await engine.dispose()


@dataclass
class Rig:
    req: AsyncEngine
    blocker: AsyncEngine
    observer: AsyncEngine
    client: AsyncClient
    deadlocks_before: int = 0
    results: list[str] = field(default_factory=list)


@pytest.fixture(scope="module")
async def rig():
    # 1. prepare FIRST, before this module opens any connection to packly_e2e.
    prepared = _prepare()
    if prepared.returncode != 0:
        pytest.fail(f"prepare failed (exit {prepared.returncode}): {prepared.stderr}")
    audit_before = await _test_db_audit_count()

    req = _engine(REQ)
    blocker = _engine(BLOCKER)
    observer = _engine(OBSERVER, isolation_level="AUTOCOMMIT")

    async def _per_request_session():
        # A NEW session (own connection, own transaction) per request.
        async with AsyncSession(req, expire_on_commit=False, autoflush=False) as s:
            yield s

    app.dependency_overrides[get_db] = _per_request_session
    previous_enabled = limiter.enabled
    limiter.enabled = False
    client = AsyncClient(transport=ASGITransport(app=app), base_url="https://test")
    try:
        async with observer.connect() as conn:
            current = await conn.scalar(sa.text("SELECT current_database()"))
            assert current == "packly_e2e"
            deadlocks = await conn.scalar(
                sa.text(
                    "SELECT deadlocks FROM pg_stat_database WHERE datname = 'packly_e2e'"
                )
            )
        yield Rig(req, blocker, observer, client, deadlocks_before=deadlocks or 0)
    finally:
        await client.aclose()
        app.dependency_overrides.clear()
        limiter.enabled = previous_enabled
        await req.dispose()
        await blocker.dispose()
        async with observer.connect() as conn:
            leftover = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = 'packly_e2e'"
                    " AND application_name IN (:a, :b) AND pid <> pg_backend_pid()"
                ),
                {"a": REQ, "b": BLOCKER},
            )
        await observer.dispose()
        assert leftover == 0, "request or blocker backends left connected"
        assert await _test_db_audit_count() == audit_before, (
            "packly_test audit_events changed"
        )


# ───────────────────────── scenario plumbing ─────────────────────────
async def _setup(rig: Rig, roles: dict[str, MembershipType]):
    """One organization with the given members; returns (org_id, ids, tokens).
    Committed on a setup session that is closed before the scenario starts."""
    ids: dict[str, uuid.UUID] = {}
    tokens: dict[str, str] = {}
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        org = Organizations(name=f"Conc {uuid.uuid4().hex[:6]}", type=OrgType.buyer)
        db.add(org)
        await db.flush()
        for name, role in roles.items():
            n = uuid.uuid4().int % 10**8
            user = await UserRepository(db).create_user(
                phone=f"+2011{n:08d}",
                name=f"Conc {name}",
                email=f"conc{uuid.uuid4().hex[:10]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            db.add(Memberships(user_id=user.id, organization_id=org.id, role=role))
            ids[name] = user.id
        org_id = org.id
        await db.commit()
        for name, user_id in ids.items():
            tokens[name] = (await SessionService(db).login(user_id)).access_token
    return org_id, ids, tokens


async def _wait_for_both_on_the_lock(rig: Rig, blocker_pid: int) -> list:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    rows: list = []
    async with rig.observer.connect() as conn:
        while loop.time() < deadline:
            rows = list(
                (
                    await conn.execute(
                        sa.text(
                            "SELECT pid, pg_blocking_pids(pid) AS blockers"
                            " FROM pg_stat_activity"
                            " WHERE datname = 'packly_e2e'"
                            " AND application_name = :app"
                            " AND wait_event_type = 'Lock'"
                            " AND query ILIKE '%FROM organizations%FOR UPDATE%'"
                        ),
                        {"app": REQ},
                    )
                ).all()
            )
            if len(rows) == 2:
                return rows
            await asyncio.sleep(POLL_SECONDS)
    pytest.fail(f"expected exactly 2 request backends waiting on the lock, saw {rows}")


def _assert_waiting_on_the_organization_lock(rows: list, blocker_pid: int) -> None:
    pids = {r.pid for r in rows}
    assert len(pids) == 2
    for row in rows:
        allowed = {blocker_pid} | (pids - {row.pid})
        assert row.blockers, f"backend {row.pid} reports no blocker"
        assert set(row.blockers) <= allowed, (row.pid, row.blockers, allowed)
    assert any(blocker_pid in r.blockers for r in rows), "none blocked by the blocker"


@dataclass(frozen=True)
class Op:
    actor: str
    method: str
    path: str  # formatted with org and the ids
    body: dict | None = None


def _render(op: Op, org_id, ids) -> tuple[str, str, dict | None]:
    url = op.path.format(org=org_id, **{k: v for k, v in ids.items()})
    body = None
    if op.body is not None:
        body = {
            k: (str(ids[v[1:]]) if isinstance(v, str) and v.startswith("@") else v)
            for k, v in op.body.items()
        }
    return op.method, url, body


async def _state(rig: Rig, org_id):
    async with rig.observer.connect() as conn:
        owners = set(
            (
                await conn.scalars(
                    sa.text(
                        "SELECT user_id FROM memberships"
                        " WHERE organization_id = :o AND role = 'owner'"
                    ),
                    {"o": org_id},
                )
            ).all()
        )
        events = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM audit_events WHERE organization_id = :o"
                " AND action <> 'organization.created'"
            ),
            {"o": org_id},
        )
    return owners, events


def _outcome(r) -> int | tuple[int, str]:
    if r.status_code >= 400:
        return (r.status_code, r.json()["code"])
    return r.status_code


async def _run(
    rig: Rig,
    roles: dict[str, MembershipType],
    first: Op,
    second: Op,
    valid: list[tuple[tuple, set[str], int]],
) -> None:
    org_id, ids, tokens = await _setup(rig, roles)
    async with rig.blocker.connect() as block:
        await block.begin()
        blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
        await block.execute(
            sa.text("SELECT id FROM organizations WHERE id = :o FOR UPDATE"),
            {"o": org_id},
        )

        async def _send(op: Op):
            method, url, body = _render(op, org_id, ids)
            return await rig.client.request(
                method, url, json=body, headers=bearer(tokens[op.actor])
            )

        tasks = [asyncio.create_task(_send(first)), asyncio.create_task(_send(second))]
        try:
            rows = await _wait_for_both_on_the_lock(rig, blocker_pid)
            _assert_waiting_on_the_organization_lock(rows, blocker_pid)
        finally:
            await block.rollback()  # the blocker changed nothing
        responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)

    for r in responses:
        assert r.status_code < 500, r.text
    pair = (_outcome(responses[0]), _outcome(responses[1]))
    owners, events = await _state(rig, org_id)
    named_owners = {name for name, uid in ids.items() if uid in owners}
    observed = (pair, named_owners, events)
    assert observed in valid, f"outcome {observed} not in {valid}"


OWNER, MEMBER, VIEWER = (
    MembershipType.owner,
    MembershipType.member,
    MembershipType.viewer,
)
P_MEMBER = "/v1/organizations/{org}/members/{%s}"
TRANSFER = "/v1/organizations/{org}/ownership-transfers"


def _member(target: str) -> str:
    return P_MEMBER % target


def _transfer(actor: str, target: str, previous: str) -> Op:
    return Op(
        actor,
        "POST",
        TRANSFER,
        {"target_user_id": f"@{target}", "previous_owner": previous},
    )


NOT_FOUND = (404, "not_found")
MEMBER_NOT_FOUND = (404, "member_not_found")
FORBIDDEN = (403, "forbidden")
LAST_OWNER = (409, "last_owner")


# ───────────────────────── design 10.7, one test per row ─────────────────────────
async def test_c1_owners_demote_each_other(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER},
        Op("A", "PATCH", _member("B"), {"role": "member"}),
        Op("B", "PATCH", _member("A"), {"role": "member"}),
        [((200, FORBIDDEN), {"A"}, 1), ((FORBIDDEN, 200), {"B"}, 1)],
    )


async def test_c1b_owners_demote_themselves(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER},
        Op("A", "PATCH", _member("A"), {"role": "member"}),
        Op("B", "PATCH", _member("B"), {"role": "member"}),
        [((200, LAST_OWNER), {"B"}, 1), ((LAST_OWNER, 200), {"A"}, 1)],
    )


async def test_c2_owners_remove_each_other(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER},
        Op("A", "DELETE", _member("B")),
        Op("B", "DELETE", _member("A")),
        [((204, NOT_FOUND), {"A"}, 1), ((NOT_FOUND, 204), {"B"}, 1)],
    )


async def test_c3_leave_against_demotion(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER},
        Op("A", "DELETE", _member("A")),
        Op("B", "PATCH", _member("A"), {"role": "member"}),
        [((204, MEMBER_NOT_FOUND), {"B"}, 1), ((204, 200), {"B"}, 2)],
    )


async def test_c4_transfer_against_removal_of_the_target(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER, "C": MEMBER},
        _transfer("A", "C", "member"),
        Op("B", "DELETE", _member("C")),
        [((MEMBER_NOT_FOUND, 204), {"A", "B"}, 1), ((200, 204), {"B"}, 2)],
    )


async def test_c5a_sole_owner_double_transfer_stepping_down(rig):
    await _run(
        rig,
        {"A": OWNER, "C": MEMBER, "D": MEMBER},
        _transfer("A", "C", "member"),
        _transfer("A", "D", "member"),
        [((200, FORBIDDEN), {"C"}, 1), ((FORBIDDEN, 200), {"D"}, 1)],
    )


async def test_c5b_control_double_transfer_keeping_ownership(rig):
    await _run(
        rig,
        {"A": OWNER, "C": MEMBER, "D": MEMBER},
        _transfer("A", "C", "keep_owner"),
        _transfer("A", "D", "keep_owner"),
        [((200, 200), {"A", "C", "D"}, 2)],
    )


async def test_c5c_mixed_double_transfer(rig):
    await _run(
        rig,
        {"A": OWNER, "C": MEMBER, "D": MEMBER},
        _transfer("A", "C", "keep_owner"),
        _transfer("A", "D", "member"),
        [((200, 200), {"C", "D"}, 2), ((FORBIDDEN, 200), {"D"}, 1)],
    )


async def test_c6_sole_owner_leaves_twice(rig):
    await _run(
        rig,
        {"A": OWNER, "M": MEMBER},
        Op("A", "DELETE", _member("A")),
        Op("A", "DELETE", _member("A")),
        [((LAST_OWNER, LAST_OWNER), {"A"}, 0)],
    )


async def test_c7_member_leaves_while_owner_removes(rig):
    await _run(
        rig,
        {"A": OWNER, "M": MEMBER},
        Op("M", "DELETE", _member("M")),
        Op("A", "DELETE", _member("M")),
        [((204, MEMBER_NOT_FOUND), {"A"}, 1), ((NOT_FOUND, 204), {"A"}, 1)],
    )


async def test_c8_mutual_step_down_transfers(rig):
    await _run(
        rig,
        {"A": OWNER, "B": OWNER},
        _transfer("A", "B", "member"),
        _transfer("B", "A", "member"),
        [((200, 200), {"A"}, 2), ((200, 200), {"B"}, 2)],
    )


async def test_zz_no_deadlock_was_recorded(rig):
    """Runs last in the module: PostgreSQL's deadlock counter for packly_e2e
    is unchanged after every scenario (stats are flushed asynchronously, so
    this polls briefly; any deadlock would also have been a 500 above)."""
    await asyncio.sleep(1.5)
    async with rig.observer.connect() as conn:
        await conn.execute(sa.text("SELECT pg_stat_clear_snapshot()"))
        deadlocks = await conn.scalar(
            sa.text(
                "SELECT deadlocks FROM pg_stat_database WHERE datname = 'packly_e2e'"
            )
        )
    assert (deadlocks or 0) == rig.deadlocks_before
