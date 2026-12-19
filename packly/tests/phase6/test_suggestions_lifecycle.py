"""Phase 6A.5, Tier 2 (``e2e_db``): the suggestions route with real sessions.

Decision record A-9 (E5, E6′, E7, E11, T-LIFE L6 option (a)); plan v2 3.4
and 3.5; G-Design review 1.2 and 1.3. The real ``get_db`` and the real
dependencies run against the disposable ``packly_e2e`` database (as in
``test_request_lifecycle.py``); nothing is overridden but the session
factory's bind:

* ``req1``: a pool of exactly one connection, so reuse is deterministic
  (T-LIFE L3, L4, L5, L6);
* ``req4``: a pool of four, for concurrent requests (E5).

Covered here:

* the successful path against the Python oracle (``rules.suggest`` on an
  independent read of the tables) and the directory's own entries;
* the RFQ states, compared with invite's answers;
* read-only: no commit, only SELECT/SET statements, the READ ONLY
  transaction, every table's row count unchanged;
* T-LIFE L1 to L6, including the conditional bound of A-9.11 for a
  cancelled request (no write, slot and connection released, the backend
  ends within the 2000 ms statement timeout while the blocking lock is still
  held, no leaked backend);
* E5: of L + 1 simultaneous requests exactly L are admitted; the refused
  one uses no quota;
* T-SNAP: one snapshot for the RFQ read, the matcher and the entries, with a
  self-check that the test detects a missing snapshot.

Waits are on ``pg_stat_activity`` states with a bounded deadline, never on
sleeps.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from packly.core import user_limits
from packly.core.config import get_settings
from packly.core.db import engine as app_engine
from packly.core.db import get_db, sessionlocal
from packly.core.ratelimit import limiter
from packly.core.redis import redis_client
from packly.core.tls import database_connect_args
from packly.main import app
from packly.modules.catalog.models import Factory
from packly.modules.identity.models import Memberships, MembershipType, Organizations
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from packly.modules.sourcing import directory_service
from packly.modules.sourcing.matching import query, rules, service
from tests.identity.auth_helpers import bearer
from tests.phase6.test_matching_sql import (
    BAG,
    BOX,
    BUYER,
    CAIRO,
    CAKE,
    GIZA,
    KRAFT,
    LEGACY,
    PET,
    RFQ,
    SHOE,
    cap,
    derived,
    factory,
    item,
    org_of,
    read_world,
    world,
    write_world,
)
from tests.test_e2e_lifecycle import E2E_URL, GUARD, _prepare

pytestmark = pytest.mark.e2e_db

REQ, SEED, BLOCKER, OBSERVER, WRITER = (
    "packly_sugg_req",
    "packly_sugg_seed",
    "packly_sugg_blocker",
    "packly_sugg_observer",
    "packly_sugg_writer",
)
WAIT_SECONDS = 10.0
POLL_SECONDS = 0.02
TIMEOUT_S = service.STATEMENT_TIMEOUT_MS / 1000
# How long after the 2000 ms statement timeout a cancelled request's backend
# may still be seen: the cancellation's own delivery and the observer's
# polling. A-9.11 requires the end "within the documented bound".
SLACK_S = 1.0

# Factories by role (organization numbers in the world).
STRONG, PARTIAL, LEGACY_MOQ, UNLISTED, FAR, CONFLICT, INVITED = 1, 2, 3, 4, 5, 6, 7
SNAP_F, SNAP_G, SNAP_H, SNAP_I, SNAP_J = 11, 12, 13, 14, 15


# ───────────────────────── recorder ─────────────────────────


@dataclass
class Recorder:
    events: list[str] = field(default_factory=list)

    def add(self, name: str) -> None:
        self.events.append(name)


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
    async def asgi(scope, receive, send):
        async def traced_send(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                rec.add("response_sent")

        await app(scope, receive, traced_send)

    return asgi


# ───────────────────────── the world ─────────────────────────

ITEMS = (
    item(1, packaging=BOX, product_type=CAKE, material=KRAFT, quantity="1000"),
    item(2, packaging=BAG, product_type=SHOE, material=PET, quantity="50"),
)


def _snap(n: int) -> Any:
    return factory(n, [cap(100 + n, product_type=CAKE, materials=(KRAFT,))])


WORLD = world(
    ITEMS,
    [
        factory(
            STRONG,
            [
                cap(1, product_type=CAKE, materials=(KRAFT,)),
                cap(2, packaging=BAG, product_type=SHOE, materials=(PET,), moq=10),
            ],
        ),
        factory(PARTIAL, [cap(3, product_type=None, materials=())]),
        factory(LEGACY_MOQ, [cap(4, product_type=CAKE, archive=LEGACY)]),
        factory(UNLISTED, [cap(5, product_type=CAKE)], unlisted="not_opted_in"),
        factory(FAR, [cap(6, product_type=CAKE)], governorate=GIZA),
        factory(CONFLICT, [cap(7, product_type=CAKE)], conflict=True),
        factory(INVITED, [cap(8, product_type=CAKE)], invitations=("pending",)),
        factory(8, [cap(9, offering="service")]),
        factory(  # line 1 below the minimum, line 2 covered
            9,
            [
                cap(10, product_type=CAKE, moq=5000),
                cap(11, packaging=BAG, product_type=SHOE, materials=(PET,), moq=10),
            ],
        ),
        *(_snap(n) for n in (SNAP_F, SNAP_G, SNAP_H, SNAP_I, SNAP_J)),
    ],
    delivery=CAIRO,
    label="suggestions-e2e",
)


@dataclass
class Rig:
    req1: AsyncEngine
    req4: AsyncEngine
    seed: AsyncEngine
    blocker: AsyncEngine
    observer: AsyncEngine
    writer: AsyncEngine
    rec: Recorder
    client: AsyncClient
    tokens: dict[str, str]
    users: dict[str, uuid.UUID]
    rfqs: dict[str, uuid.UUID]

    def h(self, who: str) -> dict[str, str]:
        return bearer(self.tokens[who])

    def url(self, rfq: str = "open", org: uuid.UUID = BUYER) -> str:
        return f"/v1/organizations/{org}/rfqs/{self.rfqs[rfq]}/factory-suggestions"


def _named(name: str, **kwargs: Any) -> AsyncEngine:
    return create_async_engine(
        E2E_URL,
        poolclass=NullPool,
        connect_args={"server_settings": {"application_name": name}},
        **kwargs,
    )


def _request_engine(pool_size: int) -> AsyncEngine:
    settings = get_settings()
    connect_args = database_connect_args(settings)
    connect_args["server_settings"] = {
        **connect_args.get("server_settings", {}),
        "application_name": REQ,
    }
    return create_async_engine(
        E2E_URL,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=5,
        connect_args=connect_args,
    )


async def _publish(db: AsyncSession, rfq_id: uuid.UUID, *, past: bool = False) -> None:
    await db.execute(
        sa.text(
            "UPDATE rfqs SET status = 'published', packaging_type_id = :p,"
            " target_delivery_date = current_date + 30,"
            " published_at = clock_timestamp() - interval '3 hours',"
            " quote_deadline = clock_timestamp() + "
            + ("interval '-1 hour'" if past else "interval '2 days'")
            + " WHERE id = :i"
        ),
        {"p": BOX, "i": rfq_id},
    )


async def _extra_rfq(db: AsyncSession, buyer: uuid.UUID, label: str) -> uuid.UUID:
    rfq_id = derived(RFQ, f"state:{label}")
    await db.execute(
        sa.text(
            "INSERT INTO rfqs (id, buyer_org_id, title, delivery_governorate_id)"
            " VALUES (:i, :b, :t, :g)"
        ),
        {"i": rfq_id, "b": buyer, "t": f"State {label}", "g": CAIRO},
    )
    return rfq_id


async def _seed(engine: AsyncEngine) -> tuple[dict, dict, dict]:
    async with AsyncSession(engine, expire_on_commit=False) as db:
        await write_world(db, WORLD)
        await _publish(db, RFQ)
        rfqs = {"open": RFQ}
        rfqs["draft"] = await _extra_rfq(db, BUYER, "draft")
        rfqs["past"] = await _extra_rfq(db, BUYER, "past")
        await _publish(db, rfqs["past"], past=True)
        rfqs["cancelled"] = await _extra_rfq(db, BUYER, "cancelled")
        rfqs["closed"] = await _extra_rfq(db, BUYER, "closed")
        for name in ("cancelled", "closed"):
            await _publish(db, rfqs[name])
        await db.execute(
            sa.text(
                "UPDATE rfqs SET status = 'cancelled', cancelled_at = clock_timestamp(),"
                " cancel_reason = 'budget' WHERE id = :i"
            ),
            {"i": rfqs["cancelled"]},
        )
        await db.execute(
            sa.text(
                "UPDATE rfqs SET status = 'closed', closed_at = clock_timestamp(),"
                " close_reason = 'manual' WHERE id = :i"
            ),
            {"i": rfqs["closed"]},
        )
        other = Organizations(name=f"Other buyer {uuid.uuid4().hex[:6]}", type="buyer")
        db.add(other)
        await db.flush()
        rfqs["other"] = await _extra_rfq(db, other.id, "other")
        await _publish(db, rfqs["other"])
        rfqs["missing"] = uuid.uuid4()

        users: dict[str, uuid.UUID] = {}
        roles = {
            "owner": (BUYER, MembershipType.owner),
            "member": (BUYER, MembershipType.member),
            "member2": (BUYER, MembershipType.member),
            "member3": (BUYER, MembershipType.member),
            "viewer": (BUYER, MembershipType.viewer),
            "other": (other.id, MembershipType.owner),
        }
        for name, (org_id, role) in roles.items():
            n = uuid.uuid4().int % 10**8
            user = await UserRepository(db).create_user(
                phone=f"+2013{n:08d}",
                name=f"Sugg {name}",
                email=f"sugg{uuid.uuid4().hex[:10]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            db.add(Memberships(user_id=user.id, organization_id=org_id, role=role))
            users[name] = user.id
        await db.commit()
        tokens = {
            name: (await SessionService(db).login(uid)).access_token
            for name, uid in users.items()
        }
    return rfqs, users, tokens


@pytest.fixture(scope="module")
async def rig() -> AsyncIterator[Rig]:
    prepared = _prepare()
    if prepared.returncode != 0:
        pytest.fail(f"prepare failed (exit {prepared.returncode}): {prepared.stderr}")
    req1, req4 = _request_engine(1), _request_engine(4)
    seed, blocker = _named(SEED), _named(BLOCKER)
    observer = _named(OBSERVER, isolation_level="AUTOCOMMIT")
    writer = _named(WRITER, isolation_level="AUTOCOMMIT")
    rec = Recorder()
    _instrument(req1, rec)
    _instrument(req4, rec)

    assert get_db not in app.dependency_overrides
    original_bind = sessionlocal.kw["bind"]
    assert original_bind is app_engine
    settings = get_settings()
    flag_before = settings.factory_suggestions_enabled
    settings.factory_suggestions_enabled = True
    limiter_before = limiter.enabled
    limiter.enabled = False  # per-IP limits are not under test
    sessionlocal.configure(bind=req1)
    rfqs, users, tokens = await _seed(seed)
    client = AsyncClient(
        transport=ASGITransport(app=_traced(rec), raise_app_exceptions=False),
        base_url="https://test",
        headers={"Origin": "https://test", "X-Packly-CSRF": "1"},
    )
    try:
        yield Rig(
            req1,
            req4,
            seed,
            blocker,
            observer,
            writer,
            rec,
            client,
            tokens,
            users,
            rfqs,
        )
    finally:
        await client.aclose()
        sessionlocal.configure(bind=original_bind)
        settings.factory_suggestions_enabled = flag_before
        limiter.enabled = limiter_before
        await _clear_quota(users)
        for engine in (req1, req4, seed, blocker, writer):
            await engine.dispose()
        async with observer.connect() as conn:
            leftover = await conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = 'packly_e2e'"
                    " AND application_name IN (:a, :b, :c, :d)"
                ),
                {"a": REQ, "b": SEED, "c": BLOCKER, "d": WRITER},
            )
        await observer.dispose()
        assert sessionlocal.kw["bind"] is app_engine
        assert leftover == 0, "suggestion backends left connected"
        # A closed backend can stay in pg_stat_activity briefly, and the next
        # module's prepare refuses while any session is on packly_e2e (seen
        # once in CI). Leave none: wait, bounded, over the maintenance db.
        remaining = await _sessions_after_close()
        assert remaining == [], f"sessions left on packly_e2e: {remaining}"


async def _sessions_after_close() -> list[str]:
    maint = create_async_engine(
        GUARD.database_url, poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        names: list[str] = []
        for _ in range(50):  # up to ~5 s
            async with maint.connect() as conn:
                rows = await conn.scalars(
                    sa.text(
                        "SELECT application_name FROM pg_stat_activity"
                        " WHERE datname = 'packly_e2e'"
                    )
                )
                names = list(rows)
            if not names:
                break
            await asyncio.sleep(0.1)
        return names
    finally:
        await maint.dispose()


async def _clear_quota(users: dict[str, uuid.UUID]) -> None:
    keys = []
    for uid in users.values():
        async for k in redis_client.scan_iter(match=f"ul:*:{uid}:*"):
            keys.append(k)
    if keys:
        await redis_client.delete(*keys)


@pytest.fixture(autouse=True)
async def _fresh(rig: Rig, request) -> AsyncIterator[None]:
    assert get_db not in app.dependency_overrides
    assert service.SLOTS.in_use == 0
    sessionlocal.configure(bind=rig.req1)
    rig.rec.events.clear()
    await _clear_quota(rig.users)
    yield
    sessionlocal.configure(bind=rig.req1)
    print(f"SUGG {request.node.name}: {' > '.join(rig.rec.events)}")
    assert service.SLOTS.in_use == 0, "a request left its slot taken"


# ───────────────────────── observations ─────────────────────────


async def _backends(rig: Rig) -> list[sa.Row]:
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


async def _wait_for_lock_waits(rig: Rig, count: int) -> list[int]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    while loop.time() < deadline:
        waiting = [b.pid for b in await _backends(rig) if b.wait_event_type == "Lock"]
        if len(waiting) >= count:
            return waiting
        await asyncio.sleep(POLL_SECONDS)
    pytest.fail(f"{count} request(s) never waited on the blocker's lock")


async def _assert_returned_clean(engine: AsyncEngine, rig: Rig) -> None:
    """Nothing checked out; every request backend idle; a pooled connection
    carries the application defaults (T-LIFE L4)."""
    assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
    for b in await _backends(rig):
        assert b.state == "idle", await _backends(rig)
    settings = get_settings()
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                sa.text(
                    "SELECT current_setting('transaction_isolation') AS iso,"
                    " current_setting('transaction_read_only') AS ro,"
                    " current_setting('statement_timeout') AS st"
                )
            )
        ).one()
        await conn.rollback()
    assert row.iso == "read committed"
    assert row.ro == "off"
    assert row.st == f"{settings.db_statement_timeout_ms // 1000}s"


async def _row_counts(rig: Rig) -> dict[str, int]:
    async with rig.observer.connect() as conn:
        tables = (
            await conn.execute(
                sa.text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                    " ORDER BY tablename"
                )
            )
        ).scalars()
        out = {}
        for t in list(tables):
            out[t] = await conn.scalar(sa.text(f'SELECT count(*) FROM "{t}"'))
        out["rfqs:versions"] = await conn.scalar(
            sa.text("SELECT coalesce(sum(version), 0) FROM rfqs")
        )
        return out


async def _quota_count(rig: Rig, who: str) -> int:
    (key,) = user_limits.keys_for(service.QUOTA_ACTION, rig.users[who], service.QUOTA)
    return int(await redis_client.get(key) or 0)


@pytest.fixture
def lock_capabilities(rig: Rig):
    """Hold ACCESS EXCLUSIVE on ``capabilities``: the matcher (and only the
    matcher: the RFQ read does not touch it) waits on it."""

    async def hold() -> Any:
        conn = await rig.blocker.connect()
        await conn.execute(sa.text("LOCK TABLE capabilities IN ACCESS EXCLUSIVE MODE"))
        return conn

    return hold


# ───────────────────────── the successful path ─────────────────────────


async def test_suggestions_equal_the_oracle_and_the_directory_entries(rig: Rig):
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text
    body = r.json()

    async with AsyncSession(rig.seed) as db:
        oracle_rfq, factories = await read_world(db, RFQ, BUYER)
        expected = rules.suggest(oracle_rfq, factories, limit=service.MAX_LIMIT)
        item_ids: dict[int, uuid.UUID] = dict(
            (
                await db.execute(
                    sa.text("SELECT position, id FROM rfq_items WHERE rfq_id = :r"),
                    {"r": RFQ},
                )
            )
            .tuples()
            .all()
        )
        entries = {}
        for e in expected:
            org, prof = (
                await db.execute(
                    sa.select(Organizations, Factory)
                    .join(Factory, Factory.org_id == Organizations.id)
                    .where(Organizations.id == e.organization_id)
                )
            ).one()
            entries[e.organization_id] = (
                await directory_service._entry(db, org, prof)
            ).model_dump(mode="json")
        version = await db.scalar(
            sa.text("SELECT version FROM rfqs WHERE id = :r"), {"r": RFQ}
        )

    assert body["rfq_version"] == version
    assert body["generated_at"]
    got = [uuid.UUID(s["factory"]["organization_id"]) for s in body["suggestions"]]
    assert got == [e.organization_id for e in expected]
    included = set(got)
    for excluded in (UNLISTED, FAR, CONFLICT, INVITED, 8):
        assert org_of(excluded) not in included, excluded
    assert {org_of(n) for n in (STRONG, PARTIAL, LEGACY_MOQ, 9)} <= included
    assert any(s["summary"]["below_minimum"] for s in body["suggestions"])
    for s, e in zip(body["suggestions"], expected, strict=True):
        assert s["factory"] == entries[e.organization_id]
        assert s["summary"] == {
            "rfq_items": len(e.items),
            "covered": e.covered,
            "specified_coverage": e.k1,
            "untyped_coverage": e.u,
            "blank_coverage": e.b,
            "confirmed": e.confirmed,
            "below_minimum": e.below_minimum,
            "not_matched": e.not_matched,
        }
        assert s["items"] == [
            {
                "item_id": str(item_ids[i.position]),
                "fit": i.fit,
                "product_type": i.product_type,
                "material": i.material,
                "moq": i.moq,
            }
            for i in e.items
        ]
    # The limit applies after the ranking.
    r = await rig.client.get(rig.url() + "?limit=2", headers=rig.h("member"))
    assert [s["factory"]["organization_id"] for s in r.json()["suggestions"]] == [
        str(o) for o in got[:2]
    ]


async def test_one_snapshot_transaction_in_the_documented_order(rig: Rig, monkeypatch):
    """T-LIFE L3 and L4 (G-Design 1.2): the guard's SELECT, the rollback,
    then SET TRANSACTION and SET LOCAL first; inside: repeatable read, read
    only, 2 s; afterwards the pooled connection is back at its defaults."""
    seen: dict[str, str] = {}
    original = service._build_entries

    async def spy(db, org_ids):
        for name in (
            "transaction_isolation",
            "transaction_read_only",
            "statement_timeout",
        ):
            seen[name] = await db.scalar(sa.text(f"SHOW {name}"))
        return await original(db, org_ids)

    monkeypatch.setattr(service, "_build_entries", spy)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text
    assert seen == {
        "transaction_isolation": "repeatable read",
        "transaction_read_only": "on",
        "statement_timeout": "2s",
    }
    ev = rig.rec.events
    assert ev.count("commit") == 0, ev
    first_rollback = ev.index("rollback")
    before, after = ev[:first_rollback], ev[first_rollback + 1 :]
    # Authentication, membership, then the E11 guard: three reads.
    assert [e for e in before if e.startswith("sql:")] == ["sql:SELECT"] * 3, ev
    sql_after = [e for e in after if e.startswith("sql:")]
    assert sql_after[:2] == ["sql:SET", "sql:SET"], ev
    # The matcher is one SELECT with common table expressions (WITH).
    assert set(sql_after[2:]) <= {"sql:SELECT", "sql:SHOW", "sql:WITH"}, ev
    # One connection at a time: released by the rollback, procured again.
    assert ev.count("checkout") == 2 and ev.count("checkin") == 2, ev
    assert ev[-2:] == ["rollback", "checkin"] or ev[-3:] == [
        "response_sent",
        "rollback",
        "checkin",
    ], ev
    await _assert_returned_clean(rig.req1, rig)
    # A write on the same pooled connection succeeds (T-LIFE L4).
    r = await rig.client.patch(
        f"/v1/organizations/{BUYER}",
        json={"name": f"Buyer renamed {uuid.uuid4().hex[:6]}"},
        headers=rig.h("owner"),
    )
    assert r.status_code == 200, r.text
    await _assert_returned_clean(rig.req1, rig)


async def test_the_request_writes_nothing(rig: Rig):
    before = await _row_counts(rig)
    for who in ("member", "owner"):
        r = await rig.client.get(rig.url(), headers=rig.h(who))
        assert r.status_code == 200, r.text
    assert await _row_counts(rig) == before
    statements = {e for e in rig.rec.events if e.startswith("sql:")}
    assert statements <= {"sql:SELECT", "sql:SET", "sql:WITH"}, statements
    assert "commit" not in rig.rec.events


# ───────────────────────── RFQ states (as invite) ─────────────────────────


@pytest.mark.parametrize(
    ("rfq", "status", "code"),
    [
        ("draft", 409, "rfq_not_published"),
        ("past", 409, "rfq_not_published"),  # published, deadline passed, unrecorded
        ("cancelled", 409, "rfq_not_published"),
        ("closed", 409, "rfq_not_published"),
        ("other", 404, "not_found"),  # another buyer's RFQ
        ("missing", 404, "not_found"),
    ],
)
async def test_rfq_states_are_refused_as_invite_refuses_them(
    rig: Rig, rfq, status, code
):
    r = await rig.client.get(rig.url(rfq), headers=rig.h("member"))
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    invite = await rig.client.post(
        f"/v1/organizations/{BUYER}/rfqs/{rig.rfqs[rfq]}/invitations",
        json={"factory_org_ids": [str(org_of(STRONG))]},
        headers=rig.h("member") | {"Idempotency-Key": uuid.uuid4().hex},
    )
    assert (invite.status_code, invite.json()["code"]) == (status, code), invite.text
    await _assert_returned_clean(rig.req1, rig)


# ───────────────────────── T-LIFE L1, L2, L5 ─────────────────────────


async def test_l1_access_still_applies_with_real_sessions(rig: Rig):
    for headers, status in (
        ({"Authorization": "Bearer invalid"}, 401),
        (rig.h("viewer"), 403),
        (rig.h("other"), 404),
    ):
        r = await rig.client.get(rig.url(), headers=headers)
        assert r.status_code == status, r.text
        await _assert_returned_clean(rig.req1, rig)
    assert "sql:SET" not in rig.rec.events  # refused before the snapshot


async def test_l2_a_write_before_the_snapshot_trips_the_guard_and_is_lost(
    rig: Rig, monkeypatch
):
    """E11: a (simulated) dependency that writes makes the request fail
    instead of having its write silently discarded; nothing is committed."""
    original = service._compute
    name = f"Guarded {uuid.uuid4().hex[:6]}"

    async def writing_dependency(db, ctx, rfq_id, limit):
        await db.execute(
            sa.text("UPDATE organizations SET name = :n WHERE id = :o"),
            {"n": name, "o": BUYER},
        )
        return await original(db, ctx, rfq_id, limit)

    monkeypatch.setattr(service, "_compute", writing_dependency)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert (r.status_code, r.json()["code"]) == (500, "internal_error"), r.text
    assert "commit" not in rig.rec.events
    assert "sql:SET" not in rig.rec.events  # the guard refused before the rollback
    async with rig.observer.connect() as conn:
        stored = await conn.scalar(
            sa.text("SELECT name FROM organizations WHERE id = :o"), {"o": BUYER}
        )
    assert stored != name
    await _assert_returned_clean(rig.req1, rig)


async def test_l5_a_failure_in_the_matcher_is_a_500_and_leaves_nothing_behind(
    rig: Rig, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("injected matcher failure")

    monkeypatch.setattr(query, "suggestions", broken)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert (r.status_code, r.json()["code"]) == (500, "internal_error"), r.text
    await _assert_returned_clean(rig.req1, rig)
    monkeypatch.undo()
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text


async def test_l5_the_statement_timeout_is_a_503_with_retry_after(
    rig: Rig, lock_capabilities
):
    blocker = await lock_capabilities()
    loop = asyncio.get_running_loop()
    try:
        started = loop.time()
        r = await rig.client.get(rig.url(), headers=rig.h("member"))
        elapsed = loop.time() - started
    finally:
        await blocker.rollback()
        await blocker.close()
    assert r.status_code == 503, r.text
    assert r.json()["code"] == "suggestions_unavailable"
    assert r.headers["Retry-After"] == "2"
    # Ended by the 2 s statement timeout, not the 5 s lock timeout.
    assert TIMEOUT_S <= elapsed < get_settings().db_lock_timeout_ms / 1000, elapsed
    print(f"[timeout] request ended after {elapsed:.3f} s")
    await _assert_returned_clean(rig.req1, rig)


# ───────────────────────── T-LIFE L6 (A-9.11) ─────────────────────────


async def test_l6_a_cancelled_request_frees_everything_and_its_query_ends_in_time(
    rig: Rig, lock_capabilities
):
    """A-9.11's conditions, each asserted: no write; the slot released; the
    pool connection released; the backend's query ends within the 2000 ms
    statement timeout although the blocking lock is still held (so the
    timeout, not the lock, ends it); no backend left behind."""
    before = await _row_counts(rig)
    blocker = await lock_capabilities()
    loop = asyncio.get_running_loop()
    try:
        task = asyncio.create_task(rig.client.get(rig.url(), headers=rig.h("member")))
        (pid,) = await _wait_for_lock_waits(rig, 1)
        waiting_seen = loop.time()  # the statement started before this
        assert service.SLOTS.in_use == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Released at once, while the lock is still held.
        assert service.SLOTS.in_use == 0
        assert rig.req1.pool.checkedout() == 0  # type: ignore[attr-defined]
        assert "commit" not in rig.rec.events
        assert "response_sent" not in rig.rec.events
        # The backend ends within the bound, the lock still held.
        deadline = waiting_seen + TIMEOUT_S + SLACK_S
        gone_at = None
        while loop.time() < deadline:
            if not any(b.pid == pid for b in await _backends(rig)):
                gone_at = loop.time()
                break
            await asyncio.sleep(POLL_SECONDS)
        lock_still_held = (
            await blocker.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_locks l JOIN pg_class c ON c.oid ="
                    " l.relation WHERE c.relname = 'capabilities' AND l.granted"
                    " AND l.mode = 'AccessExclusiveLock' AND l.pid = pg_backend_pid()"
                )
            )
            == 1
        )
    finally:
        await blocker.rollback()
        await blocker.close()
    assert lock_still_held
    assert gone_at is not None, (
        f"backend {pid} still present {TIMEOUT_S + SLACK_S} s after its query"
        " was seen waiting: the A-9.11 bound is not met"
    )
    print(
        f"[cancel] backend {pid} ended {gone_at - waiting_seen:.3f} s after it"
        " was seen waiting (bound 2.000 s + 1.000 s slack)"
    )
    assert await _row_counts(rig) == before
    # Nothing left: no request backend but idle pooled ones; the pool works.
    await _assert_returned_clean(rig.req1, rig)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text


# ───────────────────────── E5: L + 1 simultaneous ─────────────────────────


async def test_of_l_plus_one_simultaneous_requests_exactly_l_are_admitted(
    rig: Rig, lock_capabilities
):
    sessionlocal.configure(bind=rig.req4)
    who = ("member", "member2", "member3")
    assert service.SLOT_LIMIT + 1 == len(who)
    blocker = await lock_capabilities()
    try:
        tasks = [
            asyncio.create_task(rig.client.get(rig.url(), headers=rig.h(w)))
            for w in who
        ]
        await _wait_for_lock_waits(rig, service.SLOT_LIMIT)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + WAIT_SECONDS
        while sum(t.done() for t in tasks) < 1 and loop.time() < deadline:
            await asyncio.sleep(POLL_SECONDS)
        refused = [(w, t.result()) for w, t in zip(who, tasks, strict=True) if t.done()]
        assert len(refused) == 1, refused
        assert service.SLOTS.in_use == service.SLOT_LIMIT
        assert len(await _wait_for_lock_waits(rig, service.SLOT_LIMIT)) == (
            service.SLOT_LIMIT
        )
    finally:
        await blocker.rollback()
        await blocker.close()
    responses = dict(zip(who, await asyncio.gather(*tasks), strict=True))
    (refused_who, r) = refused[0]
    assert r.status_code == 503 and r.json()["code"] == "suggestions_unavailable"
    assert r.headers["Retry-After"] == "2"
    assert await _quota_count(rig, refused_who) == 0  # a busy refusal is free
    admitted = [w for w in who if w != refused_who]
    for w in admitted:
        assert responses[w].status_code == 200, responses[w].text
        assert await _quota_count(rig, w) == 1
    await _assert_returned_clean(rig.req4, rig)


# ───────────────────────── T-SNAP ─────────────────────────


async def _write(rig: Rig, sql: str, **params: Any) -> None:
    """One committed change on the independent writer (autocommit)."""
    async with rig.writer.connect() as conn:
        await conn.execute(sa.text(sql), params)


def _entry(body: dict, n: int) -> dict | None:
    for s in body["suggestions"]:
        if s["factory"]["organization_id"] == str(org_of(n)):
            return s
    return None


async def test_t_snap_changes_committed_before_the_entries_are_not_seen(
    rig: Rig, monkeypatch
):
    """Plan v2 3.4: renaming F, unlisting F, deleting F's materials and
    inviting G, each committed (the writer is never blocked) between the
    matcher and the entries, are all invisible to this response."""
    first = await rig.client.get(rig.url(), headers=rig.h("member"))
    before_f = _entry(first.json(), SNAP_F)
    assert before_f is not None and _entry(first.json(), SNAP_G) is not None
    assert before_f["items"][0]["material"] == "confirmed"
    old_name = before_f["factory"]["name"]
    seen: dict[str, str] = {}
    original = service._build_entries

    async def spy(db, org_ids):
        f, g = org_of(SNAP_F), org_of(SNAP_G)
        await _write(
            rig, "UPDATE organizations SET name = 'Renamed F' WHERE id = :o", o=f
        )
        await _write(
            rig,
            "UPDATE factories SET rfq_listing = false,"
            " rfq_listing_changed_at = clock_timestamp() WHERE org_id = :o",
            o=f,
        )
        await _write(
            rig,
            "DELETE FROM capability_values WHERE list = 'material' AND"
            " capability_id IN (SELECT c.id FROM capabilities c JOIN factories p"
            " ON p.id = c.factory_id WHERE p.org_id = :o)",
            o=f,
        )
        await _write(
            rig,
            "INSERT INTO rfq_invitations (id, rfq_id, buyer_org_id, factory_org_id,"
            " status, invited_at) VALUES (:i, :r, :b, :o, 'pending', clock_timestamp())",
            i=uuid.uuid4(),
            r=RFQ,
            b=BUYER,
            o=g,
        )
        for name in ("transaction_isolation", "transaction_read_only"):
            seen[name] = await db.scalar(sa.text(f"SHOW {name}"))
        return await original(db, org_ids)

    monkeypatch.setattr(service, "_build_entries", spy)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text
    f = _entry(r.json(), SNAP_F)
    assert f is not None and f["factory"]["name"] == old_name
    assert f["items"] == before_f["items"]  # statuses from before the change
    assert f["factory"]["capabilities"] == before_f["factory"]["capabilities"]
    assert _entry(r.json(), SNAP_G) is not None
    assert seen == {
        "transaction_isolation": "repeatable read",
        "transaction_read_only": "on",
    }

    monkeypatch.undo()
    after = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert after.status_code == 200, after.text
    assert _entry(after.json(), SNAP_F) is None  # unlisted
    assert _entry(after.json(), SNAP_G) is None  # invited


async def test_t_snap_the_rfq_read_and_the_matcher_share_the_snapshot(
    rig: Rig, monkeypatch
):
    """A change committed after the RFQ read and before the matcher runs is
    not seen by the matcher either."""
    original = query.suggestions
    h, i = org_of(SNAP_H), org_of(SNAP_I)
    first = await rig.client.get(rig.url(), headers=rig.h("member"))
    old_h = _entry(first.json(), SNAP_H)
    assert old_h is not None and _entry(first.json(), SNAP_I) is not None
    changed: list[bool] = []

    def late_change(*args, **kwargs):
        # Built after the RFQ read; the writer commits before it executes.
        changed.append(True)
        return original(*args, **kwargs)

    async def commit_changes(db, org_ids):
        return await original_entries(db, org_ids)

    original_entries = service._build_entries
    monkeypatch.setattr(query, "suggestions", late_change)
    original_db_clock = service.clock.db_clock

    async def clock_then_change(db):
        now = await original_db_clock(db)  # after the RFQ read
        await _write(
            rig, "UPDATE organizations SET name = 'Renamed H' WHERE id = :o", o=h
        )
        await _write(
            rig,
            "UPDATE factories SET rfq_listing = false,"
            " rfq_listing_changed_at = clock_timestamp() WHERE org_id = :o",
            o=i,
        )
        return now

    monkeypatch.setattr(service.clock, "db_clock", clock_then_change)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text
    assert changed
    assert _entry(r.json(), SNAP_I) is not None  # the matcher still saw it listed
    h_now = _entry(r.json(), SNAP_H)
    assert h_now is not None and h_now["factory"]["name"] == old_h["factory"]["name"]


async def test_t_snap_detects_a_missing_snapshot(rig: Rig, monkeypatch):
    """Self-check (plan v2 3.4 mutation check): with READ COMMITTED instead
    of the snapshot, the same interleaving shows the NEW name, so the
    T-SNAP assertions above would fail."""
    j = org_of(SNAP_J)
    statement_timeout = (
        f"SET LOCAL statement_timeout = '{service.STATEMENT_TIMEOUT_MS}ms'"
    )

    async def read_committed(db):
        await db.rollback()
        await db.execute(sa.text(statement_timeout))

    original = service._build_entries

    async def spy(db, org_ids):
        await _write(
            rig, "UPDATE organizations SET name = 'Renamed J' WHERE id = :o", o=j
        )
        return await original(db, org_ids)

    monkeypatch.setattr(service, "begin_snapshot", read_committed)
    monkeypatch.setattr(service, "_build_entries", spy)
    r = await rig.client.get(rig.url(), headers=rig.h("member"))
    assert r.status_code == 200, r.text
    entry = _entry(r.json(), SNAP_J)
    assert entry is not None and entry["factory"]["name"] == "Renamed J"
