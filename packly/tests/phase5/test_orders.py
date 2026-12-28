"""Step 5.4: the order lifecycle (I-ORD-01–12; E36–E40, E43, ``actions`` on
E34–E35; workflows section 6, O2–O10 and R10; permission matrix section 7)."""

import uuid

import pytest
from sqlalchemy import func, select, text

from packly.core.audit import AuditEvents
from packly.modules.notifications.models import Notifications
from packly.modules.orders.models import Order, OrderEvent
from packly.modules.sourcing.models import Rfq, RfqAward, RfqInvitation
from tests.phase5.conftest import (
    award,
    base,
    close_rfq,
    draft_body,
    fac,
    two_quotes,
)

ORG_OF = {
    "b_owner": "b",
    "b_member": "b",
    "b_viewer": "b",
    "c_owner": "c",
    "f_owner": "f",
    "f_member": "f",
    "f_viewer": "f",
    "g_owner": "g",
    "staff_owner": "staff",
}


def order_url(actors, who: str, order_id: str, action: str = "") -> str:
    org = actors.orgs[ORG_OF[who]]
    path = f"/v1/organizations/{org}/orders/{order_id}"
    return f"{path}/{action}" if action else path


async def read(client, actors, order_id: str, who: str = "b_owner") -> dict:
    r = await client.get(order_url(actors, who, order_id), headers=actors.h(who))
    assert r.status_code == 200, r.text
    return r.json()


async def act(client, actors, who: str, order_id: str, action: str, **body):
    """POST a transition with the current version (unless given)."""
    if "version" not in body:
        reader = "b_owner" if ORG_OF[who] not in ("f", "g") else f"{ORG_OF[who]}_owner"
        body["version"] = (await read(client, actors, order_id, reader))["version"]
    return await client.post(
        order_url(actors, who, order_id, action), json=body, headers=actors.h(who)
    )


def ok(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def code(r) -> tuple[int, str]:
    return r.status_code, r.json().get("code")


async def ordered(client, actors, vocab, db, winner: str = "f"):
    """Two quotations (``f`` and ``g``), the RFQ closed and ``winner``'s
    quotation awarded. Returns (rfq, invitations, quotations, order id)."""
    rfq, invitations, quotes = await two_quotes(client, actors, vocab, db)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], quotes[winner])
    assert r.status_code == 201, r.text
    return rfq, invitations, quotes, r.json()["order_id"]


async def confirmed(client, actors, vocab, db):
    rfq, invitations, quotes, order_id = await ordered(client, actors, vocab, db)
    ok(await act(client, actors, "f_owner", order_id, "confirm"))
    return rfq, invitations, quotes, order_id


async def notes_of(db, who_id: uuid.UUID, kind: str) -> list[dict]:
    rows = await db.scalars(
        select(Notifications.data).where(
            Notifications.user_id == who_id, Notifications.kind == kind
        )
    )
    return list(rows)


async def rfq_row(db, rfq_id: str) -> Rfq:
    row = await db.scalar(
        select(Rfq)
        .where(Rfq.id == uuid.UUID(rfq_id))
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def award_row(db, order_id: str) -> RfqAward:
    order = await db.get(Order, uuid.UUID(order_id), populate_existing=True)
    assert order is not None
    row = await db.scalar(
        select(RfqAward)
        .where(RfqAward.id == order.award_id)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def closes(db, rfq_id: str) -> list[dict]:
    rows = await db.scalars(
        select(AuditEvents.event_metadata).where(
            AuditEvents.target_id == uuid.UUID(rfq_id),
            AuditEvents.action == "rfq.closed",
        )
    )
    return list(rows)


# ───────────────────────── I-ORD-01 one order per award ─────────────────────────


async def test_one_order_per_award(client, db_session, actors, vocab):
    rfq, _, _, order_id = await ordered(client, actors, vocab, db_session)
    n = await db_session.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.rfq_id == uuid.UUID(rfq["id"]))
    )
    assert n == 1
    order = await read(client, actors, order_id)
    assert order["status"] == "pending_confirmation"
    assert order["actions"] == ["cancel"]  # the buyer owner, before confirmation
    assert (await read(client, actors, order_id, "f_owner"))["actions"] == [
        "confirm",
        "decline",
    ]


