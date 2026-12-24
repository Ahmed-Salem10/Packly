"""Step 5.3: buyer reads, comparison, award and order reads (I-AWD-01–12,
U-08, U-09, S-13; E28–E35, E41; workflows section 5, A1)."""

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy import select, text

from packly.core.audit import AuditEvents
from packly.core.errors import AppError
from packly.modules.files import router as files_router
from packly.modules.files.models import Files
from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.notifications.models import Notifications
from packly.modules.orders import service as orders
from packly.modules.orders.models import Order, OrderDocument, OrderEvent
from packly.modules.sourcing.models import QuotationAttachment, RfqAttachment
from tests.phase5.conftest import (
    accept,
    award,
    award_url,
    base,
    close_rfq,
    draft_body,
    fac,
    invite,
    line,
    make_due,
    make_factory,
    published_rfq,
    quoted,
    submit_quote,
    two_quotes,
    upload,
)
from tests.phase5.test_staff_support import staffed  # noqa: F401  (fixture)

COLUMN_KEYS = {
    "quotation_id",
    "status",
    "factory",
    "revision",
    "coverage",
    "cells",
    "awardable",
    "not_awardable_reason",
}


def q_url(actors, rfq_id: str, tail: str = "") -> str:
    return f"{base(actors)}/{rfq_id}/quotations{tail}"


def orders_url(actors, org: str, tail: str = "") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/orders{tail}"


async def _rfq(client, actors, rfq_id: str, who="b_owner") -> dict:
    r = await client.get(f"{base(actors)}/{rfq_id}", headers=actors.h(who))
    assert r.status_code == 200, r.text
    return r.json()


async def _buyer_quote(client, actors, rfq_id: str, quotation_id: str) -> dict:
    r = await client.get(
        q_url(actors, rfq_id, f"/{quotation_id}"), headers=actors.h("b_viewer")
    )
    assert r.status_code == 200, r.text
    return r.json()


# ───────────────────────── I-AWD-01, 02 (U-09) ─────────────────────────


async def test_comparison_values_flags_and_no_ranking(
    client, db_session, actors, vocab
):
    rfq, _, quotes = await two_quotes(client, actors, vocab, db_session)
    r = await client.get(
        f"{base(actors)}/{rfq['id']}/comparison", headers=actors.h("b_viewer")
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["name"] for i in body["rfq"]["items"]] == ["Pizza box 30 cm", "Lid"]
    f, g = body["columns"]  # invitation order (FR-AWD-05)
    for column in (f, g):
        assert set(column) == COLUMN_KEYS  # no score, rank or recommendation
        assert column["awardable"] is False
        assert column["not_awardable_reason"] == "rfq_not_closed"
    assert f["quotation_id"] == quotes["f"]["id"]
    assert f["coverage"] == {"quoted_items": 2, "rfq_items": 2}
    assert f["revision"]["like_for_like"] is True
    assert f["revision"]["zero_price"] is False
    assert Decimal(f["revision"]["items_subtotal"]) == Decimal("3000.00")
    assert Decimal(f["revision"]["charges_total"]) == Decimal("100.00")
    assert Decimal(f["revision"]["total_excluding_vat"]) == Decimal("3100.00")
    assert Decimal(f["revision"]["tax_amount"]) == Decimal("434.00")
    assert Decimal(f["revision"]["total"]) == Decimal("3534.00")
    assert f["revision"]["vat_treatment"] == "vat_added"
    assert f["revision"]["estimated_days"] == 10 + 14
    assert [c["kind"] for c in f["revision"]["charges"]] == ["setup"]

    assert g["coverage"] == {"quoted_items": 1, "rfq_items": 2}
    assert g["revision"]["like_for_like"] is False
    assert g["revision"]["zero_price"] is True
    assert g["revision"]["vat_treatment"] == "no_vat"
    first, second = g["cells"]
    assert first["not_quoted"] is False
    assert first["line"]["quantity_differs"] is True
    assert first["line"]["deviation_note"] == "Pallet multiple"
    # Not quoted: no line and no value, never a zero price (PD5-20).
    assert second == {
        "rfq_item_id": rfq["items"][1]["id"],
        "not_quoted": True,
        "line": None,
    }
    assert Decimal(g["revision"]["items_subtotal"]) == Decimal("0.00")
    assert g["revision"]["estimated_days"] == 5 + 7

    await close_rfq(client, actors, rfq["id"])
    r = await client.get(
        f"{base(actors)}/{rfq['id']}/comparison", headers=actors.h("b_viewer")
    )
    assert [c["awardable"] for c in r.json()["columns"]] == [True, True]


