"""Reminder correctness fix: deadline reminders under real concurrency and
real job-runtime failures (test plan D2–D5, S1–S6).

The Phase 2 rig (see ``test_sourcing_concurrency``): real commits in
``packly_e2e``, the competing transaction held open on the blocker
connection, and an observer that proves the reminder waits on it
(``pg_blocking_pids``) before the blocker commits. The worker cases run the
real :class:`Worker` against the same database: a completion that fails
after the reminder committed, followed by the reaper and a real retry (D2);
a timeout reported after the commit (D3); a shutdown release after the
commit (D4). Each must leave exactly one reminder: one ledger row, and one
notification, email message and ``email.send`` job per recipient.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/phase5/test_reminder_concurrency.py
"""

import asyncio
import dataclasses
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packly.modules.identity.models import MembershipType, OrgType
from packly.modules.sourcing import (
    invitation_service,
    quotation_service,
    reminders,
    rfq_service,
)
from packly.modules.sourcing.deps import SideContext
from packly.runtime.jobs import worker as worker_module
from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.registry import REGISTRY
from packly.runtime.jobs.worker import Worker, reap_expired
from tests import test_members_concurrency
from tests.phase5.test_sourcing_concurrency import (
    LOCK_RFQ,
    World,
    _award_call,
    _cleanup,
    _closed,
    _count,
    _drafted,
    _invited,
    _no_new_deadlocks,
    _ok,
    _published,
    _set_deadline,
    _submitted,
    _waiting,
    _world,
)

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db

SPEC = REGISTRY["sourcing.deadline_reminder"]
# One notification, one email message and one email.send job for each of
# the factory's two recipients (owner and member), and one ledger row.
ONCE = (2, 2, 2, 1)
NONE = (0, 0, 0, 0)
SENT_ONCE = ONCE[:3]  # the effects alone (before a re-run)


# ───────────────────────── setup and reads ─────────────────────────


async def _due(rig, w: World, *, drafted: bool = False):
    """A published RFQ whose deadline is 20 hours away and f's invitation
    (pending, or accepted with a draft); the reminder payload for it."""
    rfq = await _published(rig, w)
    deadline = await _set_deadline(rig, rfq["id"], 20 * 3600)
    if drafted:
        inv_id, q = await _drafted(rig, w, rfq)
    else:
        inv_id, q = await _invited(rig, w, rfq), None
    payload = reminders.ReminderPayload(
        invitation_id=uuid.UUID(inv_id), deadline_epoch=reminders.epoch(deadline)
    )
    return rfq, inv_id, q, deadline, payload


async def _effects(rig, w: World, inv_id: str) -> tuple[int, int, int, int]:
    """(notifications, email messages, email.send jobs, ledger rows)."""
    users = [w.users["f_owner"], w.users["f_member"]]
    return (
        await _count(
            rig,
            "SELECT count(*) FROM notifications WHERE kind = 'rfq.deadline_reminder'"
            " AND data ->> 'invitation_id' = :i",
            i=inv_id,
        ),
        await _count(
            rig,
            "SELECT count(*) FROM email_messages WHERE to_user_id = ANY(:u)"
            " AND context ->> 'event' = 'deadline_reminder'",
            u=users,
        ),
        await _count(
            rig,
            "SELECT count(*) FROM jobs j JOIN email_messages m"
            " ON j.dedupe_key = 'email:' || m.id::text WHERE j.kind = 'email.send'"
            " AND m.to_user_id = ANY(:u) AND m.context ->> 'event' = 'deadline_reminder'",
            u=users,
        ),
        await _count(
            rig,
            "SELECT count(*) FROM rfq_reminder_deliveries WHERE invitation_id = :i",
            i=uuid.UUID(inv_id),
        ),
    )


async def _version(rig, table: str, row_id: str) -> int:
    assert table in ("rfqs", "rfq_invitations", "quotations")
    return await _count(
        rig, f"SELECT version FROM {table} WHERE id = :i", i=uuid.UUID(row_id)
    )