# ───────────────────────── I-ORD-02 not selected, once ─────────────────────────


async def test_confirm_tells_the_others_once(client, db_session, actors, vocab):
    rfq, invitations, quotes, order_id = await ordered(
        client, actors, vocab, db_session
    )
    g = actors.users["g_owner"]
    assert await notes_of(db_session, g, "rfq.not_selected") == []  # not at award
    order = ok(await act(client, actors, "f_owner", order_id, "confirm"))
    assert order["status"] == "confirmed" and order["confirmed_at"]
    assert await notes_of(db_session, g, "rfq.not_selected") == [
        {"invitation_id": invitations["g"]}
    ]
    told = await db_session.scalar(
        select(RfqInvitation.not_selected_at)
        .where(RfqInvitation.id == uuid.UUID(invitations["g"]))
        .execution_options(populate_existing=True)
    )
    assert told is not None
    # The buyer hears of the confirmation; the winner is never "not selected".
    assert await notes_of(db_session, actors.users["b_owner"], "order.confirmed") == [
        {"order_id": order_id}
    ]
    assert await notes_of(db_session, actors.users["f_owner"], "rfq.not_selected") == []

    # Cancelled after confirmation, re-awarded to g, confirmed by g: g is not
    # told again (it is the winner now, and was told once already).
    ok(
        await act(
            client,
            actors,
            "b_owner",
            order_id,
            "cancel",
            reason="buyer_changed_plans",
            note="Plans changed.",
        )
    )
    r = await award(client, actors, rfq["id"], quotes["g"])
    assert r.status_code == 201, r.text
    second = r.json()["order_id"]
    ok(await act(client, actors, "g_owner", second, "confirm"))
    assert len(await notes_of(db_session, g, "rfq.not_selected")) == 1
    # f's quotation is still submitted and f was never told: told now, once.
    assert await notes_of(db_session, actors.users["f_owner"], "rfq.not_selected") == [
        {"invitation_id": invitations["f"]}
    ]


# ───────────────────────── I-ORD-03 decline ─────────────────────────


async def test_decline_returns_the_rfq_to_closed(client, db_session, actors, vocab):
    rfq, _, quotes, order_id = await ordered(client, actors, vocab, db_session)
    r = await act(client, actors, "f_owner", order_id, "decline")
    assert code(r) == (422, "reason_required")
    r = await act(client, actors, "f_owner", order_id, "decline", reason="other")
    assert code(r) == (422, "reason_required")  # other needs a note
    r = await act(client, actors, "f_owner", order_id, "decline", reason="duplicate")
    assert code(r) == (422, "reason_required")  # a cancellation reason
    order = ok(
        await act(client, actors, "f_owner", order_id, "decline", reason="capacity")
    )
    assert order["status"] == "declined"
    assert order["ended_from"] == "pending_confirmation"
    assert order["end_reason"] == "capacity" and order["actions"] == []
    row = await rfq_row(db_session, rfq["id"])
    assert row.status == "closed" and row.active_award_id is None
    assert row.awarded_at is not None  # kept until the next award
    assert (await award_row(db_session, order_id)).status == "declined"
    assert await closes(db_session, rfq["id"]) == [
        {"reason": "manual"},
        {"reason": "award_ended"},
    ]
    assert await notes_of(db_session, actors.users["b_owner"], "order.declined") == [
        {"order_id": order_id}
    ]
    # Another award is allowed; the declined quotation is not.
    r = await award(client, actors, rfq["id"], quotes["f"])
    assert code(r) == (409, "quotation_already_awarded")
    r = await award(client, actors, rfq["id"], quotes["g"])
    assert r.status_code == 201, r.text


