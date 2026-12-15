"""Phase 5, Step 5.4: order transitions under real concurrency (test plan
C-07 and the related races of workflows section 6).

The rig of ``test_sourcing_concurrency``: real HTTP requests on their own
connections to ``packly_e2e`` with real commits; a blocker holds the first
lock every contender takes (the RFQ for O2–O8, the order for O10 against
an end); once all contenders wait, it lets go. The outcome must be one of
the serial outcomes, with a consistent event chain, no 5xx and no deadlock.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/phase5/test_order_concurrency.py
"""

import uuid

import pytest
import sqlalchemy as sa

from tests import test_members_concurrency
from tests.phase5.test_sourcing_concurrency import (
    LOCK_RFQ,
    World,
    _award_call,
    _cleanup,
    _closed,
    _count,
    _no_new_deadlocks,
    _ok,
    _published,
    _race,
    _submitted,
    _world,
)
from tests.test_members_concurrency import Rig

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db

LOCK_ORDER = "SELECT id FROM orders WHERE id = :i FOR UPDATE"


def _orders(w: World, org: str) -> str:
    return f"/v1/organizations/{w.orgs[org]}/orders"


async def _ordered(rig: Rig, w: World) -> tuple[dict, dict, dict]:
    """f and g submitted, the RFQ closed, f awarded. (rfq, order read,
    g's submitted quotation)."""
    rfq = await _published(rig, w)
    _, qf = await _submitted(rig, w, rfq, "f")
    _, qg = await _submitted(rig, w, rfq, "g")
    closed = await _closed(rig, w, rfq)
    method, url, body, headers = _award_call(w, rfq, qf, closed["version"])
    awarded = await _ok(
        await rig.client.request(method, url, json=body, headers=headers), 201
    )
    order = await _ok(
        await rig.client.get(
            f"{_orders(w, 'b')}/{awarded['order_id']}", headers=w.h["b_owner"]
        )
    )
    return rfq, order, qg


def _call(w: World, who: str, org: str, order: dict, action: str, **body):
    return (
        "POST",
        f"{_orders(w, org)}/{order['id']}/{action}",
        {"version": order["version"], **body},
        w.h[who],
    )


async def _chain(rig: Rig, order: dict) -> list[tuple]:
    async with rig.observer.connect() as conn:
        rows = await conn.execute(
            sa.text(
                "SELECT seq, kind, from_status, to_status FROM order_events"
                " WHERE order_id = :o ORDER BY seq"
            ),
            {"o": uuid.UUID(order["id"])},
        )
        return [tuple(r) for r in rows]


async def _state(rig: Rig, rfq: dict, order: dict) -> tuple[str, str, str]:
    order_status = await _count(
        rig, "SELECT status FROM orders WHERE id = :i", i=uuid.UUID(order["id"])
    )
    award_status = await _count(
        rig,
        "SELECT a.status FROM rfq_awards a JOIN orders o ON o.award_id = a.id"
        " WHERE o.id = :i",
        i=uuid.UUID(order["id"]),
    )
    rfq_status = await _count(
        rig, "SELECT status FROM rfqs WHERE id = :i", i=uuid.UUID(rfq["id"])
    )
    return order_status, award_status, rfq_status