def _side(w: World, who: str, org: str, org_type: OrgType) -> SideContext:
    role = MembershipType.owner if who.endswith("owner") else MembershipType.member
    return SideContext(
        user_id=w.users[who], org_id=w.orgs[org], role=role, org_type=org_type
    )


async def _send(rig, payload) -> bool:
    """The reminder's send, in its own session and transaction."""
    async with AsyncSession(rig.req, expire_on_commit=False) as s, s.begin():
        return await reminders.send_one(s, payload)


async def _against(rig, competitor, payload) -> bool:
    """Run ``competitor(session)`` on the blocker and keep it uncommitted;
    start the reminder; wait until the reminder waits on the blocker
    (``pg_blocking_pids``); commit the blocker; the reminder's result."""
    async with rig.blocker.connect() as block:
        await block.begin()
        blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
        session = AsyncSession(bind=block, expire_on_commit=False)
        try:
            await competitor(session)
            await session.flush()
            task = asyncio.create_task(_send(rig, payload))
            try:
                await _waiting(rig, blocker_pid, 1)
            except BaseException:
                await block.rollback()
                await asyncio.wait_for(task, timeout=30)
                raise
            await block.commit()
        except BaseException:
            if block.in_transaction():
                await block.rollback()
            raise
        return await asyncio.wait_for(task, timeout=30)


# ───────────────────────── D5, S1–S6: concurrent transactions ─────────────────────────


async def test_d5_two_sends_of_one_reminder_in_independent_sessions(rig):
    """D5: the first send holds its locks uncommitted; the second, in its own
    session, waits on the invitation lock, then re-checks and sends nothing."""
    w = await _world(rig)
    try:
        _, inv_id, _, _, payload = await _due(rig, w)

        async def first(session):
            assert await reminders.send_one(session, payload) is True

        assert await _against(rig, first, payload) is False
        assert await _effects(rig, w, inv_id) == ONCE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_s1_submission_committed_while_the_reminder_waits(rig):
    """S1: a submission (which writes only the quotation) holds the
    invitation; the reminder waits for it, then its fresh re-check sees the
    submitted quotation: nothing is sent."""
    w = await _world(rig)
    try:
        _, inv_id, q, _, payload = await _due(rig, w, drafted=True)
        assert q is not None

        async def submit(session):
            await quotation_service.submit(
                session,
                _side(w, "f_owner", "f", OrgType.factory),
                uuid.UUID(inv_id),
                q["version"],
            )

        assert await _against(rig, submit, payload) is False
        assert await _effects(rig, w, inv_id) == NONE
        submitted = await _count(
            rig,
            "SELECT count(*) FROM quotations WHERE invitation_id = :i"
            " AND status = 'submitted'",
            i=uuid.UUID(inv_id),
        )
        assert submitted == 1
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_s2_extension_beyond_the_window_while_the_reminder_waits(rig):
    """S2: an extension past the 24-hour window holds the RFQ; the reminder
    waits on its shared RFQ lock, then sees the new deadline: nothing."""
    w = await _world(rig)
    try:
        rfq, inv_id, _, deadline, payload = await _due(rig, w)
        version = await _version(rig, "rfqs", rfq["id"])

        async def extend(session):
            await rfq_service.extend_deadline(
                session,
                _side(w, "b_owner", "b", OrgType.buyer),
                uuid.UUID(rfq["id"]),
                version,
                deadline + reminders.WINDOW,
            )

        assert await _against(rig, extend, payload) is False
        assert await _effects(rig, w, inv_id) == NONE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


