"""Step 5.5, OP-07: deadline reminders (PD5-34).

One reminder per invitation per deadline value when the deadline is 24
hours or less away; a new one after an extension; none after submission,
revoke, decline or close; pending and accepted invitations are reminded,
owners and members only (never viewers); data keys are ids only and the
email names the RFQ number only.

Reminder correctness fix: a re-run of a send job creates nothing (the
delivery ledger), scan windows retry a send suppressed before a withdrawal,
and retries of one email message keep its provider idempotency key. The
concurrent and worker cases are in ``test_reminder_concurrency.py``.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from packly.modules.notifications.models import Notifications
from packly.modules.sourcing import reminders
from packly.modules.sourcing.models import (
    Quotation,
    Rfq,
    RfqInvitation,
    RfqReminderDelivery,
)
from packly.runtime.email.models import EmailMessages
from packly.runtime.email.provider import OutgoingEmail, TransientEmailError
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import TransientJobError
from tests.phase5.conftest import (
    accept,
    base,
    fac,
    inv_base,
    invite,
    make_factory,
    published_rfq,
    submit_quote,
)

KIND = "rfq.deadline_reminder"


class _Ctx:
    def __init__(self, sessions, job_id: uuid.UUID | None = None):
        self.sessions = sessions
        self.job_id = job_id


async def run(db) -> None:
    """One hourly scan, then every queued send job (as the worker would)."""
    sessions = async_sessionmaker(bind=await db.connection(), expire_on_commit=False)
    ctx = _Ctx(sessions)
    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    rows = await db.execute(
        sa.select(Jobs.id, Jobs.payload).where(
            Jobs.kind == "sourcing.deadline_reminder", Jobs.status == "queued"
        )
    )
    for job_id, payload in rows.all():
        await reminders.deadline_reminder(
            ctx,  # type: ignore[arg-type]
            reminders.ReminderPayload.model_validate(payload),
        )
        await db.execute(
            sa.update(Jobs)
            .where(Jobs.id == job_id)
            .values(status="succeeded", finished_at=sa.func.now())
        )
    db.expire_all()


async def reminded(db, user_id: uuid.UUID) -> list[dict]:
    rows = await db.scalars(
        sa.select(Notifications.data).where(
            Notifications.user_id == user_id, Notifications.kind == KIND
        )
    )
    return list(rows)


def soon(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


async def setup(client, actors, vocab, db, hours: float = 20):
    await make_factory(db, actors.orgs["f"], vocab)
    await make_factory(db, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab, quote_deadline=soon(hours))
    invitations = await invite(client, actors, rfq, orgs=("f", "g"))
    f_inv, g_inv = invitations[0]["id"], invitations[1]["id"]
    await accept(client, actors, f_inv)  # f accepted, g still pending
    return rfq, f_inv, g_inv


async def test_once_per_invitation_and_deadline(client, db_session, actors, vocab):
    rfq, f_inv, g_inv = await setup(client, actors, vocab, db_session)
    await run(db_session)
    await run(db_session)  # the next hour: already reminded (the ledger)
    assert await reminded(db_session, actors.users["f_owner"]) == [
        {"invitation_id": f_inv}
    ]
    assert await reminded(db_session, actors.users["f_member"]) == [
        {"invitation_id": f_inv}
    ]
    assert await reminded(db_session, actors.users["f_viewer"]) == []
    assert await reminded(db_session, actors.users["g_owner"]) == [
        {"invitation_id": g_inv}
    ]
    assert await reminded(db_session, actors.users["b_owner"]) == []
    # One email per recipient, naming the RFQ number only (no price, title
    # or note).
    contexts = list(
        await db_session.scalars(
            sa.select(EmailMessages.context).where(
                EmailMessages.to_user_id == actors.users["f_owner"],
                EmailMessages.kind == "sourcing.updated",
            )
        )
    )
    assert [c for c in contexts if c["event"] == "deadline_reminder"] == [
        {"event": "deadline_reminder", "rfq_number": str(rfq["number"])}
    ]

    # An extension (a new deadline value, still within 24 hours) allows one
    # new reminder per invitation.
    r = await client.post(
        f"{base(actors)}/{rfq['id']}/deadline",
        json={
            "version": (await _rfq(client, actors, rfq))["version"],
            "quote_deadline": soon(22),
        },
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    await run(db_session)
    await run(db_session)
    assert len(await reminded(db_session, actors.users["f_owner"])) == 2
    assert len(await reminded(db_session, actors.users["g_owner"])) == 2


async def _rfq(client, actors, rfq) -> dict:
    r = await client.get(f"{base(actors)}/{rfq['id']}", headers=actors.h("b_owner"))
    return r.json()


async def test_not_due_yet(client, db_session, actors, vocab):
    await setup(client, actors, vocab, db_session, hours=30)
    await run(db_session)
    assert await reminded(db_session, actors.users["f_owner"]) == []
    assert await reminded(db_session, actors.users["g_owner"]) == []


async def test_none_after_submission_revoke_or_decline(
    client, db_session, actors, vocab
):
    rfq, f_inv, g_inv = await setup(client, actors, vocab, db_session)
    item = rfq["items"][0]
    from tests.phase5.conftest import draft_body, line

    await submit_quote(client, actors, f_inv, draft_body(rfq, lines=[line(item)]))
    r = await client.post(
        f"{fac(actors, 'g')}/{g_inv}/decline",
        json={"version": 1, "reason": "capacity"},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 200, r.text
    await run(db_session)
    assert await reminded(db_session, actors.users["f_owner"]) == []
    assert await reminded(db_session, actors.users["g_owner"]) == []

    # Revoked: none either.
    rfq2 = await published_rfq(client, actors, vocab, quote_deadline=soon(20))
    (inv,) = await invite(client, actors, rfq2, orgs=("g",))
    r = await client.post(
        f"{inv_base(actors, rfq2['id'])}/{inv['id']}/revoke",
        json={"version": 1, "reason": "invited_by_mistake"},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    await run(db_session)
    assert await reminded(db_session, actors.users["g_owner"]) == []


async def test_suppressed_when_closed_before_sending(client, db_session, actors, vocab):
    """A send job queued before a close re-checks and sends nothing."""
    rfq, f_inv, _g = await setup(client, actors, vocab, db_session)
    sessions = async_sessionmaker(
        bind=await db_session.connection(), expire_on_commit=False
    )
    await reminders.deadline_reminders(_Ctx(sessions), reminders.NoPayload())  # type: ignore[arg-type]
    r = await client.post(
        f"{base(actors)}/{rfq['id']}/close",
        json={"version": (await _rfq(client, actors, rfq))["version"]},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    await run(db_session)
    assert await reminded(db_session, actors.users["f_owner"]) == []
    # A payload for an older deadline value is not sent either.
    payload = reminders.ReminderPayload(
        invitation_id=uuid.UUID(f_inv), deadline_epoch=1
    )
    async with sessions() as s, s.begin():
        assert await reminders.send_one(s, payload) is False


async def test_every_due_invitation_beyond_one_batch(
    client, db_session, actors, vocab, monkeypatch
):
    """More invitations due than one scan batch: every one is reminded. With a
    single batch per scan the earliest invitations, still due and already
    queued, would be selected every hour and hide the later ones."""
    monkeypatch.setattr(reminders, "BATCH", 1)
    _, f_inv, g_inv = await setup(client, actors, vocab, db_session)
    await run(db_session)
    await run(db_session)
    assert await reminded(db_session, actors.users["f_owner"]) == [
        {"invitation_id": f_inv}
    ]
    assert await reminded(db_session, actors.users["g_owner"]) == [
        {"invitation_id": g_inv}
    ]


async def _queued_sends(db) -> list[str]:
    payloads = await db.scalars(
        sa.select(Jobs.payload).where(Jobs.kind == "sourcing.deadline_reminder")
    )
    return [p["invitation_id"] for p in payloads]


async def test_more_than_500_due_invitations(
    client, db_session, actors, vocab, monkeypatch
):
    """510 due invitations, more than one scan page (``BATCH`` = 500), with
    deadlines shared across pages: the scan reads them in strict (deadline,
    id) order, queues each exactly once, skips none; a failed page rolls back
    alone, and the next scan queues the rest without duplicating any."""
    from packly.core import user_limits
    from packly.modules.identity.models import OrgType
    from packly.modules.sourcing import buyer_router
    from tests.phase4.conftest import org

    assert reminders.BATCH == 500
    # Every scan below runs in one scan window (the job keys carry it), as
    # scans of the same hour do; pinned so the test cannot straddle an hour.
    monkeypatch.setattr(reminders, "scan_window", lambda _now: 1)
    # Setup only: 17 RFQs x 30 invitations exceed the per-user daily quotas.
    roomy = (user_limits.Window("day", 100_000, 86_400),)
    monkeypatch.setattr(buyer_router, "RFQ_INVITE", roomy)
    monkeypatch.setattr(buyer_router, "RFQ_WRITE", roomy)

    factories = []
    for i in range(30):
        org_id = await org(
            db_session, f"Reminder factory {i} {uuid.uuid4().hex[:6]}", OrgType.factory
        )
        await make_factory(db_session, org_id, vocab)
        factories.append(str(org_id))
    deadlines = [soon(20), soon(21), soon(22)]  # shared values: ties cross pages
    expected: set[str] = set()
    deadline_of: dict[str, datetime] = {}
    for i in range(17):
        rfq = await published_rfq(
            client, actors, vocab, quote_deadline=deadlines[i % 3]
        )
        for chunk in (factories[:20], factories[20:]):  # at most 20 per request
            r = await client.post(
                inv_base(actors, rfq["id"]),
                json={"factory_org_ids": chunk},
                headers=actors.key("b_member"),
            )
            assert r.status_code == 201, r.text
            for invitation in r.json():
                expected.add(invitation["id"])
                deadline_of[invitation["id"]] = datetime.fromisoformat(
                    rfq["quote_deadline"]
                )
    assert len(expected) == 510

    # Each page commits in its own savepoint here, as in its own transaction
    # in production, so a failed page can roll back alone.
    sessions = async_sessionmaker(
        bind=await db_session.connection(),
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    ctx = _Ctx(sessions)
    real_enqueue = reminders.enqueue
    calls: list[str] = []

    async def recording(session, kind, payload, **kwargs):
        calls.append(payload["invitation_id"])
        if fail_at is not None and len(calls) == fail_at:
            raise RuntimeError("simulated failure in the second page")
        return await real_enqueue(session, kind, payload, **kwargs)

    monkeypatch.setattr(reminders, "enqueue", recording)

    fail_at: int | None = 505  # inside the second page
    with pytest.raises(RuntimeError, match="simulated failure"):
        await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    first_page = await _queued_sends(db_session)
    assert len(first_page) == 500 == len(set(first_page))  # the first page stays queued
    # Exactly the first page's invitations, nothing of the failed page (the job
    # table's row order is unspecified, so compare as sorted lists).
    assert sorted(first_page) == sorted(calls[:500])

    fail_at = None
    calls.clear()
    result = await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    assert result == {"candidates": 510}
    # Strict keyset order across both pages: no invitation read twice.
    order = [(deadline_of[i], uuid.UUID(i)) for i in calls]
    assert order == sorted(order) and len(set(calls)) == 510
    queued = await _queued_sends(db_session)
    assert len(queued) == 510 and set(queued) == expected  # none skipped or doubled

    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    # A further scan in the same window adds none.
    assert len(await _queued_sends(db_session)) == 510


# ─────────── reminder correctness: ledger, scan windows, email retries ───────────


async def _sessions(db):
    return async_sessionmaker(bind=await db.connection(), expire_on_commit=False)


def _payload(inv_id: str, deadline: datetime | str) -> reminders.ReminderPayload:
    if isinstance(deadline, str):
        deadline = datetime.fromisoformat(deadline)
    return reminders.ReminderPayload(
        invitation_id=uuid.UUID(inv_id), deadline_epoch=reminders.epoch(deadline)
    )


async def _ledger(db, inv_id: str) -> list[RfqReminderDelivery]:
    rows = await db.scalars(
        sa.select(RfqReminderDelivery)
        .where(RfqReminderDelivery.invitation_id == uuid.UUID(inv_id))
        .order_by(RfqReminderDelivery.deadline)
    )
    return list(rows)


async def _notifications(db, inv_id: str) -> int:
    return await db.scalar(
        sa.select(sa.func.count())
        .select_from(Notifications)
        .where(
            Notifications.kind == KIND,
            Notifications.data["invitation_id"].astext == inv_id,
        )
    )


async def _messages(db, users: list[uuid.UUID]) -> list[uuid.UUID]:
    rows = await db.scalars(
        sa.select(EmailMessages.id).where(
            EmailMessages.to_user_id.in_(users),
            EmailMessages.context["event"].astext == "deadline_reminder",
        )
    )
    return list(rows)


async def _send_jobs(db, message_ids: list[uuid.UUID]) -> int:
    return await db.scalar(
        sa.select(sa.func.count())
        .select_from(Jobs)
        .where(
            Jobs.kind == "email.send",
            Jobs.dedupe_key.in_([f"email:{m}" for m in message_ids]),
        )
    )


async def _reminder_jobs(db, inv_id: str) -> list[str]:
    keys = await db.scalars(
        sa.select(Jobs.dedupe_key).where(
            Jobs.kind == "sourcing.deadline_reminder",
            Jobs.payload["invitation_id"].astext == inv_id,
        )
    )
    return sorted(keys)


# The owners and members reminded (never viewers): two in f, one in g.
RECIPIENTS = {"f": ("f_owner", "f_member"), "g": ("g_owner",)}


async def _once(db, actors, inv_id: str, org: str = "f") -> None:
    """Exactly one reminder set for the invitation: one ledger row, and one
    notification, one email message and one ``email.send`` job per owner
    and member."""
    users = [actors.users[name] for name in RECIPIENTS[org]]
    assert await _notifications(db, inv_id) == len(users)
    messages = await _messages(db, users)
    assert len(messages) == len(users)
    assert await _send_jobs(db, messages) == len(users)
    assert len(await _ledger(db, inv_id)) == 1


async def test_d1_a_rerun_of_the_send_job_creates_nothing(
    client, db_session, actors, vocab
):
    """D1: the same send job run twice (as after a crash, a lost lease or a
    failed completion) notifies once: the ledger row stops the second run."""
    rfq, f_inv, _g = await setup(client, actors, vocab, db_session)
    sessions = await _sessions(db_session)
    job_id = uuid.uuid4()
    payload = _payload(f_inv, rfq["quote_deadline"])
    first = await reminders.deadline_reminder(_Ctx(sessions, job_id), payload)  # type: ignore[arg-type]
    second = await reminders.deadline_reminder(_Ctx(sessions, job_id), payload)  # type: ignore[arg-type]
    assert (first, second) == ({"sent": True}, {"sent": False})
    await _once(db_session, actors, f_inv)
    [row] = await _ledger(db_session, f_inv)
    assert row.job_id == job_id
    assert reminders.epoch(row.deadline) == payload.deadline_epoch


async def test_ledger_insert_conflict_sends_nothing(
    client, db_session, actors, vocab, monkeypatch
):
    """The ledger's primary key is the last guard: with a re-check blind to
    deliveries, a recorded delivery for the deadline still refuses the
    insert, and nothing is sent."""
    rfq, f_inv, _g = await setup(client, actors, vocab, db_session)
    sessions = await _sessions(db_session)
    async with sessions() as s, s.begin():
        deadline = await s.scalar(
            sa.select(Rfq.quote_deadline).where(Rfq.id == uuid.UUID(rfq["id"]))
        )
        s.add(RfqReminderDelivery(invitation_id=uuid.UUID(f_inv), deadline=deadline))

    def without_delivery_filter(now):
        submitted = sa.exists().where(
            Quotation.invitation_id == RfqInvitation.id,
            Quotation.status == "submitted",
        )
        return (
            sa.select(RfqInvitation.id, Rfq.quote_deadline)
            .join(Rfq, Rfq.id == RfqInvitation.rfq_id)
            .where(
                Rfq.status == "published",
                Rfq.quote_deadline > now,
                Rfq.quote_deadline <= now + reminders.WINDOW,
                RfqInvitation.status.in_(("pending", "accepted")),
                ~submitted,
            )
        )

    monkeypatch.setattr(reminders, "_due", without_delivery_filter)
    async with sessions() as s, s.begin():
        assert await reminders.send_one(s, _payload(f_inv, deadline)) is False
    assert await _notifications(db_session, f_inv) == 0


async def test_d6_an_extension_inside_the_window_is_a_new_reminder(
    client, db_session, actors, vocab
):
    """D6 (approved): each deadline value inside the window is reminded once;
    a job queued for the earlier value sends nothing after the extension."""
    rfq, f_inv, _g = await setup(client, actors, vocab, db_session, hours=20)
    await run(db_session)
    await _once(db_session, actors, f_inv)
    old = _payload(f_inv, rfq["quote_deadline"])
    r = await client.post(
        f"{base(actors)}/{rfq['id']}/deadline",
        json={
            "version": (await _rfq(client, actors, rfq))["version"],
            "quote_deadline": soon(22),
        },
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    sessions = await _sessions(db_session)
    async with sessions() as s, s.begin():
        assert await reminders.send_one(s, old) is False  # the old value
    await run(db_session)
    await run(db_session)
    ledger = await _ledger(db_session, f_inv)
    assert [reminders.epoch(row.deadline) for row in ledger] == [
        old.deadline_epoch,
        reminders.epoch(datetime.fromisoformat(r.json()["quote_deadline"])),
    ]
    assert await _notifications(db_session, f_inv) == 4  # 2 recipients x 2 values
    users = [actors.users["f_owner"], actors.users["f_member"]]
    assert len(await _messages(db_session, users)) == 4


async def test_withdrawn_after_a_suppressed_send_is_reminded_in_a_later_window(
    client, db_session, actors, vocab, monkeypatch
):
    """Approved decision 2: a send suppressed by a submission is retried by a
    later scan window once the factory withdraws; the same window stays
    deduplicated and a delivered invitation is never queued again."""
    from tests.phase5.conftest import draft_body, line

    window = {"n": 1}
    monkeypatch.setattr(reminders, "scan_window", lambda _now: window["n"])
    rfq, f_inv, g_inv = await setup(client, actors, vocab, db_session)
    sessions = await _sessions(db_session)
    await reminders.deadline_reminders(_Ctx(sessions), reminders.NoPayload())  # type: ignore[arg-type]
    q = await submit_quote(
        client, actors, f_inv, draft_body(rfq, lines=[line(rfq["items"][0])])
    )
    await run(db_session)  # f's queued send is suppressed; g is reminded
    assert await reminded(db_session, actors.users["f_owner"]) == []
    assert len(await _ledger(db_session, g_inv)) == 1

    r = await client.post(
        f"{fac(actors)}/{f_inv}/quotation/withdraw",
        json={"version": q["version"], "reason": "capacity"},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200, r.text
    await run(db_session)  # the same window: its key stands, nothing queued
    assert await reminded(db_session, actors.users["f_owner"]) == []
    assert len(await _reminder_jobs(db_session, f_inv)) == 1

    window["n"] = 2
    await run(db_session)  # a later window retries f only
    assert await reminded(db_session, actors.users["f_owner"]) == [
        {"invitation_id": f_inv}
    ]
    await _once(db_session, actors, f_inv)
    await _once(db_session, actors, g_inv, org="g")
    assert [k.rsplit(":", 1)[1] for k in await _reminder_jobs(db_session, f_inv)] == [
        "1",
        "2",
    ]
    assert len(await _reminder_jobs(db_session, g_inv)) == 1  # delivered: not again


async def test_scan_windows_dedupe_jobs_and_the_ledger_dedupes_sends(
    client, db_session, actors, vocab, monkeypatch
):
    """Scans in one window queue one job per invitation; a later window
    queues an undelivered invitation again (the job dedupe is only an
    optimization); however many jobs run, each invitation is reminded once,
    and once delivered no window queues it again."""
    window = {"n": 7}
    monkeypatch.setattr(reminders, "scan_window", lambda _now: window["n"])
    _, f_inv, g_inv = await setup(client, actors, vocab, db_session)
    sessions = await _sessions(db_session)
    ctx = _Ctx(sessions)
    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    assert len(await _reminder_jobs(db_session, f_inv)) == 1
    window["n"] = 8  # nothing ran yet: both are queued again
    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    assert [k.rsplit(":", 1)[1] for k in await _reminder_jobs(db_session, f_inv)] == [
        "7",
        "8",
    ]
    await run(db_session)  # four jobs run: two reminders
    await _once(db_session, actors, f_inv)
    await _once(db_session, actors, g_inv, org="g")
    window["n"] = 9
    await reminders.deadline_reminders(ctx, reminders.NoPayload())  # type: ignore[arg-type]
    assert len(await _reminder_jobs(db_session, f_inv)) == 2
    assert len(await _reminder_jobs(db_session, g_inv)) == 2


class _LostResponse:
    """A provider that accepts the first send but whose answer is lost (a
    transient error reaches the caller), then answers normally."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[OutgoingEmail] = []

    async def send(self, message: OutgoingEmail) -> str:
        self.calls.append(message)
        if len(self.calls) == 1:
            raise TransientEmailError("provider_timeout")
        return f"re_{message.idempotency_key}"


