"""Step 5.5: the cross-cutting notification checks (test plan I-NTF-01–05,
S-08, OP-01, OP-02). Each step already asserts its own kinds inside its
integration tests; this file checks the whole set against architecture
section 7 and a full scenario end to end.
"""

import json
import uuid
from dataclasses import dataclass, field

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker
from structlog.testing import capture_logs

from packly.core.redis import redis_client
from packly.modules.notifications.models import Notifications
from packly.modules.notifications.service import KINDS
from packly.modules.orders import notify as order_notices
from packly.modules.orders.models import Order
from packly.modules.sourcing import notify as sourcing_notices
from packly.runtime.email import service as email_service
from packly.runtime.email.models import EmailMessages
from packly.runtime.email.provider import TransientEmailError
from packly.runtime.email.templates import TEMPLATES
from packly.runtime.jobs.registry import TransientJobError
from tests.phase5.test_orders import act, ok, ordered
from tests.runtime.test_email import FakeProvider

# Architecture section 7: kind -> (category, data keys, email).
EXPECTED: dict[str, tuple[str, set[str], bool]] = {
    "rfq.invited": ("sourcing", {"rfq_id", "invitation_id"}, True),
    "rfq.invitation_accepted": ("sourcing", {"rfq_id", "invitation_id"}, False),
    "rfq.invitation_declined": ("sourcing", {"rfq_id", "invitation_id"}, False),
    "rfq.invitation_revoked": ("sourcing", {"invitation_id"}, True),
    "rfq.quotation_submitted": ("sourcing", {"rfq_id", "quotation_id"}, True),
    "rfq.quotation_revised": ("sourcing", {"rfq_id", "quotation_id"}, False),
    "rfq.quotation_withdrawn": ("sourcing", {"rfq_id", "quotation_id"}, False),
    "rfq.deadline_extended": ("sourcing", {"invitation_id"}, True),
    "rfq.closed": ("sourcing", {"invitation_id"}, False),
    "rfq.cancelled": ("sourcing", {"invitation_id"}, True),
    "rfq.awarded": ("orders", {"order_id"}, True),
    "rfq.not_selected": ("sourcing", {"invitation_id"}, True),
    "rfq.deadline_reminder": ("sourcing", {"invitation_id"}, True),
    "order.completion_requested": ("orders", {"order_id"}, True),
    "order.confirmed": ("orders", {"order_id"}, True),
    "order.declined": ("orders", {"order_id"}, True),
    "order.started": ("orders", {"order_id"}, True),
    "order.completed": ("orders", {"order_id"}, True),
    "order.cancelled": ("orders", {"order_id"}, True),
    "order.message": ("orders", {"order_id"}, True),
}
NOTE = "سُلّمت الشحنة كاملة يوم الخميس"


def test_kinds_match_the_architecture_table():
    """I-NTF-02 and I-NTF-03: data keys are ids only; email where the table
    says so; sourcing may be opted out of, orders may not."""
    phase5 = {k for k in KINDS if k.startswith(("rfq.", "order."))}
    assert phase5 == set(EXPECTED)
    for kind, (category, keys, _email) in EXPECTED.items():
        assert KINDS[kind].category == category, kind
        assert set(KINDS[kind].data_keys) == keys, kind
        assert all(k.endswith("_id") for k in keys)
    emailed = (
        set(sourcing_notices.EMAIL_EVENT)
        | set(order_notices.EVENTS)
        | {"rfq.awarded", "order.message"}
    )
    assert emailed == {k for k, v in EXPECTED.items() if v[2]}
    for kind in emailed:
        template = TEMPLATES[KINDS[kind].email_template]  # type: ignore[index]
        assert template.transactional == (KINDS[kind].category == "orders"), kind


@dataclass
class _Ctx:
    sessions: async_sessionmaker
    attempt: int = 1
    max_attempts: int = 8
    job_id: uuid.UUID = field(default_factory=uuid.uuid4)


async def _send(db, message_id: uuid.UUID, attempt: int = 1) -> dict:
    sessions = async_sessionmaker(bind=await db.connection(), expire_on_commit=False)
    result = await email_service.send_email(
        _Ctx(sessions, attempt=attempt),  # type: ignore[arg-type]
        email_service.SendEmail(message_id=message_id),
    )
    assert result is not None
    return result


@pytest.fixture
async def provider(monkeypatch):
    fake = FakeProvider()
    monkeypatch.setattr(email_service, "get_email_provider", lambda: fake)
    keys = email_service.EMAIL_BREAKER._keys
    await redis_client.delete(*keys)
    yield fake
    await redis_client.delete(*keys)