# ───────────────────────── I-ORD-04 buyer cancel before confirmation ───────────


async def test_buyer_cancel_before_confirmation(client, db_session, actors, vocab):
    rfq, _, _, order_id = await ordered(client, actors, vocab, db_session)
    r = await act(client, actors, "b_member", order_id, "cancel", reason="duplicate")
    assert code(r) == (403, "owner_required")
    r = await act(
        client, actors, "f_owner", order_id, "cancel", reason="factory_unable", note="x"
    )
    assert code(r) == (409, "order_state")  # the factory declines instead
    r = await act(client, actors, "b_owner", order_id, "cancel", reason="capacity")
    assert code(r) == (422, "reason_required")  # a decline reason
    order = ok(
        await act(client, actors, "b_owner", order_id, "cancel", reason="duplicate")
    )
    assert order["status"] == "cancelled"
    assert order["ended_from"] == "pending_confirmation" and order["end_note"] is None
    assert (await award_row(db_session, order_id)).status == "withdrawn"
    assert (await rfq_row(db_session, rfq["id"])).status == "closed"
    assert await notes_of(db_session, actors.users["f_owner"], "order.cancelled") == [
        {"order_id": order_id}
    ]
    assert await notes_of(db_session, actors.users["b_owner"], "order.cancelled") == []
    meta = await db_session.scalar(
        select(AuditEvents.event_metadata).where(
            AuditEvents.target_id == uuid.UUID(order_id),
            AuditEvents.action == "order.cancelled",
        )
    )
    assert meta == {"reason": "duplicate", "from": "pending_confirmation"}


# ───────────────────────── I-ORD-05 snapshot unchanged ─────────────────────────


async def test_snapshot_unchanged_by_later_changes(client, db_session, actors, vocab):
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    before = await read(client, actors, order_id)
    box = vocab["packaging_type:box"]
    label = await db_session.scalar(
        text("SELECT label_ar FROM vocabulary_values WHERE id = :i"), {"i": box}
    )
    await db_session.execute(
        text("UPDATE organizations SET name = 'Renamed factory' WHERE id = :i"),
        {"i": actors.orgs["f"]},
    )
    await db_session.execute(
        text("UPDATE factories SET name = 'Renamed profile' WHERE org_id = :i"),
        {"i": actors.orgs["f"]},
    )
    # The shared seeded vocabulary is renamed for this test only.
    await db_session.execute(
        text("UPDATE vocabulary_values SET label_ar = :l WHERE id = :i"),
        {"l": f"{label} (جديد)", "i": box},
    )
    await db_session.commit()
    try:
        ok(await act(client, actors, "f_owner", order_id, "confirm"))
        after = await read(client, actors, order_id)
    finally:
        await db_session.execute(
            text("UPDATE vocabulary_values SET label_ar = :l WHERE id = :i"),
            {"l": label, "i": box},
        )
        await db_session.commit()
    for key in (
        "factory_name",
        "buyer_name",
        "items",
        "charges",
        "total",
        "snapshot_sha256",
        "rfq_title",
    ):
        assert after[key] == before[key], key
    order = await db_session.get(Order, uuid.UUID(order_id), populate_existing=True)
    assert order is not None
    from packly.modules.orders import service as orders
    from packly.modules.orders.snapshot import snapshot_sha256

    assert snapshot_sha256(await orders.stored_terms(db_session, order)) == (
        order.snapshot_sha256
    )


# ───────────────────────── I-ORD-06 roles and sides ─────────────────────────