@pytest.mark.parametrize("action", ["close", "cancel"])
async def test_s3_close_or_cancel_while_the_reminder_waits(rig, action):
    """S3: a close or cancel holds the RFQ; the reminder waits, then sees it
    is no longer published: nothing."""
    w = await _world(rig)
    try:
        rfq, inv_id, _, _, payload = await _due(rig, w)
        version = await _version(rig, "rfqs", rfq["id"])
        buyer = _side(w, "b_owner", "b", OrgType.buyer)

        async def end(session):
            if action == "close":
                await rfq_service.close_early(
                    session, buyer, uuid.UUID(rfq["id"]), version
                )
            else:
                await rfq_service.cancel(
                    session, buyer, uuid.UUID(rfq["id"]), version, "budget", None
                )

        assert await _against(rig, end, payload) is False
        assert await _effects(rig, w, inv_id) == NONE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_s4_revoke_while_the_reminder_waits(rig):
    """S4 (a guard; the revoke writes the invitation row): nothing is sent."""
    w = await _world(rig)
    try:
        rfq, inv_id, _, _, payload = await _due(rig, w)
        version = await _version(rig, "rfq_invitations", inv_id)

        async def revoke(session):
            await invitation_service.revoke(
                session,
                _side(w, "b_member", "b", OrgType.buyer),
                uuid.UUID(rfq["id"]),
                uuid.UUID(inv_id),
                version,
                "invited_by_mistake",
                None,
            )

        assert await _against(rig, revoke, payload) is False
        assert await _effects(rig, w, inv_id) == NONE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def _released_together(rig, rfq_id: str, payload, *calls):
    """Hold the RFQ exclusively, start the reminder's send and every HTTP
    call, wait until all of them wait, release; (sent, responses)."""
    async with rig.blocker.connect() as block:
        await block.begin()
        blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
        await block.execute(sa.text(LOCK_RFQ), {"i": uuid.UUID(rfq_id)})

        async def call(c):
            method, url, body, headers = c
            return await rig.client.request(method, url, json=body, headers=headers)

        send = asyncio.create_task(_send(rig, payload))
        tasks = [asyncio.create_task(call(c)) for c in calls]
        try:
            await _waiting(rig, blocker_pid, 1 + len(calls))
        finally:
            await block.rollback()
        sent = await asyncio.wait_for(send, timeout=30)
        responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)
    for r in responses:
        assert r.status_code < 500, r.text
    return sent, responses


async def test_s5_reminder_submit_and_revoke_released_together(rig):
    """S5: the reminder, a submission and a revoke of one invitation all wait
    on the RFQ, then run in some order: exactly one of the submission and
    the revoke succeeds, the reminder's effects match its result, no 5xx and
    no deadlock."""
    w = await _world(rig)
    try:
        rfq, inv_id, q, _, payload = await _due(rig, w, drafted=True)
        assert q is not None
        version = await _version(rig, "rfq_invitations", inv_id)
        sent, (submit, revoke) = await _released_together(
            rig,
            rfq["id"],
            payload,
            (
                "POST",
                f"{w.fac()}/{inv_id}/quotation/submit",
                {"version": q["version"]},
                w.key("f_owner"),
            ),
            (
                "POST",
                f"{w.rfqs()}/{rfq['id']}/invitations/{inv_id}/revoke",
                {"version": version, "reason": "invited_by_mistake"},
                w.h["b_member"],
            ),
        )
        assert sorted([submit.status_code < 300, revoke.status_code < 300]) == [
            False,
            True,
        ], (submit.text, revoke.text)
        assert await _effects(rig, w, inv_id) == (ONCE if sent else NONE)
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_s5_reminder_and_award_released_together(rig):
    """S5: a reminder queued before the close races the award on the closed
    RFQ: the award succeeds, the reminder sends nothing, no deadlock."""
    w = await _world(rig)
    try:
        rfq = await _published(rig, w)
        deadline = await _set_deadline(rig, rfq["id"], 20 * 3600)
        inv_id, q = await _submitted(rig, w, rfq)
        closed = await _closed(rig, w, rfq)
        payload = reminders.ReminderPayload(
            invitation_id=uuid.UUID(inv_id), deadline_epoch=reminders.epoch(deadline)
        )
        sent, (award,) = await _released_together(
            rig, rfq["id"], payload, _award_call(w, rfq, q, closed["version"])
        )
        assert (sent, award.status_code) == (False, 201), award.text
        assert await _effects(rig, w, inv_id) == NONE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_s6_reminder_first_then_the_submission(rig):
    """S6, the valid opposite order: the reminder holds its locks and sends;
    the submission waits for it, then succeeds."""
    w = await _world(rig)
    try:
        _, inv_id, q, _, payload = await _due(rig, w, drafted=True)
        assert q is not None
        async with rig.blocker.connect() as block:
            await block.begin()
            blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
            session = AsyncSession(bind=block, expire_on_commit=False)
            try:
                assert await reminders.send_one(session, payload) is True
                await session.flush()
                submit = asyncio.create_task(
                    rig.client.post(
                        f"{w.fac()}/{inv_id}/quotation/submit",
                        json={"version": q["version"]},
                        headers=w.key("f_owner"),
                    )
                )
                try:
                    await _waiting(rig, blocker_pid, 1)
                finally:
                    await block.commit()
            except BaseException:
                if block.in_transaction():
                    await block.rollback()
                raise
            r = await asyncio.wait_for(submit, timeout=30)
        await _ok(r)
        assert await _effects(rig, w, inv_id) == ONCE
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