async def test_comparison_flags_expiry(client, db_session, actors, vocab):
    rfq, _, quotes = await two_quotes(client, actors, vocab, db_session)
    await _set_valid_until(db_session, quotes["g"]["current_revision"]["id"], days=-1)
    await _set_valid_until(db_session, quotes["f"]["current_revision"]["id"], days=2)
    await close_rfq(client, actors, rfq["id"])
    r = await client.get(
        f"{base(actors)}/{rfq['id']}/comparison", headers=actors.h("b_viewer")
    )
    f, g = r.json()["columns"]
    assert f["revision"]["expiring_soon"] is True and f["revision"]["expired"] is False
    assert g["revision"]["expired"] is True
    assert g["not_awardable_reason"] == "quotation_expired"


async def _set_valid_until(db, revision_id: str, days: int) -> None:
    """A test-only shortcut past the immutability trigger (inside the test's
    transaction): real validity only moves by the calendar."""
    await db.execute(
        text(
            "ALTER TABLE quotation_revisions DISABLE TRIGGER quotation_revision_immutable"
        )
    )
    await db.execute(
        text(
            "UPDATE quotation_revisions SET valid_until ="
            " (clock_timestamp() AT TIME ZONE 'Africa/Cairo')::date + CAST(:d AS integer)"
            " WHERE id = :i"
        ),
        {"i": uuid.UUID(revision_id), "d": days},
    )
    await db.execute(
        text(
            "ALTER TABLE quotation_revisions ENABLE TRIGGER quotation_revision_immutable"
        )
    )
    await db.commit()


# ───────────────────────── I-AWD-09, 12 (U-08) ─────────────────────────


async def test_visibility_history_and_withdrawn(client, db_session, actors, vocab):
    rfq, invitations, quotes = await two_quotes(client, actors, vocab, db_session)
    a = rfq["items"][0]
    f_rev1 = quotes["f"]["current_revision"]["id"]
    # f revises: revision 2 becomes current, revision 1 superseded.
    url = f"{fac(actors)}/{invitations['f']}/quotation"
    r = await client.post(
        f"{url}/draft/from-current",
        json={"version": quotes["f"]["version"]},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    f2 = await submit_quote(
        client, actors, invitations["f"], draft_body(rfq, lines=[line(a, "2.40")])
    )
    # A new draft is never visible to the buyer.
    r = await client.post(
        f"{url}/draft/from-current",
        json={"version": f2["version"]},
        headers=actors.h("f_member"),
    )
    draft_id = r.json()["draft"]["id"]
    # g withdraws.
    r = await client.post(
        f"{fac(actors, 'g')}/{invitations['g']}/quotation/withdraw",
        json={"version": quotes["g"]["version"], "reason": "capacity"},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 200, r.text

    r = await client.get(q_url(actors, rfq["id"]), headers=actors.h("b_viewer"))
    listed = {q["id"]: q for q in r.json()}
    assert listed[quotes["f"]["id"]]["current_revision_no"] == 2
    assert listed[quotes["f"]["id"]]["coverage"] == {"quoted_items": 1, "rfq_items": 2}
    assert listed[quotes["g"]["id"]]["status"] == "withdrawn"
    assert listed[quotes["g"]["id"]]["withdraw_reason"] == "capacity"
    assert listed[quotes["g"]["id"]]["total"] is None
    assert listed[quotes["g"]["id"]]["awardable"] is False

    f_read = await _buyer_quote(client, actors, rfq["id"], quotes["f"]["id"])
    assert f_read["current_revision"]["revision_no"] == 2
    assert f_read["current_revision"]["offer_state"] == "current"
    assert [h["revision_no"] for h in f_read["history"]] == [1]
    assert f_read["history"][0]["offer_state"] == "superseded"
    assert f_read["history"][0]["is_current"] is False
    assert f_read["history"][0]["lines"]  # with contents (PD5-57 b)
    assert "draft" not in f_read

    g_read = await _buyer_quote(client, actors, rfq["id"], quotes["g"]["id"])
    assert g_read["current_revision"] is None
    assert [h["offer_state"] for h in g_read["history"]] == ["withdrawn"]

    rev = q_url(actors, rfq["id"], f"/{quotes['f']['id']}/revisions")
    r = await client.get(f"{rev}/{f_rev1}", headers=actors.h("b_viewer"))
    assert r.status_code == 200 and r.json()["offer_state"] == "superseded"
    r = await client.get(f"{rev}/{draft_id}", headers=actors.h("b_viewer"))
    assert r.status_code == 404
    g_rev = quotes["g"]["current_revision"]["id"]
    r = await client.get(
        q_url(actors, rfq["id"], f"/{quotes['g']['id']}/revisions/{g_rev}"),
        headers=actors.h("b_viewer"),
    )
    assert r.status_code == 200 and r.json()["offer_state"] == "withdrawn"

    r = await client.get(
        f"{base(actors)}/{rfq['id']}/comparison", headers=actors.h("b_viewer")
    )
    assert [c["quotation_id"] for c in r.json()["columns"]] == [quotes["f"]["id"]]

    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], quotes["g"])
    assert r.status_code == 409 and r.json()["code"] == "quotation_not_submitted"
    stale = quotes["f"] | {"current_revision": {"id": f_rev1}}
    r = await award(client, actors, rfq["id"], stale)
    assert r.status_code == 409 and r.json()["code"] == "revision_superseded"
    assert r.json()["details"]["current_revision_id"] == f2["current_revision"]["id"]