# Expected answer of each caller, by action, at a state the action starts
# from. "ok" is checked once per action in the tests below.
MATRIX = {
    "confirm": {
        "b_owner": (404, "not_found"),
        "f_member": (403, "owner_required"),
        "f_viewer": (403, "forbidden"),
        "g_owner": (404, "not_found"),
        "c_owner": (404, "not_found"),
        "staff_owner": (404, "not_found"),
    },
    "decline": {
        "b_owner": (404, "not_found"),
        "f_member": (403, "owner_required"),
        "f_viewer": (403, "forbidden"),
        "g_owner": (404, "not_found"),
    },
    "cancel": {
        "b_member": (403, "owner_required"),
        "b_viewer": (403, "forbidden"),
        "c_owner": (404, "not_found"),
        "g_owner": (404, "not_found"),
        "staff_owner": (404, "not_found"),
    },
}
MATRIX_CONFIRMED = {
    "start": {
        "b_owner": (404, "not_found"),
        "f_viewer": (403, "forbidden"),
        "g_owner": (404, "not_found"),
        "c_owner": (404, "not_found"),
    },
    "request-completion": {
        "b_owner": (404, "not_found"),
        "f_viewer": (403, "forbidden"),
        "g_owner": (404, "not_found"),
    },
    "complete": {
        "f_owner": (404, "not_found"),
        "b_member": (403, "owner_required"),
        "b_viewer": (403, "forbidden"),
        "c_owner": (404, "not_found"),
    },
    "cancel": {
        "f_member": (403, "owner_required"),
        "f_viewer": (403, "forbidden"),
        "b_member": (403, "owner_required"),
    },
}


async def _sweep(client, actors, order_id: str, matrix: dict, version: int) -> None:
    body = {"version": version, "reason": "duplicate", "note": "n"}
    for action, expected in matrix.items():
        for who, want in expected.items():
            payload = body if action == "cancel" else {"version": version}
            r = await client.post(
                order_url(actors, who, order_id, action),
                json=payload,
                headers=actors.h(who),
            )
            assert code(r) == want, (action, who, r.text)


async def test_role_and_side_sweep(client, db_session, actors, vocab):
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    order = await read(client, actors, order_id)
    await _sweep(client, actors, order_id, MATRIX, order["version"])
    # Nothing changed.
    assert (await read(client, actors, order_id))["version"] == order["version"]
    ok(await act(client, actors, "f_owner", order_id, "confirm"))
    order = await read(client, actors, order_id)
    await _sweep(client, actors, order_id, MATRIX_CONFIRMED, order["version"])
    assert (await read(client, actors, order_id))["version"] == order["version"]


@pytest.mark.parametrize(
    ("who", "expected"),
    [
        ("b_owner", ["complete", "cancel"]),
        ("b_member", []),
        ("b_viewer", []),
        ("f_owner", ["start", "request_completion", "cancel"]),
        ("f_member", ["start", "request_completion"]),
        ("f_viewer", []),
    ],
)
async def test_actions_per_caller(client, db_session, actors, vocab, who, expected):
    _, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    assert (await read(client, actors, order_id, who))["actions"] == expected
    r = await client.get(
        f"/v1/organizations/{actors.orgs[ORG_OF[who]]}/orders", headers=actors.h(who)
    )
    (summary,) = [o for o in r.json()["items"] if o["id"] == order_id]
    assert summary["actions"] == expected


async def test_bodies_and_versions(client, db_session, actors, vocab):
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    order = await read(client, actors, order_id)
    stale = order["version"] - 1 if order["version"] > 1 else order["version"] + 5
    r = await act(client, actors, "f_owner", order_id, "confirm", version=stale)
    assert code(r) == (409, "version_mismatch")
    r = await act(client, actors, "f_owner", order_id, "confirm", reason="capacity")
    assert code(r) == (422, "validation_error")
    r = await act(client, actors, "f_owner", order_id, "confirm", note="hello")
    assert code(r) == (422, "validation_error")
    r = await act(client, actors, "f_owner", order_id, "confirm", extra=1)
    assert r.status_code == 422
    r = await act(client, actors, "f_owner", order_id, "confirm", reason="nonsense")
    assert r.status_code == 422
    r = await act(client, actors, "f_owner", order_id, "confirm", note="x" * 1001)
    assert r.status_code == 422
    assert (await read(client, actors, order_id))["status"] == "pending_confirmation"