async def _messages(db, user_id: uuid.UUID) -> list[EmailMessages]:
    rows = await db.scalars(
        sa.select(EmailMessages)
        .where(EmailMessages.to_user_id == user_id)
        .order_by(EmailMessages.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def test_full_scenario_ids_only_once_and_no_prices(
    client, db_session, actors, vocab, provider
):
    """I-NTF-01, I-NTF-02, I-NTF-05 and S-08 over a whole transaction:
    invite, quote, close, award, confirm (not_selected), start, completion
    request with a note, complete."""
    with capture_logs() as logs:
        rfq, _inv, quotes, order_id = await ordered(client, actors, vocab, db_session)
        ok(await act(client, actors, "f_owner", order_id, "confirm"))
        ok(await act(client, actors, "f_member", order_id, "start"))
        ok(
            await act(
                client, actors, "f_member", order_id, "request-completion", note=NOTE
            )
        )
        ok(await act(client, actors, "b_owner", order_id, "complete"))
    users = actors.users
    rows = (
        await db_session.execute(
            sa.select(
                Notifications.user_id, Notifications.kind, Notifications.data
            ).where(Notifications.user_id.in_(list(users.values())))
        )
    ).all()
    assert rows
    # Viewers never; owners and members of the organization concerned.
    for who in ("b_viewer", "f_viewer", "nobody", "staff_owner", "c_owner"):
        assert not [r for r in rows if r.user_id == users[who]], who
    seen: set[tuple] = set()
    for user_id, kind, data in rows:
        assert kind in EXPECTED
        assert set(data) == EXPECTED[kind][1], kind
        for value in data.values():
            uuid.UUID(value)  # ids only
        key = (user_id, kind, json.dumps(data, sort_keys=True))
        assert key not in seen, key  # once per change and recipient
        seen.add(key)

    def kinds_for(who: str) -> set[str]:
        return {k for u, k, _ in rows if u == users[who]}

    assert {"rfq.invited", "rfq.awarded", "order.completed"} <= kinds_for("f_owner")
    assert kinds_for("f_owner") == kinds_for("f_member")
    assert kinds_for("b_owner") == kinds_for("b_member")
    assert "rfq.not_selected" in kinds_for("g_owner")
    assert {
        "order.confirmed",
        "order.started",
        "order.completion_requested",
    } <= kinds_for("b_owner")
    # S-08: no amount, price, title or note in data, email or logs.
    revision = quotes["f"]["current_revision"]
    forbidden = {
        NOTE,
        rfq["title"],
        str(revision["total"]),
        str(revision["items_subtotal"]),
        "2.50",
    }
    contexts = []
    for who in ("b_owner", "f_owner", "g_owner"):
        for message in await _messages(db_session, users[who]):
            contexts.append(message.context)
            assert set(message.context) <= {"event", "rfq_number", "order_number"}
            subject, body = TEMPLATES[message.kind].render(message.context, "Mona")
            for text in (subject, body):
                assert not any(f in text for f in forbidden), (message.kind, text)
    assert contexts
    dumped = json.dumps([r.data for r in rows] + contexts, ensure_ascii=False)
    dumped += json.dumps(logs, default=str, ensure_ascii=False)
    for text in forbidden:
        assert text not in dumped, text


async def test_email_failure_never_touches_the_order(
    client, db_session, actors, vocab, provider
):
    """OP-01: the award, the order and the in-app notification are committed;
    a failing provider retries the email job; the order is untouched. OP-02:
    a second run after the send does not call the provider again."""
    _rfq, _inv, _quotes, order_id = await ordered(client, actors, vocab, db_session)
    (message,) = [
        m
        for m in await _messages(db_session, actors.users["f_owner"])
        if m.context.get("event") == "awarded"
    ]
    message_id = message.id
    order_before = (
        await db_session.execute(
            sa.select(Order.status, Order.version).where(
                Order.id == uuid.UUID(order_id)
            )
        )
    ).one()
    provider.failures = [TransientEmailError("provider_503", 0)]
    with pytest.raises(TransientJobError):
        await _send(db_session, message_id)
    retried = await _messages(db_session, actors.users["f_owner"])
    assert [m.status for m in retried if m.id == message_id] == ["queued"]
    db_session.expire_all()
    order = await db_session.get(Order, uuid.UUID(order_id))
    assert order is not None and (order.status, order.version) == tuple(order_before)
    assert (
        await db_session.scalar(
            sa.select(sa.func.count(Notifications.id)).where(
                Notifications.user_id == actors.users["f_owner"],
                Notifications.kind == "rfq.awarded",
            )
        )
        == 1
    )
    # The retry succeeds; a second run does not send again.
    assert (await _send(db_session, message_id, attempt=2))["status"] == "sent"
    assert (await _send(db_session, message_id, attempt=3))["status"] == "sent"
    assert len(provider.sent) == 1
    assert provider.sent[0].idempotency_key == f"email:{message_id}"


async def test_sourcing_email_opt_out_but_not_orders(
    client, db_session, actors, vocab, provider
):
    """I-NTF-04: a sourcing opt-out cancels sourcing email (the in-app
    notification is still written); orders email cannot be turned off."""
    prefs = "/v1/me/notification-preferences"
    r = await client.put(
        prefs,
        json={"category": "sourcing", "email_enabled": False},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200
    r = await client.put(
        prefs,
        json={"category": "orders", "email_enabled": False},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 422
    await ordered(client, actors, vocab, db_session)
    messages = await _messages(db_session, actors.users["f_owner"])
    invited = next(m for m in messages if m.context.get("event") == "invited")
    awarded = next(m for m in messages if m.context.get("event") == "awarded")
    assert (await _send(db_session, invited.id))["status"] == "cancelled"
    assert (await _send(db_session, awarded.id))["status"] == "sent"
    assert [m.idempotency_key for m in provider.sent] == [f"email:{awarded.id}"]
    kinds = set(
        await db_session.scalars(
            sa.select(Notifications.kind).where(
                Notifications.user_id == actors.users["f_owner"]
            )
        )
    )
    assert {"rfq.invited", "rfq.awarded"} <= kinds