async def test_c07_confirm_against_buyer_cancel(rig):
    w = await _world(rig, factories=("f", "g"))
    try:
        rfq, order, _ = await _ordered(rig, w)
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            _call(w, "f_owner", "f", order, "confirm"),
            _call(w, "b_owner", "b", order, "cancel", reason="duplicate"),
        )
        assert outcomes.count(200) == 1, outcomes
        loser = next(o for o in outcomes if o != 200)
        assert loser in ((409, "version_mismatch"), (409, "order_state")), outcomes
        chain = await _chain(rig, order)
        state = await _state(rig, rfq, order)
        told = await _count(
            rig,
            "SELECT count(*) FROM rfq_invitations WHERE rfq_id = :r"
            " AND not_selected_at IS NOT NULL",
            r=uuid.UUID(rfq["id"]),
        )
        if outcomes[0] == 200:  # the confirmation won
            assert chain[-1] == (
                2,
                "transition",
                "pending_confirmation",
                "confirmed",
            )
            assert state == ("confirmed", "active", "awarded")
            assert told == 1
        else:  # the cancellation won
            assert chain[-1] == (
                2,
                "transition",
                "pending_confirmation",
                "cancelled",
            )
            assert state == ("cancelled", "withdrawn", "closed")
            assert told == 0
        assert len(chain) == 2
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_c07_both_owners_cancel_after_confirmation(rig):
    w = await _world(rig, factories=("f", "g"))
    try:
        rfq, order, _ = await _ordered(rig, w)
        order = await _ok(
            await rig.client.post(
                f"{_orders(w, 'f')}/{order['id']}/confirm",
                json={"version": order["version"]},
                headers=w.h["f_owner"],
            )
        )
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            _call(
                w, "f_owner", "f", order, "cancel", reason="factory_unable", note="n"
            ),
            _call(w, "b_owner", "b", order, "cancel", reason="duplicate", note="n"),
        )
        assert sorted(outcomes, key=str) == sorted(
            [200, (409, "version_mismatch")], key=str
        ) or sorted(outcomes, key=str) == sorted(
            [200, (409, "order_state")], key=str
        ), outcomes
        assert await _state(rig, rfq, order) == ("cancelled", "cancelled", "closed")
        chain = await _chain(rig, order)
        assert [c[0] for c in chain] == [1, 2, 3]
        assert chain[-1][2:] == ("confirmed", "cancelled")
        closes = await _count(
            rig,
            "SELECT count(*) FROM audit_events WHERE target_id = :i"
            " AND action = 'rfq.closed' AND metadata->>'reason' = 'award_ended'",
            i=uuid.UUID(rfq["id"]),
        )
        assert closes == 1
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_completion_request_against_cancel(rig):
    """O10 locks only the order; a cancellation locks RFQ → award → order.
    The order lock is common to both, so they serialise without a cycle."""
    w = await _world(rig, factories=("f", "g"))
    try:
        rfq, order, _ = await _ordered(rig, w)
        order = await _ok(
            await rig.client.post(
                f"{_orders(w, 'f')}/{order['id']}/confirm",
                json={"version": order["version"]},
                headers=w.h["f_owner"],
            )
        )
        outcomes = await _race(
            rig,
            LOCK_ORDER,
            {"i": uuid.UUID(order["id"])},
            _call(w, "f_member", "f", order, "request-completion"),
            _call(w, "b_owner", "b", order, "cancel", reason="duplicate", note="n"),
        )
        assert outcomes.count(200) == 1, outcomes
        assert next(o for o in outcomes if o != 200) in (
            (409, "version_mismatch"),
            (409, "order_state"),
        )
        chain = await _chain(rig, order)
        assert [c[0] for c in chain] == [1, 2, 3]
        status = (await _state(rig, rfq, order))[0]
        if outcomes[0] == 200:
            assert chain[-1][1] == "completion_requested" and status == "confirmed"
        else:
            assert chain[-1][3] == "cancelled" and status == "cancelled"
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)


async def test_decline_against_an_award_of_another_quotation(rig):
    """Re-sourcing under contention: the factory declines while the buyer
    awards g's quotation. Award first: refused (``award_exists``), then the
    decline. Decline first: the RFQ's version moved, so the award is stale
    (``version_mismatch``). Never two active awards."""
    w = await _world(rig, factories=("f", "g"))
    try:
        rfq, order, qg = await _ordered(rig, w)
        rfq_now = await _ok(
            await rig.client.get(f"{w.rfqs()}/{rfq['id']}", headers=w.h["b_owner"])
        )
        outcomes = await _race(
            rig,
            LOCK_RFQ,
            {"i": uuid.UUID(rfq["id"])},
            _call(w, "f_owner", "f", order, "decline", reason="capacity"),
            _award_call(w, rfq, qg, rfq_now["version"]),
        )
        assert outcomes[0] == 200, outcomes
        assert outcomes[1] in (
            (409, "award_exists"),
            (409, "version_mismatch"),
        ), outcomes
        assert await _state(rig, rfq, order) == ("declined", "declined", "closed")
        active = await _count(
            rig,
            "SELECT count(*) FROM rfq_awards WHERE rfq_id = :r AND status = 'active'",
            r=uuid.UUID(rfq["id"]),
        )
        assert active == 0
        await _no_new_deadlocks(rig)
    finally:
        await _cleanup(w)