# ───────────────────────── I-ORD-07 event chain ─────────────────────────


async def test_event_chain(client, db_session, actors, vocab):
    _, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    ok(await act(client, actors, "f_member", order_id, "start"))
    ok(
        await act(
            client,
            actors,
            "f_member",
            order_id,
            "request-completion",
            note="Delivered.",
        )
    )
    order = ok(await act(client, actors, "b_owner", order_id, "complete"))
    assert order["status"] == "completed" and order["actions"] == []
    chain = [
        (e["seq"], e["kind"], e["from_status"], e["to_status"], e["actor_side"])
        for e in order["events"]
    ]
    assert chain == [
        (1, "transition", None, "pending_confirmation", "buyer"),
        (2, "transition", "pending_confirmation", "confirmed", "factory"),
        (3, "transition", "confirmed", "in_progress", "factory"),
        (4, "completion_requested", "in_progress", "in_progress", "factory"),
        (5, "transition", "in_progress", "completed", "buyer"),
    ]
    assert order["events"][3]["note"] == "Delivered."
    actions = list(
        await db_session.scalars(
            select(AuditEvents.action)
            .where(AuditEvents.target_id == uuid.UUID(order_id))
            # occurred_at is now(), equal within one transaction: the uuid7
            # id (monotonic per process) gives the recording order.
            .order_by(AuditEvents.occurred_at, AuditEvents.id)
        )
    )
    assert actions == [
        "order.confirmed",
        "order.started",
        "order.completion_requested",
        "order.completed",
    ]
    for kind in ("order.started", "order.completion_requested"):
        assert await notes_of(db_session, actors.users["b_owner"], kind) == [
            {"order_id": order_id}
        ]
    assert await notes_of(db_session, actors.users["f_member"], "order.completed") == [
        {"order_id": order_id}
    ]
    # Viewers are never notified (PD5-37).
    assert await notes_of(db_session, actors.users["b_viewer"], "order.started") == []
    # Completion keeps the award and the RFQ as they are.
    events = await db_session.scalar(
        select(func.count())
        .select_from(OrderEvent)
        .where(OrderEvent.order_id == uuid.UUID(order_id))
    )
    assert events == 5
    assert (await award_row(db_session, order_id)).status == "active"


# ───────────────────────── I-ORD-08 complete ─────────────────────────


async def test_complete_from_confirmed(client, db_session, actors, vocab):
    rfq, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    r = await act(client, actors, "b_member", order_id, "complete")
    assert code(r) == (403, "owner_required")
    order = ok(await act(client, actors, "b_owner", order_id, "complete"))
    assert order["status"] == "completed" and order["started_at"] is None
    assert (await rfq_row(db_session, rfq["id"])).status == "awarded"
    r = await act(client, actors, "b_owner", order_id, "complete")
    assert code(r) == (409, "order_state")


async def test_complete_refused_before_confirmation(client, db_session, actors, vocab):
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    r = await act(client, actors, "b_owner", order_id, "complete")
    assert code(r) == (409, "order_state")


# ───────────────────────── I-ORD-09 cancel after confirmation ─────────────────


@pytest.mark.parametrize("started", [False, True])
@pytest.mark.parametrize("who", ["b_owner", "f_owner"])
async def test_cancel_after_confirmation(
    client, db_session, actors, vocab, who, started
):
    rfq, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    if started:
        ok(await act(client, actors, "f_member", order_id, "start"))
    reason = "buyer_changed_plans" if who == "b_owner" else "factory_unable"
    r = await act(client, actors, who, order_id, "cancel", reason=reason)
    assert code(r) == (422, "reason_required")  # a note is required now
    r = await act(client, actors, who, order_id, "cancel", reason=reason, note="   ")
    assert code(r) == (422, "reason_required")
    order = ok(
        await act(client, actors, who, order_id, "cancel", reason=reason, note="Sorry.")
    )
    stage = "in_progress" if started else "confirmed"
    assert order["status"] == "cancelled" and order["ended_from"] == stage
    assert order["end_note"] == "Sorry." and order["confirmed_at"] is not None
    assert (await award_row(db_session, order_id)).status == "cancelled"
    assert (await rfq_row(db_session, rfq["id"])).status == "closed"
    other = "f_owner" if who == "b_owner" else "b_owner"
    assert await notes_of(db_session, actors.users[other], "order.cancelled") == [
        {"order_id": order_id}
    ]
    event = order["events"][-1]
    assert (event["reason"], event["note"]) == (reason, "Sorry.")