async def test_d7_retries_of_one_email_message_keep_its_idempotency_key(
    client, db_session, actors, vocab, monkeypatch
):
    """D7: every retry of one reminder email message calls the provider with
    the same key ``email:<message id>`` (the provider deduplicates by it, for
    24 hours only); a sent message is not sent again. Not exactly-once: the
    provider's window is finite and inbox delivery is not observable."""
    from packly.core.redis import redis_client
    from packly.runtime.email import service as email_service

    rfq, f_inv, _g = await setup(client, actors, vocab, db_session)
    sessions = await _sessions(db_session)
    payload = _payload(f_inv, rfq["quote_deadline"])
    assert await reminders.deadline_reminder(_Ctx(sessions), payload) == {"sent": True}  # type: ignore[arg-type]
    [message_id] = await _messages(db_session, [actors.users["f_owner"]])

    provider = _LostResponse()
    monkeypatch.setattr(email_service, "get_email_provider", lambda: provider)
    breaker = email_service.EMAIL_BREAKER._keys
    await redis_client.delete(*breaker)  # the breaker is shared state
    try:
        send = email_service.SendEmail(message_id=message_id)
        first = SimpleNamespace(sessions=sessions, attempt=1, max_attempts=8)
        with pytest.raises(TransientJobError):
            await email_service.send_email(first, send)  # type: ignore[arg-type]
        second = SimpleNamespace(sessions=sessions, attempt=2, max_attempts=8)
        assert await email_service.send_email(second, send) == {"status": "sent"}  # type: ignore[arg-type]
        third = SimpleNamespace(sessions=sessions, attempt=3, max_attempts=8)
        assert await email_service.send_email(third, send) == {"status": "sent"}  # type: ignore[arg-type]
    finally:
        await redis_client.delete(*breaker)
    assert [c.idempotency_key for c in provider.calls] == [f"email:{message_id}"] * 2
    db_session.expire_all()
    message = await db_session.get(EmailMessages, message_id)
    assert message is not None
    assert (message.status, message.provider_message_id) == (
        "sent",
        f"re_email:{message_id}",
    )
