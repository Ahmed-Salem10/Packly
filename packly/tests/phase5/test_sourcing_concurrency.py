"""Phase 5, Steps 5.2 and 5.3: sourcing writes under real concurrency (test
plan C-01–C-06, C-08–C-13; the award cases of C-09 and C-12 in 5.3).

The Phase 2 rig: real HTTP requests on their own connections to
``packly_e2e`` with real commits. A blocker holds a row lock that every
contender takes early in the global order (architecture 4.1); an observer
waits until every request backend is waiting on a lock the blocker (or the
other request) holds, then the blocker lets go. The outcome must be one of
the serial outcomes, with no 5xx and no deadlock.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/phase5/test_sourcing_concurrency.py
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg  # type: ignore[import-untyped]
import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packly.core.redis import redis_client
from packly.modules.catalog.models import Factory, FactoryKind
from packly.modules.catalog.vocabulary.models import VocabularyValue
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from packly.modules.sourcing import clock, closing, quotation_service, rfq_service
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.models import Rfq
from packly.modules.verification.models import VerificationGrant
from tests import test_members_concurrency
from tests.identity.auth_helpers import bearer
from tests.phase5.conftest import draft_body, rfq_body
from tests.test_invitations_concurrency import _invite_row
from tests.test_members_concurrency import REQ, Rig, _outcome

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db

WAIT_SECONDS = 10.0
POLL_SECONDS = 0.02
ADMIN = "/v1/admin/verification"


# ───────────────────────── setup ─────────────────────────


async def _user(db, org_id, role, email=None) -> uuid.UUID:
    n = uuid.uuid4().int % 10**8
    user = await UserRepository(db).create_user(
        phone=f"+2016{n:08d}",
        name="Conc sourcing",
        email=email or f"concs{uuid.uuid4().hex[:10]}@example.com",
        email_verified_at=datetime.now(UTC),
    )
    if org_id is not None:
        db.add(Memberships(user_id=user.id, organization_id=org_id, role=role))
    await db.flush()
    return user.id


class World:
    def __init__(self):
        self.orgs: dict[str, uuid.UUID] = {}
        self.users: dict[str, uuid.UUID] = {}
        self.h: dict[str, dict[str, str]] = {}
        self.vocab: dict[str, uuid.UUID] = {}

    def key(self, who: str) -> dict[str, str]:
        return self.h[who] | {"Idempotency-Key": uuid.uuid4().hex}

    def rfqs(self) -> str:
        return f"/v1/organizations/{self.orgs['b']}/rfqs"

    def fac(self, org="f") -> str:
        return f"/v1/organizations/{self.orgs[org]}/rfq-invitations"


async def _world(
    rig: Rig,
    *,
    staff: bool = False,
    buyer_email: str | None = None,
    factories: tuple[str, ...] = ("f",),
):
    w = World()
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        rows = await db.execute(
            select(VocabularyValue.list_name, VocabularyValue.code, VocabularyValue.id)
        )
        w.vocab = {f"{lst}:{code}": vid for lst, code, vid in rows}
        suffix = uuid.uuid4().hex[:6]
        for name, kind in (("b", OrgType.buyer),) + tuple(
            (f, OrgType.factory) for f in factories
        ):
            org = Organizations(name=f"Conc {name} {suffix}", type=kind)
            db.add(org)
            await db.flush()
            w.orgs[name] = org.id
        w.users["b_owner"] = await _user(db, w.orgs["b"], MembershipType.owner)
        w.users["b_member"] = await _user(
            db, w.orgs["b"], MembershipType.member, buyer_email
        )
        for f in factories:
            w.users[f"{f}_owner"] = await _user(db, w.orgs[f], MembershipType.owner)
            w.users[f"{f}_member"] = await _user(db, w.orgs[f], MembershipType.member)
        if staff:
            staff_org = await db.scalar(
                select(Organizations.id).where(Organizations.type == OrgType.staff)
            )
            if staff_org is None:
                org = Organizations(name="Packly staff", type=OrgType.staff)
                db.add(org)
                await db.flush()
                staff_org = org.id
            w.users["staff"] = await _user(db, staff_org, MembershipType.member)
        for f in factories:
            db.add(
                Factory(
                    org_id=w.orgs[f],
                    name=f"Conc factory {f}",
                    wa_phone=f"+2010{uuid.uuid4().int % 10**8:08d}",
                    kind=FactoryKind.factory,
                    governorate_id=w.vocab["governorate:cairo"],
                    rfq_listing=True,
                )
            )
            grant = VerificationGrant(
                organization_id=w.orgs[f], kind="migrated", granted_seq=1
            )
            db.add(grant)
            await db.flush()
            await db.execute(
                sa.update(Organizations)
                .where(Organizations.id == w.orgs[f])
                .values(
                    verified=True, verification_grant_id=grant.id, verification_seq=1
                )
            )
        await db.commit()
        for name, uid in w.users.items():
            w.h[name] = bearer((await SessionService(db).login(uid)).access_token)
    return w


async def _ok(r, status=200) -> dict:
    assert r.status_code == status, r.text
    return r.json()


async def _published(rig: Rig, w: World) -> dict:
    rfq = await _ok(
        await rig.client.post(
            w.rfqs(), json=rfq_body(w.vocab), headers=w.key("b_member")
        ),
        201,
    )
    return await _ok(
        await rig.client.post(
            f"{w.rfqs()}/{rfq['id']}/publish",
            json={"version": rfq["version"]},
            headers=w.h["b_owner"],
        )
    )


async def _invited(rig: Rig, w: World, rfq: dict, org: str = "f") -> str:
    [inv] = await _ok(
        await rig.client.post(
            f"{w.rfqs()}/{rfq['id']}/invitations",
            json={"factory_org_ids": [str(w.orgs[org])]},
            headers=w.key("b_member"),
        ),
        201,
    )
    return inv["id"]


async def _drafted(rig: Rig, w: World, rfq: dict, org: str = "f") -> tuple[str, dict]:
    inv_id = await _invited(rig, w, rfq, org)
    await _ok(
        await rig.client.post(
            f"{w.fac(org)}/{inv_id}/accept",
            json={"version": 1},
            headers=w.h[f"{org}_member"],
        )
    )
    q = await _ok(
        await rig.client.put(
            f"{w.fac(org)}/{inv_id}/quotation/draft",
            json=draft_body(rfq),
            headers=w.h[f"{org}_member"],
        )
    )
    return inv_id, q


async def _cleanup(w: World) -> None:
    keys = []
    for uid in w.users.values():
        async for k in redis_client.scan_iter(match=f"ul:*:{uid}:*"):
            keys.append(k)
    if keys:
        await redis_client.delete(*keys)


async def _count(rig: Rig, statement: str, **params):
    async with rig.observer.connect() as conn:
        return await conn.scalar(sa.text(statement), params)


# ───────────────────────── the race ─────────────────────────


async def _waiting(rig: Rig, blocker_pid: int, n: int) -> None:
    """Until ``n`` request backends wait on a lock held by the blocker or by
    one of the other contenders."""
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
                            " FROM pg_stat_activity WHERE datname = 'packly_e2e'"
                            " AND application_name = :app AND wait_event_type = 'Lock'"
                        ),
                        {"app": REQ},
                    )
                ).all()
            )
            if len(rows) == n:
                pids = {r.pid for r in rows}
                for row in rows:
                    assert set(row.blockers) <= {blocker_pid} | (pids - {row.pid})
                assert any(blocker_pid in r.blockers for r in rows)
                return
            await asyncio.sleep(POLL_SECONDS)
    pytest.fail(f"expected {n} request backends waiting on the lock, saw {rows}")


async def _race(rig: Rig, lock_sql: str, params: dict, *calls) -> list:
    """Hold ``lock_sql`` on the blocker, start every call, wait until all
    wait, release; the responses in call order."""
    async with rig.blocker.connect() as block:
        await block.begin()
        blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
        await block.execute(sa.text(lock_sql), params)

        async def _send(call):
            method, url, body, headers = call
            return await rig.client.request(method, url, json=body, headers=headers)

        tasks = [asyncio.create_task(_send(c)) for c in calls]
        try:
            await _waiting(rig, blocker_pid, len(calls))
        finally:
            await block.rollback()
        responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)
    for r in responses:
        assert r.status_code < 500, r.text
    return [_outcome(r) for r in responses]


LOCK_RFQ = "SELECT id FROM rfqs WHERE id = :i FOR UPDATE"
LOCK_ORG = "SELECT id FROM organizations WHERE id = :i FOR UPDATE"


async def _no_new_deadlocks(rig: Rig) -> None:
    deadlocks = await _count(
        rig, "SELECT deadlocks FROM pg_stat_database WHERE datname = 'packly_e2e'"
    )
    assert (deadlocks or 0) == rig.deadlocks_before


# ───────────────────────── scenarios ─────────────────────────


async def test_c04_two_invites_of_one_factory(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        body = {"factory_org_ids": [str(w.orgs["f"])]}
        url = f"{w.rfqs()}/{rfq['id']}/invitations"
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            ("POST", url, body, w.key("b_member")),
            ("POST", url, body, w.key("b_owner")),
        )
        assert sorted(outcomes, key=str) == sorted(
            [201, (409, "invitation_exists")], key=str
        ), outcomes
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM rfq_invitations WHERE rfq_id = :r",
                r=uuid.UUID(rfq["id"]),
            )
            == 1
        )
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c05_two_submits_of_one_draft(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        url = f"{w.fac()}/{inv_id}/quotation/submit"
        body = {"version": q["version"]}
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            ("POST", url, body, w.key("f_owner")),
            ("POST", url, body, w.key("f_owner")),
        )
        assert 200 in outcomes, outcomes
        assert any(
            o in ((409, "quotation_no_draft"), (409, "version_mismatch"))
            for o in outcomes
        ), outcomes
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM quotation_revisions WHERE quotation_id = :q"
                " AND status = 'submitted'",
                q=uuid.UUID(q["id"]),
            )
            == 1
        )
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c08_revoke_against_submit(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            (
                "POST",
                f"{w.rfqs()}/{rfq['id']}/invitations/{inv_id}/revoke",
                {"version": 2, "reason": "requirements_changed"},
                w.h["b_member"],
            ),
            (
                "POST",
                f"{w.fac()}/{inv_id}/quotation/submit",
                {"version": q["version"]},
                w.key("f_owner"),
            ),
        )
        revoke, submit = outcomes
        if revoke == 200:  # the revoke went first: the draft went with it
            assert submit == (404, "not_found") or submit[0] == 404, outcomes
        else:
            assert revoke == (409, "invitation_has_quotation"), outcomes
            assert submit == 200, outcomes
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c10_two_draft_saves_with_one_version(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        url = f"{w.fac()}/{inv_id}/quotation/draft"
        body = draft_body(rfq, version=q["version"])
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            ("PUT", url, body, w.h["f_member"]),
            ("PUT", url, body, w.h["f_owner"]),
        )
        assert sorted(outcomes, key=str) == sorted(
            [200, (409, "version_mismatch")], key=str
        ), outcomes
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c09_staff_revoke_against_invite(rig):
    w = await _world(rig, staff=True)
    try:
        rfq = await _published(rig, w)
        outcomes = await _race(
            rig,
            LOCK_ORG,
            {"i": w.orgs["f"]},
            (
                "POST",
                f"{ADMIN}/organizations/{w.orgs['f']}/revoke",
                {"reason": "fraud"},
                w.h["staff"],
            ),
            (
                "POST",
                f"{w.rfqs()}/{rfq['id']}/invitations",
                {"factory_org_ids": [str(w.orgs["f"])]},
                w.key("b_member"),
            ),
        )
        revoke, invite = outcomes
        assert revoke == 200, outcomes
        invited = await _count(
            rig,
            "SELECT count(*) FROM rfq_invitations WHERE rfq_id = :r",
            r=uuid.UUID(rfq["id"]),
        )
        if invite == 201:  # committed before the revocation
            assert invited == 1
        else:
            assert invite == (409, "factory_not_eligible"), outcomes
            assert invited == 0
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c12_buyer_member_joins_factory_against_invite(rig):
    email = f"concj{uuid.uuid4().hex[:10]}@example.com"
    w = await _world(rig, buyer_email=email)
    try:
        rfq = await _published(rig, w)
        identity_invitation = await _invite_row(rig, w.orgs["f"], email)
        outcomes = await _race(
            rig,
            LOCK_ORG,
            {"i": w.orgs["f"]},
            (
                "POST",
                f"/v1/me/invitations/{identity_invitation}/accept",
                None,
                w.h["b_member"],
            ),
            (
                "POST",
                f"{w.rfqs()}/{rfq['id']}/invitations",
                {"factory_org_ids": [str(w.orgs["f"])]},
                w.key("b_owner"),
            ),
        )
        join, invite = outcomes
        assert join == 200, outcomes
        assert invite in (201, (409, "conflict_of_interest")), outcomes
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def _set_deadline(rig: Rig, rfq_id: str, seconds_ahead: float) -> datetime:
    """Move a published RFQ's deadline close (the freeze trigger forbids it
    to the application; the test does it as the table owner)."""
    async with rig.blocker.connect() as conn:
        await conn.begin()
        await conn.execute(sa.text("ALTER TABLE rfqs DISABLE TRIGGER rfqs_freeze"))
        deadline = await conn.scalar(
            sa.text(
                "UPDATE rfqs SET published_at = clock_timestamp() - interval '1 hour',"
                " quote_deadline = clock_timestamp() + make_interval(secs => :s)"
                " WHERE id = :i RETURNING quote_deadline"
            ),
            {"i": uuid.UUID(rfq_id), "s": seconds_ahead},
        )
        await conn.execute(sa.text("ALTER TABLE rfqs ENABLE TRIGGER rfqs_freeze"))
        await conn.commit()
    return deadline


async def _sleep_until(when: datetime) -> None:
    await asyncio.sleep(max(0.0, (when - datetime.now(UTC)).total_seconds()))


@pytest.mark.parametrize("blocker_closes", [False, True])
async def test_c11_deadline_through_a_lock_wait(rig, blocker_closes):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        deadline = await _set_deadline(rig, rfq["id"], 1.5)
        async with rig.blocker.connect() as block:
            await block.begin()
            blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
            await block.execute(sa.text(LOCK_RFQ), {"i": uuid.UUID(rfq["id"])})
            task = asyncio.create_task(
                rig.client.post(
                    f"{w.fac()}/{inv_id}/quotation/submit",
                    json={"version": q["version"]},
                    headers=w.key("f_owner"),
                )
            )
            try:
                await _waiting(rig, blocker_pid, 1)
                await _sleep_until(deadline + timedelta(seconds=0.5))
                if blocker_closes:
                    session = AsyncSession(bind=block, expire_on_commit=False)
                    row = await session.get(Rfq, uuid.UUID(rfq["id"]))
                    assert row is not None
                    now = await session.scalar(sa.text("SELECT clock_timestamp()"))
                    assert await rfq_service.record_due_close(session, row, now)
                    await session.flush()
                    await block.commit()
                else:
                    await block.rollback()
            except BaseException:
                if block.in_transaction():
                    await block.rollback()
                raise
            r = await asyncio.wait_for(task, timeout=30)
        expected = "rfq_not_published" if blocker_closes else "deadline_passed"
        assert _outcome(r) == (409, expected), r.text
        submitted = await _count(
            rig,
            "SELECT count(*) FROM quotation_revisions WHERE quotation_id = :q"
            " AND status = 'submitted'",
            q=uuid.UUID(q["id"]),
        )
        assert submitted == 0
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c03_submit_at_the_deadline_while_the_job_runs(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        deadline = await _set_deadline(rig, rfq["id"], 1.0)
        await _sleep_until(deadline - timedelta(milliseconds=20))

        class _Ctx:
            sessions = async_sessionmaker(rig.req, expire_on_commit=False)

        submit = asyncio.create_task(
            rig.client.post(
                f"{w.fac()}/{inv_id}/quotation/submit",
                json={"version": q["version"]},
                headers=w.key("f_owner"),
            )
        )
        await _sleep_until(deadline)
        await closing.close_due(_Ctx(), closing.NoPayload())  # type: ignore[arg-type]
        r = await asyncio.wait_for(submit, timeout=30)
        assert r.status_code == 200 or _outcome(r) in (
            (409, "deadline_passed"),
            (409, "rfq_not_published"),
        ), r.text
        # Whatever the order: the RFQ ends closed and every submission
        # precedes the deadline by the database clock.
        await closing.close_due(_Ctx(), closing.NoPayload())  # type: ignore[arg-type]
        status = await _count(
            rig, "SELECT status FROM rfqs WHERE id = :i", i=uuid.UUID(rfq["id"])
        )
        assert status == "closed"
        late = await _count(
            rig,
            "SELECT count(*) FROM quotation_revisions qr JOIN rfqs r ON r.id = qr.rfq_id"
            " WHERE qr.rfq_id = :i AND qr.submitted_at >= r.quote_deadline",
            i=uuid.UUID(rfq["id"]),
        )
        assert late == 0
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


# ─────────── the deadline passing between the check and the write ───────────


class _Spy:
    """Records every call of the submit-window predicate and its result."""

    def __init__(self):
        self.calls: list[tuple[IntegrityError, bool]] = []
        self.real = quotation_service._is_submit_window_refusal

    def __call__(self, error, rfq_id):
        result = self.real(error, rfq_id)
        self.calls.append((error, result))
        return result


async def _submit_after_the_deadline(
    rig: Rig, w: World, rfq: dict, inv_id: str, version: int, monkeypatch
) -> tuple[object, _Spy]:
    """Submit while the service sees a clock before the deadline and the
    database (the submit trigger's ``clock_timestamp()``) is past it.

    Deterministic: the deadline is moved 5 s into the past, and only the
    service's clock read (``clock.db_clock``, taken after the locks) is
    replaced by one second before it. No sleeps, no timing luck."""
    deadline = await _set_deadline(rig, rfq["id"], -5.0)

    async def before_deadline(_session):
        return deadline - timedelta(seconds=1)

    spy = _Spy()
    with monkeypatch.context() as patch:
        patch.setattr(clock, "db_clock", before_deadline)
        patch.setattr(quotation_service, "_is_submit_window_refusal", spy)
        r = await rig.client.post(
            f"{w.fac()}/{inv_id}/quotation/submit",
            json={"version": version},
            headers=w.key("f_owner"),
        )
    return r, spy


def _assert_real_deadline_refusal(spy: _Spy) -> None:
    """N3: the predicate saw the real driver error once and accepted it."""
    assert len(spy.calls) == 1, spy.calls
    error, result = spy.calls[0]
    assert result is True
    assert error.orig is not None
    cause = error.orig.__cause__
    assert isinstance(cause, asyncpg.exceptions.CheckViolationError)
    assert cause.sqlstate == "23514"
    assert cause.message.endswith("is not open for quotations")


async def _quotation_state(rig: Rig, quotation_id: str):
    async with rig.observer.connect() as conn:
        q = (
            await conn.execute(
                sa.text(
                    "SELECT status, version, current_revision_id FROM quotations"
                    " WHERE id = :q"
                ),
                {"q": uuid.UUID(quotation_id)},
            )
        ).one()
        revisions = {
            str(row.id): (row.status, row.submitted_at, row.superseded_at)
            for row in await conn.execute(
                sa.text(
                    "SELECT id, status, submitted_at, superseded_at"
                    " FROM quotation_revisions WHERE quotation_id = :q"
                ),
                {"q": uuid.UUID(quotation_id)},
            )
        }
        audits = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM audit_events WHERE target_id = :q"
                " AND action = 'quotation.submitted'"
            ),
            {"q": uuid.UUID(quotation_id)},
        )
        notices = await conn.scalar(
            sa.text(
                "SELECT count(*) FROM notifications WHERE kind IN"
                " ('rfq.quotation_submitted', 'rfq.quotation_revised')"
                " AND data->>'quotation_id' = :q"
            ),
            {"q": quotation_id},
        )
    return (q.status, q.version, q.current_revision_id), revisions, audits, notices


async def test_c03b_deadline_passes_between_check_and_write(rig, monkeypatch):
    """D1: the service check passes, the trigger refuses: 409
    ``deadline_passed`` (never 500), and nothing of the submission remains."""
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        before = await _quotation_state(rig, q["id"])
        r, spy = await _submit_after_the_deadline(
            rig, w, rfq, inv_id, q["version"], monkeypatch
        )
        assert _outcome(r) == (409, "deadline_passed"), r.text
        _assert_real_deadline_refusal(spy)
        after = await _quotation_state(rig, q["id"])
        assert after == before
        (status, _, current), revisions, audits, notices = after
        assert (status, current) == ("draft", None)
        assert [s for s, _, _ in revisions.values()] == ["draft"]
        assert all(submitted is None for _, submitted, _ in revisions.values())
        assert (audits, notices) == (0, 0)
        assert (
            await _count(
                rig, "SELECT status FROM rfqs WHERE id = :i", i=uuid.UUID(rfq["id"])
            )
            == "published"
        )
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c03b_revision_after_the_deadline_keeps_the_previous_offer(
    rig, monkeypatch
):
    """D1b: a revision refused this way leaves the previous submitted revision
    current: its supersede (flushed earlier in the transaction) rolls back."""
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _submitted(rig, w, rfq)
        previous = q["current_revision"]["id"]
        draft = await _ok(
            await rig.client.post(
                f"{w.fac()}/{inv_id}/quotation/draft/from-current",
                json={"version": q["version"]},
                headers=w.h["f_member"],
            )
        )
        new_revision = draft["draft"]["id"]
        before = await _quotation_state(rig, q["id"])
        r, spy = await _submit_after_the_deadline(
            rig, w, rfq, inv_id, draft["version"], monkeypatch
        )
        assert _outcome(r) == (409, "deadline_passed"), r.text
        _assert_real_deadline_refusal(spy)
        after = await _quotation_state(rig, q["id"])
        assert after == before
        (status, _, current), revisions, audits, _notices = after
        assert (status, str(current)) == ("submitted", previous)
        assert revisions[previous][0] == "submitted"
        assert revisions[previous][2] is None  # not superseded
        assert revisions[new_revision][:2] == ("draft", None)
        assert audits == 1  # the first submission only (notices: as before)
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c03b_other_submit_trigger_refusals_stay_internal_errors(
    rig, monkeypatch
):
    """N1: the same trigger's other check violations are bugs, not a closed
    window: the original error propagates unchanged (a 500)."""
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _drafted(rig, w, rfq)
        draft_id = q["draft"]["id"]
        async with rig.blocker.connect() as conn:
            await conn.begin()
            await conn.execute(
                sa.text(
                    # Every row constraint still holds (tax and total follow
                    # the subtotal); only the trigger's line sum disagrees.
                    "UPDATE quotation_revisions SET"
                    " items_subtotal = items_subtotal + 1,"
                    " tax_amount = round((items_subtotal + 1 + charges_total)"
                    " * tax_rate_percent / 100, 2),"
                    " total = items_subtotal + 1 + charges_total"
                    " + round((items_subtotal + 1 + charges_total)"
                    " * tax_rate_percent / 100, 2)"
                    " WHERE id = :d"
                ),
                {"d": uuid.UUID(draft_id)},
            )
            await conn.commit()
        spy = _Spy()
        monkeypatch.setattr(quotation_service, "_is_submit_window_refusal", spy)
        with pytest.raises(IntegrityError) as raised:
            await rig.client.post(
                f"{w.fac()}/{inv_id}/quotation/submit",
                json={"version": q["version"]},
                headers=w.key("f_owner"),
            )
        assert "sums do not match" in str(raised.value.orig)
        assert len(spy.calls) == 1 and spy.calls[0][1] is False
        assert spy.calls[0][0] is raised.value  # re-raised as is
        assert (await _quotation_state(rig, q["id"]))[0][0] == "draft"
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


# ───────────────────────── Step 5.3: the award ─────────────────────────


async def _submitted(rig: Rig, w: World, rfq: dict, org: str = "f") -> tuple[str, dict]:
    inv_id, q = await _drafted(rig, w, rfq, org)
    q = await _ok(
        await rig.client.post(
            f"{w.fac(org)}/{inv_id}/quotation/submit",
            json={"version": q["version"]},
            headers=w.key(f"{org}_owner"),
        )
    )
    return inv_id, q


async def _closed(rig: Rig, w: World, rfq: dict) -> dict:
    return await _ok(
        await rig.client.post(
            f"{w.rfqs()}/{rfq['id']}/close",
            json={"version": rfq["version"]},
            headers=w.h["b_owner"],
        )
    )


def _award_call(w: World, rfq: dict, q: dict, version: int, headers=None):
    return (
        "POST",
        f"{w.rfqs()}/{rfq['id']}/award",
        {
            "quotation_id": q["id"],
            "revision_id": q["current_revision"]["id"],
            "version": version,
        },
        headers or w.key("b_owner"),
    )


async def _orders(rig: Rig, rfq: dict) -> int:
    return await _count(
        rig, "SELECT count(*) FROM orders WHERE rfq_id = :r", r=uuid.UUID(rfq["id"])
    )


async def test_c01_two_awards_of_different_quotations(rig):
    w = await _world(rig, factories=("f", "g"))
    try:
        rfq = await _published(rig, w)
        _, qf = await _submitted(rig, w, rfq, "f")
        _, qg = await _submitted(rig, w, rfq, "g")
        closed = await _closed(rig, w, rfq)
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            _award_call(w, rfq, qf, closed["version"]),
            _award_call(w, rfq, qg, closed["version"]),
        )
        assert sorted(outcomes, key=str) == sorted(
            [201, (409, "award_exists")], key=str
        ), outcomes
        assert await _orders(rig, rfq) == 1
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM rfq_awards WHERE rfq_id = :r",
                r=uuid.UUID(rfq["id"]),
            )
            == 1
        )
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


@pytest.mark.parametrize("due", [True, False])
async def test_c02_award_against_a_new_revision(rig, due):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _submitted(rig, w, rfq)
        draft = await _ok(
            await rig.client.post(
                f"{w.fac()}/{inv_id}/quotation/draft/from-current",
                json={"version": q["version"]},
                headers=w.h["f_member"],
            )
        )
        if due:  # published, deadline passed: the award records the close
            await _set_deadline(rig, rfq["id"], -60)
        current = await _ok(
            await rig.client.get(f"{w.rfqs()}/{rfq['id']}", headers=w.h["b_owner"])
        )
        award, submit = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            _award_call(w, rfq, q, current["version"]),
            (
                "POST",
                f"{w.fac()}/{inv_id}/quotation/submit",
                {"version": draft["version"]},
                w.key("f_owner"),
            ),
        )
        awarded = await _count(
            rig,
            "SELECT revision_id FROM rfq_awards WHERE rfq_id = :r",
            r=uuid.UUID(rfq["id"]),
        )
        if due:
            assert award == 201, (award, submit)
            assert submit in (
                (409, "deadline_passed"),
                (409, "rfq_not_published"),
            ), (award, submit)
            assert str(awarded) == q["current_revision"]["id"]
        else:  # still open: never an award, the new revision stands
            assert award == (409, "rfq_not_closed"), (award, submit)
            assert submit == 200, (award, submit)
            assert awarded is None
        # Never an award of a superseded revision.
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM rfq_awards a JOIN quotation_revisions r"
                " ON r.id = a.revision_id WHERE a.rfq_id = :r"
                " AND r.status <> 'submitted'",
                r=uuid.UUID(rfq["id"]),
            )
            == 0
        )
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c06_award_retried_with_the_same_key(rig):
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        _, q = await _submitted(rig, w, rfq)
        closed = await _closed(rig, w, rfq)
        headers = w.key("b_owner")
        call = _award_call(w, rfq, q, closed["version"], headers)
        outcomes = await _race(rig, LOCK_RFQ, {"i": uuid.UUID(rfq["id"])}, call, call)
        assert 201 in outcomes, outcomes
        assert all(o in (201, (409, "idempotency_in_progress")) for o in outcomes), (
            outcomes
        )
        assert await _orders(rig, rfq) == 1
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c09_staff_revoke_against_award(rig):
    w = await _world(rig, staff=True)
    try:
        rfq = await _published(rig, w)
        _, q = await _submitted(rig, w, rfq)
        closed = await _closed(rig, w, rfq)
        revoke, award = await _race(
            rig,
            LOCK_ORG,
            {"i": w.orgs["f"]},
            (
                "POST",
                f"{ADMIN}/organizations/{w.orgs['f']}/revoke",
                {"reason": "fraud"},
                w.h["staff"],
            ),
            _award_call(w, rfq, q, closed["version"]),
        )
        assert revoke == 200, (revoke, award)
        if award == 201:  # committed before the revocation
            assert await _orders(rig, rfq) == 1
        else:
            assert award == (409, "factory_not_verified"), (revoke, award)
            assert await _orders(rig, rfq) == 0
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c12_buyer_member_joins_factory_against_award(rig):
    email = f"concj{uuid.uuid4().hex[:10]}@example.com"
    w = await _world(rig, buyer_email=email)
    try:
        rfq = await _published(rig, w)
        _, q = await _submitted(rig, w, rfq)
        closed = await _closed(rig, w, rfq)
        identity_invitation = await _invite_row(rig, w.orgs["f"], email)
        join, award = await _race(
            rig,
            LOCK_ORG,
            {"i": w.orgs["f"]},
            (
                "POST",
                f"/v1/me/invitations/{identity_invitation}/accept",
                None,
                w.h["b_member"],
            ),
            _award_call(w, rfq, q, closed["version"]),
        )
        assert join == 200, (join, award)
        assert award in (201, (409, "conflict_of_interest")), (join, award)
        assert await _orders(rig, rfq) == (1 if award == 201 else 0)
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


@pytest.mark.parametrize("target", ["previous", "new"])
async def test_c13_award_right_after_the_deadline_during_a_submission(rig, target):
    """A submission whose clock read precedes the deadline still holds the
    RFQ share lock when the deadline passes; an award arriving then waits
    for it (its RFQ lock is exclusive), records the close, and sees the new
    revision: it may award that one, never the one it supersedes."""
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        inv_id, q = await _submitted(rig, w, rfq)
        draft = await _ok(
            await rig.client.post(
                f"{w.fac()}/{inv_id}/quotation/draft/from-current",
                json={"version": q["version"]},
                headers=w.h["f_member"],
            )
        )
        new_revision = draft["draft"]["id"]
        deadline = await _set_deadline(rig, rfq["id"], 1.5)
        version = (
            await _ok(
                await rig.client.get(f"{w.rfqs()}/{rfq['id']}", headers=w.h["b_owner"])
            )
        )["version"]
        ctx = SideContext(
            user_id=w.users["f_owner"],
            org_id=w.orgs["f"],
            role=MembershipType.owner,
            org_type=OrgType.factory,
        )
        async with rig.blocker.connect() as block:
            await block.begin()
            blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
            session = AsyncSession(bind=block, expire_on_commit=False)
            try:
                # The submission does all its work before the deadline ...
                await quotation_service.submit(
                    session, ctx, uuid.UUID(inv_id), draft["version"]
                )
                await session.flush()
                assert datetime.now(UTC) < deadline
                # ... and is still committing when the deadline passes.
                await _sleep_until(deadline + timedelta(seconds=0.3))
                target_q = q
                if target == "new":
                    target_q = q | {"current_revision": {"id": new_revision}}
                task = asyncio.create_task(
                    rig.client.post(
                        f"{w.rfqs()}/{rfq['id']}/award",
                        json={
                            "quotation_id": q["id"],
                            "revision_id": target_q["current_revision"]["id"],
                            "version": version,
                        },
                        headers=w.key("b_owner"),
                    )
                )
                await _waiting(rig, blocker_pid, 1)
                await block.commit()
            except BaseException:
                if block.in_transaction():
                    await block.rollback()
                raise
            r = await asyncio.wait_for(task, timeout=30)
        assert r.status_code < 500, r.text
        if target == "new":
            assert r.status_code == 201, r.text
            awarded = await _count(
                rig,
                "SELECT revision_id FROM rfq_awards WHERE rfq_id = :r",
                r=uuid.UUID(rfq["id"]),
            )
            assert str(awarded) == new_revision
        else:
            assert _outcome(r) == (409, "revision_superseded"), r.text
            assert await _orders(rig, rfq) == 0
        # The submission counts (before the deadline by the database clock).
        # A successful award recorded the close; a refused one rolled it back
        # with everything else, and the closing job records it (OP-03).
        late = await _count(
            rig,
            "SELECT count(*) FROM quotation_revisions qr JOIN rfqs r ON r.id = qr.rfq_id"
            " WHERE qr.rfq_id = :i AND qr.submitted_at >= r.quote_deadline",
            i=uuid.UUID(rfq["id"]),
        )
        assert late == 0
        closes = await _count(
            rig,
            "SELECT count(*) FROM audit_events WHERE target_id = :i"
            " AND action = 'rfq.closed'",
            i=uuid.UUID(rfq["id"]),
        )
        assert closes == (1 if target == "new" else 0)
        if target == "previous":
            # The close is not lost: the closing job records it exactly once.

            class _Ctx:
                sessions = async_sessionmaker(rig.req, expire_on_commit=False)

            await closing.close_due(_Ctx(), closing.NoPayload())  # type: ignore[arg-type]
            closes = await _count(
                rig,
                "SELECT count(*) FROM audit_events WHERE target_id = :i"
                " AND action = 'rfq.closed'",
                i=uuid.UUID(rfq["id"]),
            )
            assert closes == 1
            status = await _count(
                rig, "SELECT status FROM rfqs WHERE id = :i", i=uuid.UUID(rfq["id"])
            )
            assert status == "closed"
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)