# ───────────────────────── I-ORD-10 no cancellation after completion ──────────


async def test_no_cancel_after_completion(client, db_session, actors, vocab):
    _, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    ok(await act(client, actors, "b_owner", order_id, "complete"))
    for who, reason in (("b_owner", "duplicate"), ("f_owner", "factory_unable")):
        r = await act(client, actors, who, order_id, "cancel", reason=reason, note="n")
        assert code(r) == (409, "order_state")
    for who, action in (("f_owner", "start"), ("f_member", "request-completion")):
        assert code(await act(client, actors, who, order_id, action)) == (
            409,
            "order_state",
        )


# ───────────────────────── I-ORD-11 completion request ─────────────────────────


async def test_completion_request(client, db_session, actors, vocab):
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    r = await act(client, actors, "f_member", order_id, "request-completion")
    assert code(r) == (409, "order_state")  # before confirmation
    ok(await act(client, actors, "f_owner", order_id, "confirm"))
    r = await act(client, actors, "f_viewer", order_id, "request-completion")
    assert code(r) == (403, "forbidden")
    r = await act(
        client, actors, "f_member", order_id, "request-completion", reason="other"
    )
    assert code(r) == (422, "validation_error")
    order = ok(await act(client, actors, "f_member", order_id, "request-completion"))
    assert order["status"] == "confirmed" and order["completion_requested_at"]
    assert "request_completion" not in order["actions"]
    r = await act(client, actors, "f_owner", order_id, "request-completion")
    assert code(r) == (409, "completion_already_requested")
    ok(await act(client, actors, "f_member", order_id, "start"))
    r = await act(client, actors, "f_owner", order_id, "request-completion")
    assert code(r) == (409, "completion_already_requested")
    # Nothing completes on its own.
    assert (await read(client, actors, order_id))["status"] == "in_progress"


async def test_completion_request_from_in_progress_and_after_end(
    client, db_session, actors, vocab
):
    _, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    ok(await act(client, actors, "f_owner", order_id, "start"))
    order = ok(await act(client, actors, "f_owner", order_id, "request-completion"))
    assert order["status"] == "in_progress"
    ok(
        await act(
            client,
            actors,
            "b_owner",
            order_id,
            "cancel",
            reason="delivery_delayed",
            note="n",
        )
    )
    # After an end, no completion request (the request was made, so the
    # state check comes first).
    r = await act(client, actors, "f_member", order_id, "request-completion")
    assert code(r) == (409, "order_state")


async def test_no_completion_request_after_a_factory_cancel(
    client, db_session, actors, vocab
):
    _, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    ok(
        await act(
            client,
            actors,
            "f_owner",
            order_id,
            "cancel",
            reason="factory_unable",
            note="n",
        )
    )
    r = await act(client, actors, "f_member", order_id, "request-completion")
    assert code(r) == (409, "order_state")


# ───────────────────────── I-ORD-12 re-sourcing without reopening ─────────────