# ───────────────────────── D2–D4: the real worker ─────────────────────────


def _worker(rig, spec=SPEC, **kwargs) -> Worker:
    return Worker(
        rig.req,
        queues=("maintenance",),
        kinds={SPEC.name: spec},
        concurrency=1,
        poll_interval_s=0.05,
        **kwargs,
    )


async def _queued(rig, payload, deadline) -> uuid.UUID:
    async with AsyncSession(rig.req, expire_on_commit=False) as s, s.begin():
        return await enqueue(
            s,
            SPEC.name,
            payload.model_dump(mode="json"),
            dedupe_key=reminders.dedupe_key(payload.invitation_id, deadline, 1),
        )


async def _job(rig, job_id: uuid.UUID):
    async with rig.observer.connect() as conn:
        return (
            await conn.execute(
                sa.text(
                    "SELECT status, attempts, last_error_code, result, locked_by"
                    " FROM jobs WHERE id = :i"
                ),
                {"i": job_id},
            )
        ).one()


async def _attempts(rig, job_id: uuid.UUID) -> list[tuple[int, str]]:
    async with rig.observer.connect() as conn:
        rows = await conn.execute(
            sa.text(
                "SELECT attempt, outcome FROM job_attempts WHERE job_id = :i"
                " ORDER BY attempt"
            ),
            {"i": job_id},
        )
        return [(r.attempt, r.outcome) for r in rows]


async def _as_owner(rig, statement: str, job_id: uuid.UUID) -> None:
    async with rig.blocker.connect() as conn:
        await conn.execute(sa.text(statement), {"i": job_id})
        await conn.commit()


async def _ledger_job(rig, inv_id: str) -> uuid.UUID:
    return await _count(
        rig,
        "SELECT job_id FROM rfq_reminder_deliveries WHERE invitation_id = :i",
        i=uuid.UUID(inv_id),
    )


async def test_d2_completion_fails_after_the_commit_then_reaped_and_retried(rig):
    """D2: the reminder's transaction commits, recording the job's success
    fails (database error), the lease expires, the reaper requeues the job
    and a real retry runs the handler again: it sends nothing."""
    w = await _world(rig)
    try:
        _, inv_id, _, deadline, payload = await _due(rig, w)
        job_id = await _queued(rig, payload, deadline)
        crashed = _worker(rig)
        original = crashed._finish

        async def completion_fails(row, statement, *args, **kwargs):
            if statement is worker_module._SUCCEED:
                raise ConnectionError("database lost at completion")
            return await original(row, statement, *args, **kwargs)

        crashed._finish = completion_fails  # type: ignore[method-assign]
        assert await crashed.run_once() == 1
        assert list(crashed._running) == [job_id]
        await crashed.wait_idle()
        assert tuple((await _job(rig, job_id))[:2]) == ("running", 1)
        assert (await _effects(rig, w, inv_id))[:3] == SENT_ONCE  # committed
        await _as_owner(
            rig,
            "UPDATE jobs SET lease_until = now() - interval '1 second' WHERE id = :i",
            job_id,
        )  # the lease runs out
        assert await reap_expired(async_sessionmaker(rig.req)) >= 1
        assert tuple((await _job(rig, job_id))[:3]) == ("queued", 1, "lease_expired")

        retry = _worker(rig)
        assert await retry.run_once() == 1
        await retry.wait_idle()
        status, attempts, _, result, _ = await _job(rig, job_id)
        assert (status, attempts, result) == ("succeeded", 2, {"sent": False})
        assert await _attempts(rig, job_id) == [(1, "lease_expired"), (2, "succeeded")]
        assert await _effects(rig, w, inv_id) == ONCE
        assert await _ledger_job(rig, inv_id) == job_id  # the first run delivered
    finally:
        await _cleanup(w)