async def test_buyer_never_sees_unsubmitted_quotation(
    client, db_session, actors, vocab
):
    rfq, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    r = await client.get(q_url(actors, rfq["id"]), headers=actors.h("b_viewer"))
    assert r.json() == []
    r = await client.get(
        q_url(actors, rfq["id"], f"/{q['id']}"), headers=actors.h("b_viewer")
    )
    assert r.status_code == 404
    await close_rfq(client, actors, rfq["id"])
    r = await client.post(
        award_url(actors, rfq["id"]),
        json={
            "quotation_id": q["id"],
            "revision_id": q["draft"]["id"],
            "version": (await _rfq(client, actors, rfq["id"]))["version"],
        },
        headers=actors.key("b_owner"),
    )
    assert r.status_code == 404


async def test_other_organizations_get_404(client, db_session, actors, vocab):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    c_base = f"/v1/organizations/{actors.orgs['c']}/rfqs/{rfq['id']}"
    for path in ("/quotations", f"/quotations/{q['id']}", "/comparison"):
        r = await client.get(c_base + path, headers=actors.h("c_owner"))
        assert r.status_code == 404, path
    r = await client.get(q_url(actors, rfq["id"]), headers=actors.h("f_owner"))
    assert r.status_code == 404
    r = await client.get(q_url(actors, rfq["id"]), headers=actors.h("staff_owner"))
    assert r.status_code == 404


# ───────────────────────── I-AWD-03–08, 11 ─────────────────────────