async def test_resourcing_without_reopening(client, db_session, actors, vocab):
    rfq, invitations, quotes, order_id = await confirmed(
        client, actors, vocab, db_session
    )
    ended = ok(
        await act(
            client,
            actors,
            "f_owner",
            order_id,
            "cancel",
            reason="factory_unable",
            note="n",
        )
    )
    row = await rfq_row(db_session, rfq["id"])
    assert row.status == "closed"
    # Not reopened: no invitation, submission, revision or withdrawal.
    r = await client.post(
        f"{base(actors)}/{rfq['id']}/invitations",
        json={"factory_org_ids": [str(actors.orgs["g"])]},
        headers=actors.key("b_member"),
    )
    assert code(r) == (409, "rfq_not_published"), r.text
    g_url = f"{fac(actors, 'g')}/{invitations['g']}/quotation"
    current = (await client.get(g_url, headers=actors.h("g_owner"))).json()
    r = await client.post(
        f"{g_url}/draft/from-current",
        json={"version": current["version"]},
        headers=actors.h("g_owner"),
    )
    assert code(r) == (409, "rfq_not_published"), r.text
    r = await client.put(
        f"{g_url}/draft",
        json=draft_body(rfq) | {"version": current["version"]},
        headers=actors.h("g_owner"),
    )
    assert code(r) == (409, "rfq_not_published"), r.text
    r = await client.post(
        f"{g_url}/withdraw",
        json={"version": current["version"], "reason": "capacity"},
        headers=actors.h("g_owner"),
    )
    assert code(r) == (409, "rfq_not_published"), r.text
    # The ended quotation cannot be awarded again; another factory's can.
    r = await award(client, actors, rfq["id"], quotes["f"])
    assert code(r) == (409, "quotation_already_awarded")
    r = await award(client, actors, rfq["id"], quotes["g"])
    assert r.status_code == 201, r.text
    second = r.json()["order_id"]
    assert second != order_id
    row = await rfq_row(db_session, rfq["id"])
    assert row.status == "awarded"
    # Both histories intact.
    after = await read(client, actors, order_id)
    for key in ("status", "ended_at", "ended_from", "end_reason", "end_note", "events"):
        assert after[key] == ended[key], key
    assert (await award_row(db_session, order_id)).status == "cancelled"
    assert (await award_row(db_session, second)).status == "active"
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/orders", headers=actors.h("b_owner")
    )
    ids = {o["id"] for o in r.json()["items"]}
    assert {order_id, second} <= ids


async def test_no_transition_reaches_another_partys_order(
    client, db_session, actors, vocab
):
    """S-10: an order of another party is 404 under every route."""
    _, _, _, order_id = await ordered(client, actors, vocab, db_session)
    for who, action in (
        ("g_owner", "confirm"),
        ("g_owner", "cancel"),
        ("c_owner", "complete"),
        ("c_owner", "cancel"),
    ):
        r = await client.post(
            order_url(actors, who, order_id, action),
            json={"version": 1, "reason": "duplicate", "note": "n"},
            headers=actors.h(who),
        )
        assert r.status_code == 404, (who, action, r.text)
    r = await client.post(
        order_url(actors, "f_owner", str(uuid.uuid4()), "confirm"),
        json={"version": 1},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 404


# ───────────────────────── the buyer's contact ─────────────────────────


async def test_factory_reads_the_contact_after_confirming(
    client, db_session, actors, vocab
):
    rfq, invitations, _, order_id = await ordered(client, actors, vocab, db_session)
    await db_session.execute(
        text("UPDATE rfqs SET contact_name = 'Nour', contact_phone = :p WHERE id = :i"),
        {"p": "+201012345678", "i": rfq["id"]},
    )
    contact = {"name": "Nour", "phone": "+201012345678"}
    r = await client.get(
        f"/v1/organizations/{actors.orgs['f']}/rfq-invitations/{invitations['f']}",
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200 and "+201012345678" not in r.text
    assert (await read(client, actors, order_id))["buyer_contact"] == contact
    assert (await read(client, actors, order_id, "f_owner"))["buyer_contact"] is None
    ok(await act(client, actors, "f_owner", order_id, "confirm"))
    assert (await read(client, actors, order_id, "f_owner"))["buyer_contact"] == contact