async def test_d3_timeout_reported_after_the_commit_is_retried(rig):
    """D3: the handler's transaction commits but the handler reports a
    timeout; the worker schedules a retry, which sends nothing."""
    w = await _world(rig)
    results: list[dict] = []

    async def commits_then_times_out(ctx, payload):
        result = await reminders.deadline_reminder(ctx, payload)
        results.append(result)
        if len(results) == 1:
            raise TimeoutError  # after the commit
        return result

    try:
        _, inv_id, _, deadline, payload = await _due(rig, w)
        job_id = await _queued(rig, payload, deadline)
        spec = dataclasses.replace(SPEC, handler=commits_then_times_out)
        first = _worker(rig, spec)
        assert await first.run_once() == 1
        assert list(first._running) == [job_id]
        await first.wait_idle()
        assert tuple((await _job(rig, job_id))[:3]) == ("queued", 1, "timeout")
        assert (await _effects(rig, w, inv_id))[:3] == SENT_ONCE  # committed
        await _as_owner(
            rig, "UPDATE jobs SET run_at = now() WHERE id = :i", job_id
        )  # the backoff delay elapses

        second = _worker(rig, spec)
        assert await second.run_once() == 1
        await second.wait_idle()
        assert results == [{"sent": True}, {"sent": False}]
        status, attempts, _, result, _ = await _job(rig, job_id)
        assert (status, attempts, result) == ("succeeded", 2, {"sent": False})
        assert await _attempts(rig, job_id) == [(1, "retry"), (2, "succeeded")]
        assert await _effects(rig, w, inv_id) == ONCE
    finally:
        await _cleanup(w)


async def test_d4_shutdown_release_after_the_commit_then_retried(rig):
    """D4: the reminder's transaction commits, then the worker shuts down
    while the handler still runs: the drain cancels it, the job is released
    (not counted), and a real retry sends nothing."""
    w = await _world(rig)
    committed = asyncio.Event()

    async def commits_then_hangs(ctx, payload):
        result = await reminders.deadline_reminder(ctx, payload)
        committed.set()
        await asyncio.Event().wait()  # still running at shutdown
        return result

    try:
        _, inv_id, _, deadline, payload = await _due(rig, w)
        job_id = await _queued(rig, payload, deadline)
        stopping = _worker(
            rig, dataclasses.replace(SPEC, handler=commits_then_hangs), drain_s=0.1
        )
        runner = asyncio.create_task(stopping.run())
        try:
            await asyncio.wait_for(committed.wait(), timeout=30)
        finally:
            stopping.stop()
            await asyncio.wait_for(runner, timeout=30)
        assert tuple((await _job(rig, job_id))[:2]) == ("queued", 0)
        assert (await _job(rig, job_id)).locked_by is None
        assert (await _effects(rig, w, inv_id))[:3] == SENT_ONCE  # committed

        retry = _worker(rig)
        assert await retry.run_once() == 1
        await retry.wait_idle()
        status, attempts, _, result, _ = await _job(rig, job_id)
        assert (status, attempts, result) == ("succeeded", 1, {"sent": False})
        assert await _effects(rig, w, inv_id) == ONCE
    finally:
        await _cleanup(w)