async def test_award_roles_and_state(client, db_session, actors, vocab):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_closed"
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q, who="b_member")
    assert r.status_code == 403 and r.json()["code"] == "owner_required"
    r = await award(client, actors, rfq["id"], q, who="b_viewer")
    assert r.status_code == 403
    r = await client.post(
        award_url(actors, rfq["id"]),
        json={
            "quotation_id": q["id"],
            "revision_id": q["current_revision"]["id"],
            "version": 1,
        },
        headers=actors.key("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "version_mismatch"
    r = await client.post(
        award_url(actors, rfq["id"]),
        json={
            "quotation_id": str(uuid.uuid4()),
            "revision_id": q["current_revision"]["id"],
            "version": 1,
        },
        headers=actors.key("b_owner"),
    )
    assert r.status_code == 404

    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    again = await award(client, actors, rfq["id"], q)
    assert again.status_code == 409 and again.json()["code"] == "award_exists"
    assert (
        await db_session.scalar(
            select(sa.func.count())
            .select_from(Order)
            .where(Order.rfq_id == uuid.UUID(rfq["id"]))
        )
        == 1
    )


async def test_award_refused_on_cancelled_rfq(client, db_session, actors, vocab):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    closed = await close_rfq(client, actors, rfq["id"])
    r = await client.post(
        f"{base(actors)}/{rfq['id']}/cancel",
        json={"version": closed["version"], "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_awardable"


async def test_award_eligibility_refusals(client, db_session, actors, vocab):
    rfq, inv_id, q = await quoted(client, actors, vocab, db_session)
    await close_rfq(client, actors, rfq["id"])
    rid = q["current_revision"]["id"]

    await _set_valid_until(db_session, rid, days=-1)
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "quotation_expired"
    await _set_valid_until(db_session, rid, days=10)

    # Not accepted any more (not reachable through the API once submitted;
    # the award re-checks it anyway, workflow step 7).
    await db_session.execute(
        text(
            "UPDATE rfq_invitations SET status = 'declined', decline_reason ="
            " 'capacity' WHERE id = :i"
        ),
        {"i": uuid.UUID(inv_id)},
    )
    await db_session.commit()
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "invitation_not_accepted"
    await db_session.execute(
        text(
            "UPDATE rfq_invitations SET status = 'accepted', decline_reason = NULL"
            " WHERE id = :i"
        ),
        {"i": uuid.UUID(inv_id)},
    )
    await db_session.commit()

    # Verification revoked since the invitation (workflow step 8).
    grant = await db_session.scalar(
        text("SELECT verification_grant_id FROM organizations WHERE id = :o"),
        {"o": actors.orgs["f"]},
    )
    await db_session.execute(
        text(
            "UPDATE organizations SET verified = false, verification_grant_id = NULL"
            " WHERE id = :o"
        ),
        {"o": actors.orgs["f"]},
    )
    await db_session.commit()
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "factory_not_verified"
    await db_session.execute(
        text(
            "UPDATE organizations SET verified = true, verification_grant_id = :g"
            " WHERE id = :o"
        ),
        {"o": actors.orgs["f"], "g": grant},
    )
    await db_session.commit()

    # A buyer member joins the factory (PD5-35).
    db_session.add(
        Memberships(
            user_id=actors.users["b_member"],
            organization_id=actors.orgs["f"],
            role=MembershipType.member,
        )
    )
    await db_session.commit()
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "conflict_of_interest"
    assert r.json()["details"]["organization_ids"] == [str(actors.orgs["f"])]
    await db_session.execute(
        text("DELETE FROM memberships WHERE user_id = :u AND organization_id = :o"),
        {"u": actors.users["b_member"], "o": actors.orgs["f"]},
    )
    await db_session.commit()

    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    # The award ends (as R10 will in Step 5.4: pointer cleared first); the
    # same quotation can never be awarded again (workflow step 10).
    await db_session.execute(
        text("UPDATE rfqs SET status = 'closed', active_award_id = NULL WHERE id = :r"),
        {"r": uuid.UUID(rfq["id"])},
    )
    await db_session.execute(
        text(
            "UPDATE rfq_awards SET status = 'withdrawn', ended_at = clock_timestamp()"
            " WHERE rfq_id = :r"
        ),
        {"r": uuid.UUID(rfq["id"])},
    )
    await db_session.commit()
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 409 and r.json()["code"] == "quotation_already_awarded"


async def test_award_on_due_rfq_records_the_close_first(
    client, db_session, actors, vocab
):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    stale_version = (await _rfq(client, actors, rfq["id"]))["version"]
    await make_due(db_session, rfq["id"])
    r = await client.post(
        award_url(actors, rfq["id"]),
        json={
            "quotation_id": q["id"],
            "revision_id": q["current_revision"]["id"],
            "version": stale_version,  # before the close recorded now
        },
        headers=actors.key("b_owner"),
    )
    assert r.status_code == 201, r.text
    actions = list(
        await db_session.scalars(
            select(AuditEvents.action)
            .where(AuditEvents.target_id == uuid.UUID(rfq["id"]))
            # occurred_at is now(), equal within one transaction: the uuid7
            # id (monotonic per process) gives the recording order.
            .order_by(AuditEvents.occurred_at, AuditEvents.id)
        )
    )
    assert actions.count("rfq.closed") == 1
    assert actions[-1] == "award.created"
    closed = await db_session.scalar(
        select(AuditEvents.event_metadata).where(
            AuditEvents.target_id == uuid.UUID(rfq["id"]),
            AuditEvents.action == "rfq.closed",
        )
    )
    assert closed == {"reason": "deadline"}


async def test_award_replay_and_new_key(client, db_session, actors, vocab):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    closed = await close_rfq(client, actors, rfq["id"])
    key = uuid.uuid4().hex
    first = await award(
        client, actors, rfq["id"], q, key=key, version=closed["version"]
    )
    assert first.status_code == 201, first.text
    replay = await award(
        client, actors, rfq["id"], q, key=key, version=closed["version"]
    )
    assert replay.status_code == 201
    assert replay.headers.get("Idempotent-Replayed") == "true"
    assert replay.json() == first.json()
    fresh = await award(client, actors, rfq["id"], q)
    assert fresh.status_code == 409 and fresh.json()["code"] == "award_exists"

    # S-13: a removed member replaying their own key gets 404, not the body.
    await db_session.execute(
        text("DELETE FROM memberships WHERE user_id = :u AND organization_id = :o"),
        {"u": actors.users["b_owner"], "o": actors.orgs["b"]},
    )
    await db_session.commit()
    gone = await award(client, actors, rfq["id"], q, key=key, version=closed["version"])
    assert gone.status_code == 404
    assert "order_id" not in gone.text


async def test_award_creates_order_with_snapshot(
    client, db_session, actors, vocab, storage
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    spec = await upload(client, actors)
    rfq = await published_rfq(
        client,
        actors,
        vocab,
        items=[item_body_two(vocab)[0], item_body_two(vocab)[1]],
        attachments=[{"file_id": spec["id"], "item_position": None}],
    )
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    sheet = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    a, b = rfq["items"]
    q = await submit_quote(
        client,
        actors,
        inv["id"],
        draft_body(
            rfq,
            lines=[line(a, "2.3456", notes="Kraft liner")],
            charges=[{"kind": "tooling", "description": None, "amount": "250.00"}],
            attachments=[{"file_id": sheet["id"]}],
            commercial_notes="Price includes pallets",
        ),
    )
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["rfq"]["status"] == "awarded"
    assert body["rfq"]["award"]["order_id"] == body["order_id"]
    revision = q["current_revision"]

    order = await db_session.get(Order, uuid.UUID(body["order_id"]))
    assert order is not None
    # I-AWD-07: the snapshot equals the awarded revision.
    assert order.revision_id == uuid.UUID(revision["id"])
    assert order.status == "pending_confirmation"
    for field in (
        "items_subtotal",
        "charges_total",
        "tax_amount",
        "total",
        "tax_rate_percent",
    ):
        assert getattr(order, field) == Decimal(revision[field]), field
    assert order.vat_treatment == revision["vat_treatment"]
    assert order.valid_until.isoformat() == revision["valid_until"]
    assert order.commercial_notes == "Price includes pallets"
    assert order.rfq_item_count == 2
    # I-AWD-11: the unquoted item is excluded (PD5-54).
    assert order.excluded_items == [
        {
            "rfq_item_id": b["id"],
            "position": 2,
            "name": "Lid",
            "quantity": "500.000",
            "unit": "piece",
        }
    ]
    # U-07: the hash rebuilt from the stored rows matches.
    from packly.modules.orders.snapshot import snapshot_sha256

    assert snapshot_sha256(await orders.stored_terms(db_session, order)) == (
        order.snapshot_sha256
    )
    events = list(
        await db_session.scalars(
            select(OrderEvent).where(OrderEvent.order_id == order.id)
        )
    )
    assert [(e.seq, e.from_status, e.to_status) for e in events] == [
        (1, None, "pending_confirmation")
    ]
    meta = await db_session.scalar(
        select(AuditEvents.event_metadata).where(AuditEvents.action == "award.created")
    )
    assert meta == {
        "quotation_id": q["id"],
        "revision_id": revision["id"],
        "order_id": body["order_id"],
    }

    # I-AWD-10: both parties read the same order; others 404.
    b_read = await client.get(
        orders_url(actors, "b", f"/{body['order_id']}"), headers=actors.h("b_viewer")
    )
    f_read = await client.get(
        orders_url(actors, "f", f"/{body['order_id']}"), headers=actors.h("f_viewer")
    )
    assert b_read.status_code == 200 and f_read.status_code == 200, f_read.text
    shared = {"role", "rfq_id", "server_time", "actions", "factory_org_id"}
    assert {k: v for k, v in b_read.json().items() if k not in shared} == {
        k: v for k, v in f_read.json().items() if k not in shared
    }
    assert b_read.json()["role"] == "buyer" and f_read.json()["role"] == "factory"
    assert f_read.json()["rfq_id"] is None
    assert b_read.json()["actions"] == []
    item = b_read.json()["items"][0]
    assert item["unit_price"] == "2.3456"
    assert item["line_notes"] == "Kraft liner"
    assert item["packaging_type_label"] and item["material_label"]
    assert [d["source"] for d in b_read.json()["documents"]] == ["rfq", "quotation"]
    for who, org in (("g_owner", "g"), ("c_owner", "c"), ("staff_owner", "staff")):
        r = await client.get(
            orders_url(actors, org, f"/{body['order_id']}"), headers=actors.h(who)
        )
        assert r.status_code == 404, who
    r = await client.get(
        orders_url(actors, "g", f"/{body['order_id']}"), headers=actors.h("f_owner")
    )
    assert r.status_code == 404

    listed = await client.get(orders_url(actors, "f"), headers=actors.h("f_viewer"))
    assert [o["id"] for o in listed.json()["items"]] == [body["order_id"]]
    assert listed.json()["items"][0]["counterparty_name"] == order.buyer_name
    assert listed.json()["items"][0]["excluded_count"] == 1

    # E41: both parties download both documents; audited; files stay.
    for who, org in (("b_viewer", "b"), ("f_viewer", "f")):
        for file_id in (spec["id"], sheet["id"]):
            r = await client.get(
                orders_url(
                    actors, org, f"/{body['order_id']}/documents/{file_id}/content"
                ),
                headers=actors.h(who),
            )
            assert r.status_code == 200, (who, r.text)
            assert r.headers["X-Content-Type-Options"] == "nosniff"
    r = await client.get(
        orders_url(actors, "g", f"/{body['order_id']}/documents/{spec['id']}/content"),
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 404
    viewed = await db_session.scalar(
        select(sa.func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.action == "order.document_viewed")
    )
    assert viewed == 4

    # I-AWD-08 (factory side): the award is never in the factory's RFQ view.
    r = await client.get(f"{fac(actors)}/{inv['id']}", headers=actors.h("f_owner"))
    assert r.json()["rfq"]["award"] is None

    # rfq.awarded: the factory's owners and members, ids only.
    rows = list(
        await db_session.execute(
            select(Notifications.user_id, Notifications.data).where(
                Notifications.kind == "rfq.awarded"
            )
        )
    )
    assert {u for u, _ in rows} == {actors.users["f_owner"], actors.users["f_member"]}
    assert all(d == {"order_id": body["order_id"]} for _, d in rows)


def item_body_two(vocab) -> list[dict]:
    from tests.phase5.conftest import item_body

    return [item_body(vocab), item_body(vocab, name="Lid", quantity="500")]


async def test_quotation_attachment_download(
    client, db_session, actors, vocab, storage
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    sheet = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    q = await submit_quote(
        client,
        actors,
        inv["id"],
        draft_body(rfq, attachments=[{"file_id": sheet["id"]}]),
    )
    rid = q["current_revision"]["id"]
    url = q_url(
        actors,
        rfq["id"],
        f"/{q['id']}/revisions/{rid}/attachments/{sheet['id']}/content",
    )
    r = await client.get(url, headers=actors.h("b_viewer"))
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "private, no-store"
    assert (
        await db_session.scalar(
            select(sa.func.count())
            .select_from(AuditEvents)
            .where(AuditEvents.action == "quotation.attachment_viewed")
        )
        == 1
    )
    c_url = url.replace(str(actors.orgs["b"]), str(actors.orgs["c"]))
    r = await client.get(c_url, headers=actors.h("c_owner"))
    assert r.status_code == 404


# ─────────────────── S-06, S-07: deleted and referenced files ───────────────────

STAFF_REASON = {"X-Support-Reason": "customer_request"}


async def _order_with_documents(client, db_session, actors, vocab) -> dict:
    """An awarded order whose documents are an RFQ file (``spec``, owned by
    ``b``) and a quotation file (``sheet``, owned by ``f``)."""
    await make_factory(db_session, actors.orgs["f"], vocab)
    spec = await upload(client, actors)
    rfq = await published_rfq(
        client,
        actors,
        vocab,
        attachments=[{"file_id": spec["id"], "item_position": None}],
    )
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    sheet = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    q = await submit_quote(
        client,
        actors,
        inv["id"],
        draft_body(rfq, attachments=[{"file_id": sheet["id"]}]),
    )
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    return {
        "rfq": rfq,
        "inv": inv,
        "quote": q,
        "spec": uuid.UUID(spec["id"]),
        "sheet": uuid.UUID(sheet["id"]),
        "order_id": r.json()["order_id"],
    }


def _download_routes(actors, w: dict) -> list[tuple[str, str, str, dict, str]]:
    """(route, URL template with ``{file}``, caller, headers, 404 code) for
    every route that serves one of the order's files (architecture 5.3)."""
    rid = w["quote"]["current_revision"]["id"]
    staff = f"/v1/staff/sourcing/rfqs/{w['rfq']['id']}/files/{{file}}/content"
    return [
        (
            "E10",
            f"{base(actors)}/{w['rfq']['id']}/attachments/{{file}}/content",
            "b_viewer",
            {},
            "file_not_found",
        ),
        (
            "E20",
            f"{fac(actors)}/{w['inv']['id']}/attachments/{{file}}/content",
            "f_viewer",
            {},
            "not_found",
        ),
        (
            "E32",
            q_url(
                actors,
                w["rfq"]["id"],
                f"/{w['quote']['id']}/revisions/{rid}/attachments/{{file}}/content",
            ),
            "b_viewer",
            {},
            "not_found",
        ),
        (
            "E41 buyer",
            orders_url(actors, "b", f"/{w['order_id']}/documents/{{file}}/content"),
            "b_viewer",
            {},
            "not_found",
        ),
        (
            "E41 factory",
            orders_url(actors, "f", f"/{w['order_id']}/documents/{{file}}/content"),
            "f_viewer",
            {},
            "not_found",
        ),
        ("E48", staff, "staff_viewer", STAFF_REASON, "not_found"),
    ]


def _files_of(route: str, w: dict) -> tuple[uuid.UUID, ...]:
    if route in ("E10", "E20"):
        return (w["spec"],)
    if route == "E32":
        return (w["sheet"],)
    return (w["spec"], w["sheet"])


async def _audit_count(db_session) -> int:
    return await db_session.scalar(select(sa.func.count()).select_from(AuditEvents))


async def _file_state(db_session, file_id: uuid.UUID) -> tuple:
    return (
        await db_session.execute(
            select(Files.status, Files.deleted_at).where(Files.id == file_id)
        )
    ).one()


async def _references(db_session, w: dict) -> tuple[int, int, int]:
    files = (w["spec"], w["sheet"])
    counts = []
    for model in (RfqAttachment, QuotationAttachment, OrderDocument):
        counts.append(
            await db_session.scalar(
                select(sa.func.count())
                .select_from(model)
                .where(model.file_id.in_(files))
            )
        )
    return tuple(counts)


async def test_deleted_file_is_not_downloadable(
    client,
    db_session,
    staffed,  # noqa: F811
    vocab,
    storage,
):
    """S-06 (D4): once a file's status is ``deleted``, every route that served
    it answers 404 with its route's code, the same body as a random file ID,
    and writes no view or download audit event."""
    actors = staffed  # E48 is called by a staff viewer, the lowest staff role
    w = await _order_with_documents(client, db_session, actors, vocab)
    routes = _download_routes(actors, w)
    for route, url, who, headers, _code in routes:
        for file_id in _files_of(route, w):
            r = await client.get(
                url.format(file=file_id), headers=actors.h(who) | headers
            )
            assert r.status_code == 200, (route, r.text)
    references = await _references(db_session, w)
    assert references == (1, 1, 2)

    # The API refuses to delete an attached file (S-07), so the state is set
    # directly: this tests the download check itself.
    await db_session.execute(
        sa.update(Files)
        .where(Files.id.in_((w["spec"], w["sheet"])))
        .values(status="deleted", deleted_at=sa.func.now())
    )
    await db_session.commit()
    audits = await _audit_count(db_session)

    def body(resp) -> dict:  # request_id differs per request
        return {k: v for k, v in resp.json().items() if k != "request_id"}

    for route, url, who, headers, code in routes:
        for file_id in _files_of(route, w):
            r = await client.get(
                url.format(file=file_id), headers=actors.h(who) | headers
            )
            assert r.status_code == 404, (route, r.status_code, r.text)
            assert r.json()["code"] == code, (route, r.text)
            random = await client.get(
                url.format(file=uuid.uuid4()), headers=actors.h(who) | headers
            )
            assert (random.status_code, body(random)) == (404, body(r)), route

    assert await _audit_count(db_session) == audits
    for file_id in (w["spec"], w["sheet"]):
        status, deleted_at = await _file_state(db_session, file_id)
        assert status == "deleted" and deleted_at is not None
    assert await _references(db_session, w) == references


async def test_order_document_guard_refuses_directly(
    client, db_session, actors, vocab, storage
):
    """S-07 (D5): ``orders.refuse_attached_file_delete`` refuses a file that is
    an order document, on its own (no other hook involved), and changes
    nothing; a file that is not a document passes."""
    w = await _order_with_documents(client, db_session, actors, vocab)
    assert orders.refuse_attached_file_delete in files_router.DELETE_HOOKS
    loose = await upload(client, actors)  # a file that is no document
    references = await _references(db_session, w)
    audits = await _audit_count(db_session)
    for file_id in (w["spec"], w["sheet"]):
        with pytest.raises(AppError) as refused:
            await orders.refuse_attached_file_delete(db_session, file_id)
        assert (refused.value.code, refused.value.status) == ("file_in_use", 409)
        assert refused.value.message == "This file is an order document."
        assert await _file_state(db_session, file_id) == ("active", None)
    assert (
        await orders.refuse_attached_file_delete(db_session, uuid.UUID(loose["id"]))
        is None
    )
    assert await _references(db_session, w) == references
    assert await _audit_count(db_session) == audits


@pytest.mark.parametrize("only_order_guard", [False, True])
async def test_order_document_delete_is_refused_and_rolled_back(
    client, db_session, actors, vocab, storage, monkeypatch, only_order_guard
):
    """S-07 (D5): deleting an order document through the API returns 409
    ``file_in_use`` and rolls the whole transaction back: the soft delete's
    status change, any hook's writes and the audit. With ``only_order_guard``
    the order guard is the only registered hook, so the refusal is proved to
    come from it whatever the registration order."""
    w = await _order_with_documents(client, db_session, actors, vocab)
    if only_order_guard:
        monkeypatch.setattr(
            files_router, "DELETE_HOOKS", [orders.refuse_attached_file_delete]
        )
    references = await _references(db_session, w)
    for org, who, file_id in (
        ("b", "b_owner", w["spec"]),
        ("f", "f_owner", w["sheet"]),
    ):
        r = await client.delete(
            f"/v1/organizations/{actors.orgs[org]}/files/{file_id}",
            headers=actors.h(who),
        )
        assert r.status_code == 409, r.text
        assert r.json()["code"] == "file_in_use"
        if only_order_guard:
            assert r.json()["message"] == "This file is an order document."
        assert await _file_state(db_session, file_id) == ("active", None)
        deleted_audit = await db_session.scalar(
            select(sa.func.count())
            .select_from(AuditEvents)
            .where(
                AuditEvents.action == "file.deleted", AuditEvents.target_id == file_id
            )
        )
        assert deleted_audit == 0
        r = await client.get(
            orders_url(actors, org, f"/{w['order_id']}/documents/{file_id}/content"),
            headers=actors.h(who),
        )
        assert r.status_code == 200, r.text
    assert await _references(db_session, w) == references
