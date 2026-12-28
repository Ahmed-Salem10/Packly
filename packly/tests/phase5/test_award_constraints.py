"""Step 5.3: M5.3 constraints and triggers (DB-12–DB-17, DB-19), the
snapshot's canonical form (U-07) and the migration's guard and round trip.
State is built through the API; each probe writes SQL directly, as a bug or
an operator could, inside a savepoint, and one allowed case follows."""

import hashlib
import json
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import sqlalchemy as sa

from packly.modules.orders.snapshot import (
    AgreedCharge,
    AgreedDocument,
    AgreedItem,
    AgreedTerms,
    ExcludedItem,
    canonical_json,
    snapshot_sha256,
)
from tests.phase5.conftest import (
    accept,
    award,
    close_rfq,
    draft_body,
    invite,
    make_factory,
    published_rfq,
    quoted,
    submit_quote,
    two_quotes,
    upload,
)
from tests.phase5.test_rfq_constraints import (
    _run,
    m53,
    m54,
    m55,
    messages,
    refused,
    sql,
)


async def _awarded(client, actors, vocab, db):
    """A closed RFQ of ``b`` awarded to ``f``: (rfq id, award id, order id)."""
    rfq, _, q = await quoted(client, actors, vocab, db)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    body = r.json()
    return (
        uuid.UUID(rfq["id"]),
        uuid.UUID(body["award_id"]),
        uuid.UUID(body["order_id"]),
    )


async def _another_award(client, actors, vocab) -> uuid.UUID:
    """A second awarded RFQ of ``b`` for ``f`` (the factory exists already)."""
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    q = await submit_quote(client, actors, inv["id"], draft_body(rfq))
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["award_id"])


async def _award_row(db, award_id: uuid.UUID) -> dict:
    row = (
        (
            await db.execute(
                sa.text("SELECT * FROM rfq_awards WHERE id = :i"), {"i": award_id}
            )
        )
        .mappings()
        .one()
    )
    return dict(row)


INSERT_AWARD = (
    "INSERT INTO rfq_awards (id, rfq_id, buyer_org_id, quotation_id, revision_id,"
    " factory_org_id, status, awarded_by, awarded_at, ended_at)"
    " VALUES (gen_random_uuid(), :rfq, :buyer, :quotation, :revision, :factory,"
    " :status, :user, now(), :ended)"
)


def _award_params(row: dict, **overrides) -> dict:
    params = {
        "rfq": row["rfq_id"],
        "buyer": row["buyer_org_id"],
        "quotation": row["quotation_id"],
        "revision": row["revision_id"],
        "factory": row["factory_org_id"],
        "status": "active",
        "user": row["awarded_by"],
        "ended": None,
    }
    return params | overrides


# ───────────────────────── DB-12 one award ─────────────────────────


async def test_db12_one_active_award_and_one_award_per_quotation(
    client, db_session, actors, vocab
):
    rfq, _, quotes = await two_quotes(client, actors, vocab, db_session)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], quotes["f"])
    assert r.status_code == 201, r.text
    row = await _award_row(db_session, uuid.UUID(r.json()["award_id"]))
    g = {
        "quotation": uuid.UUID(quotes["g"]["id"]),
        "revision": uuid.UUID(quotes["g"]["current_revision"]["id"]),
        "factory": actors.orgs["g"],
    }
    # The insert trigger refuses first (the RFQ is awarded, not closed); the
    # unique indexes are the backstop, probed with that trigger set aside
    # inside this test's transaction only.
    assert "is not closed" in await refused(
        db_session, INSERT_AWARD, **_award_params(row, **g)
    )
    await sql(db_session, "ALTER TABLE rfq_awards DISABLE TRIGGER rfq_award_checks")
    message = await refused(db_session, INSERT_AWARD, **_award_params(row, **g))
    assert "uq_rfq_awards_one_active" in message
    ended = {"status": "withdrawn", "ended": date(2026, 1, 1)}
    message = await refused(db_session, INSERT_AWARD, **_award_params(row, **ended))
    assert "uq_rfq_awards_quotation_id" in message
    # Allowed: an ended award of another quotation of the same RFQ.
    await sql(db_session, INSERT_AWARD, **_award_params(row, **g, **ended))
    await sql(db_session, "ALTER TABLE rfq_awards ENABLE TRIGGER rfq_award_checks")
    # An award row is never deleted.
    assert "cannot change this way" in await refused(
        db_session, "DELETE FROM rfq_awards WHERE id = :i", i=row["id"]
    )


# ───────────────────────── DB-13 what an award names ─────────────────────────


async def test_db13_award_needs_a_closed_rfq_and_a_submitted_offer(
    client, db_session, actors, vocab
):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    params = {
        "rfq": uuid.UUID(rfq["id"]),
        "buyer": actors.orgs["b"],
        "quotation": uuid.UUID(q["id"]),
        "revision": uuid.UUID(q["current_revision"]["id"]),
        "factory": actors.orgs["f"],
        "status": "active",
        "user": actors.users["b_owner"],
        "ended": None,
    }
    # Published, not closed.
    assert "is not closed" in await refused(db_session, INSERT_AWARD, **params)
    await close_rfq(client, actors, rfq["id"])
    # A new award starts active.
    message = await refused(
        db_session,
        INSERT_AWARD,
        **(params | {"status": "withdrawn", "ended": date(2026, 1, 1)}),
    )
    assert "a new award is active" in message
    # The revision belongs to another factory than the award names.
    message = await refused(
        db_session, INSERT_AWARD, **(params | {"factory": actors.orgs["g"]})
    )
    assert "violates foreign key constraint" in message
    # A superseded revision is not an offer.
    await sql(
        db_session,
        "ALTER TABLE quotation_revisions DISABLE TRIGGER quotation_revision_immutable",
    )
    await sql(
        db_session,
        "UPDATE quotation_revisions SET status = 'superseded',"
        " superseded_at = now() WHERE id = :i",
        i=params["revision"],
    )
    assert "not a submitted offer" in await refused(db_session, INSERT_AWARD, **params)
    await sql(
        db_session,
        "UPDATE quotation_revisions SET status = 'submitted', superseded_at = NULL"
        " WHERE id = :i",
        i=params["revision"],
    )
    await sql(
        db_session,
        "ALTER TABLE quotation_revisions ENABLE TRIGGER quotation_revision_immutable",
    )
    # Allowed: the submitted revision of a closed RFQ.
    await sql(db_session, INSERT_AWARD, **params)


async def test_db13_a_draft_is_never_awarded(client, db_session, actors, vocab):
    rfq, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    await close_rfq(client, actors, rfq["id"])
    message = await refused(
        db_session,
        INSERT_AWARD,
        rfq=uuid.UUID(rfq["id"]),
        buyer=actors.orgs["b"],
        quotation=uuid.UUID(q["id"]),
        revision=uuid.UUID(q["draft"]["id"]),
        factory=actors.orgs["f"],
        status="active",
        user=actors.users["b_owner"],
        ended=None,
    )
    assert "not a submitted offer" in message


# ───────────────────────── DB-14 one order per award ─────────────────────────


async def _copy_order_sql(db) -> str:
    columns = [
        c
        for c in await db.scalars(
            sa.text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'orders' ORDER BY ordinal_position"
            )
        )
        if c not in ("id", "number")
    ]
    listed = ", ".join(columns)
    return (
        f"INSERT INTO orders (id, {listed}) SELECT gen_random_uuid(), {listed}"
        " FROM orders WHERE id = :o"
    )


async def test_db14_one_order_per_award_between_its_parties(
    client, db_session, actors, vocab
):
    _, _, order_id = await _awarded(client, actors, vocab, db_session)
    message = await refused(db_session, await _copy_order_sql(db_session), o=order_id)
    assert "uq_orders_award_id" in message
    await sql(db_session, "ALTER TABLE orders DISABLE TRIGGER orders_agreed_immutable")
    message = await refused(
        db_session,
        "UPDATE orders SET factory_org_id = :g WHERE id = :o",
        g=actors.orgs["g"],
        o=order_id,
    )
    assert "violates foreign key constraint" in message
    await sql(db_session, "ALTER TABLE orders ENABLE TRIGGER orders_agreed_immutable")
    # The award (and so the order's parties) cannot be removed under it.
    assert "cannot change this way" in await refused(
        db_session, "DELETE FROM rfq_awards"
    )


# ───────────────────────── DB-15 agreed values ─────────────────────────


@pytest.mark.parametrize(
    "assignment",
    [
        "total = total + 1",
        "commercial_notes = 'changed'",
        "excluded_items = '[{\"position\": 9}]'::jsonb",
        "rfq_item_count = rfq_item_count + 1",
        "snapshot_sha256 = repeat('0', 64)",
        "valid_until = valid_until + 1",
    ],
)
async def test_db15_agreed_order_values_never_change(
    client, db_session, actors, vocab, assignment
):
    _, _, order_id = await _awarded(client, actors, vocab, db_session)
    message = await refused(
        db_session, f"UPDATE orders SET {assignment} WHERE id = :o", o=order_id
    )
    assert "agreed values" in message


async def test_db15_status_moves_and_children(
    client, db_session, actors, vocab, storage
):
    # An order with a row in each child table.
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    sheet = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    q = await submit_quote(
        client,
        actors,
        inv["id"],
        draft_body(
            rfq,
            charges=[{"kind": "setup", "description": None, "amount": "50.00"}],
            attachments=[{"file_id": sheet["id"]}],
        ),
    )
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    order_id = uuid.UUID(r.json()["order_id"])
    for target, extra in (
        ("completed", ", completed_at = now()"),
        ("in_progress", ", confirmed_at = now(), started_at = now()"),
    ):
        message = await refused(
            db_session,
            f"UPDATE orders SET status = '{target}'{extra} WHERE id = :o",
            o=order_id,
        )
        assert "cannot go from pending_confirmation" in message
    for statement in (
        "UPDATE order_items SET unit_price = unit_price + 1 WHERE order_id = :o",
        "DELETE FROM order_items WHERE order_id = :o",
        "UPDATE order_charges SET amount = amount + 1 WHERE order_id = :o",
        "DELETE FROM order_charges WHERE order_id = :o",
        "UPDATE order_documents SET position = position WHERE order_id = :o",
        "DELETE FROM order_documents WHERE order_id = :o",
    ):
        message = await refused(db_session, statement, o=order_id)
        assert "order rows never change" in message, statement
    # Allowed: O2 (confirm).
    await sql(
        db_session,
        "UPDATE orders SET status = 'confirmed', confirmed_at = now(),"
        " version = version + 1 WHERE id = :o",
        o=order_id,
    )


# ───────────────────────── DB-16 history ─────────────────────────


async def test_db16_order_events_are_append_only(client, db_session, actors, vocab):
    _, _, order_id = await _awarded(client, actors, vocab, db_session)
    for statement in (
        "UPDATE order_events SET note = 'x' WHERE order_id = :o",
        "DELETE FROM order_events WHERE order_id = :o",
        "TRUNCATE order_events",
    ):
        message = await refused(db_session, statement, o=order_id)
        assert "append-only" in message, statement
    insert = (
        "INSERT INTO order_events (id, order_id, seq, kind, from_status, to_status)"
        " VALUES (gen_random_uuid(), :o, :s, :k, :f, :t)"
    )
    message = await refused(
        db_session,
        insert,
        o=order_id,
        s=2,
        k="completion_requested",
        f="confirmed",
        t="in_progress",
    )
    assert "completion_keeps_status" in message
    message = await refused(
        db_session,
        insert,
        o=order_id,
        s=1,
        k="transition",
        f=None,
        t="pending_confirmation",
    )
    assert "uq_order_events_order_seq" in message
    message = await refused(
        db_session, insert, o=order_id, s=2, k="transition", f=None, t="confirmed"
    )
    assert "creation_first" in message
    # Allowed: the next transition.
    await sql(
        db_session,
        insert,
        o=order_id,
        s=2,
        k="transition",
        f="pending_confirmation",
        t="confirmed",
    )


# ───────────────────────── DB-17 per-status fields ─────────────────────────


async def test_db17_per_status_fields(client, db_session, actors, vocab):
    _, _, order_id = await _awarded(client, actors, vocab, db_session)
    update = "UPDATE orders SET {} WHERE id = :o"
    cases = [
        ("status = 'confirmed'", "confirmed_at_rule"),
        ("status = 'declined', ended_at = now()", "end_fields"),
        (
            (
                "status = 'declined', ended_at = now(),"
                " ended_from = 'pending_confirmation', end_reason = 'bored'"
            ),
            "end_reason_known",
        ),
        (
            (
                "status = 'declined', ended_at = now(),"
                " ended_from = 'pending_confirmation', end_reason = 'other'"
            ),
            "end_note_required",
        ),
        ("end_note = 'why'", "end_note_only_when_ended"),
        ("completion_requested_at = now()", "can be requested once"),
    ]
    for assignment, expected in cases:
        message = await refused(db_session, update.format(assignment), o=order_id)
        assert expected in message, (assignment, message)
    # Allowed: confirm, then request completion once; a second request or a
    # change of the first is refused.
    await sql(
        db_session,
        update.format("status = 'confirmed', confirmed_at = now()"),
        o=order_id,
    )
    await sql(
        db_session,
        update.format("completion_requested_at = now(), completion_requested_by = :u"),
        o=order_id,
        u=actors.users["f_owner"],
    )
    message = await refused(
        db_session,
        update.format("completion_requested_at = now() + interval '1 hour'"),
        o=order_id,
    )
    assert "can be requested once" in message
    message = await refused(
        db_session,
        update.format("completion_requested_by = :u"),
        o=order_id,
        u=actors.users["f_member"],
    )
    assert "recorded actors" in message
    message = await refused(
        db_session,
        update.format(
            "status = 'cancelled', ended_at = now(), ended_from = 'confirmed',"
            " end_reason = 'other'"
        ),
        o=order_id,
    )
    assert "end_note_required" in message


# ───────────────────────── DB-19 the RFQ's pointer ─────────────────────────


async def test_db19_awarded_iff_pointing_to_its_own_active_award(
    client, db_session, actors, vocab
):
    rfq_id, award_id, _ = await _awarded(client, actors, vocab, db_session)
    other_award = await _another_award(client, actors, vocab)
    rfq_update = "UPDATE rfqs SET {} WHERE id = :r"
    message = await refused(
        db_session, rfq_update.format("active_award_id = NULL"), r=rfq_id
    )
    assert "awarded_iff_pointer" in message
    message = await refused(
        db_session, rfq_update.format("status = 'closed'"), r=rfq_id
    )
    assert "awarded_iff_pointer" in message
    message = await refused(
        db_session,
        rfq_update.format("active_award_id = :a"),
        r=rfq_id,
        a=other_award,
    )
    assert "fk_rfqs_active_award" in message
    end = "UPDATE rfq_awards SET status = 'withdrawn', ended_at = now() WHERE id = :a"
    # Ending an award still pointed to is refused ...
    assert "fk_rfqs_active_award" in await refused(db_session, end, a=award_id)
    # ... clear the pointer first, then end it (R10's order).
    await sql(
        db_session,
        rfq_update.format("status = 'closed', active_award_id = NULL"),
        r=rfq_id,
    )
    await sql(db_session, end, a=award_id)
    # Pointing at an ended award is refused.
    message = await refused(
        db_session,
        rfq_update.format("status = 'awarded', active_award_id = :a"),
        r=rfq_id,
        a=award_id,
    )
    assert "fk_rfqs_active_award" in message


# ───────────────────────── U-07 the canonical form ─────────────────────────

FIXTURE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
FIXTURE_ORG = uuid.UUID("00000000-0000-0000-0000-000000000002")


def _fixture_terms(**overrides) -> AgreedTerms:
    item = AgreedItem(
        position=1,
        rfq_item_id=FIXTURE_ID,
        name="علبة بيتزا",
        packaging_type_label="Box",
        product_type_label=None,
        material_label="Corrugated",
        printing_method_label="Flexo",
        finish_labels=("Foil",),
        length_mm=300,
        width_mm=300,
        height_mm=40,
        colors_count=2,
        quality_requirements=None,
        item_notes=None,
        attributes=(("Flute", "E"),),
        requested_quantity=Decimal(1000),
        requested_unit="piece",
        offered_quantity=Decimal("1000.000"),
        offered_unit="piece",
        unit_price=Decimal("2.5"),
        line_total=Decimal(2500),
        moq=None,
        lead_days=10,
        deviates=False,
        deviation_note=None,
        line_notes=None,
    )
    data: dict[str, Any] = {
        "rfq_number": 1001,
        "rfq_title": "Pizza boxes",
        "buyer_name": "Buyer",
        "factory_name": "Factory",
        "currency": "EGP",
        "items_subtotal": Decimal(2500),
        "charges_total": Decimal("100.0"),
        "vat_treatment": "vat_added",
        "tax_rate_percent": Decimal(14),
        "tax_amount": Decimal(364),
        "total": Decimal("2964.00"),
        "payment_terms": "advance",
        "deposit_percent": None,
        "net_days": None,
        "payment_note": None,
        "delivery_method": "delivered",
        "delivery_days": 14,
        "delivery_governorate_label": "Cairo",
        "delivery_address": None,
        "target_delivery_date": date(2027, 1, 31),
        "valid_until": date(2027, 1, 15),
        "commercial_notes": "",
        "rfq_item_count": 2,
        "items": (item,),
        "charges": (AgreedCharge(1, "setup", None, Decimal(100)),),
        "documents": (AgreedDocument(1, FIXTURE_ID, FIXTURE_ORG, "rfq"),),
        "excluded_items": (ExcludedItem(FIXTURE_ORG, 2, "Lid", Decimal(500), "piece"),),
    }
    return AgreedTerms(**(data | overrides))


# The hash of the fixture under snapshot_version 1. Changing it means every
# stored order hash changes too: a new snapshot_version, never an edit.
FIXTURE_SHA256 = "68d6963317eeae8fc0161907d71cefdbdb40e3574607424adc362e97f7f9fcd1"


def test_u07_canonical_json_is_stable():
    terms = _fixture_terms()
    text = canonical_json(terms)
    parsed = json.loads(text)
    assert list(parsed) == sorted(parsed)  # sorted keys, at every level
    assert list(parsed["items"][0]) == sorted(parsed["items"][0])
    assert ", " not in text and ": " not in text  # compact separators
    assert "علبة بيتزا" in text  # UTF-8, not escaped
    assert parsed["snapshot_version"] == 1
    # Decimals at their column's scale, whatever the Decimal looked like.
    assert parsed["items_subtotal"] == "2500.00"
    assert parsed["charges_total"] == "100.00"
    assert parsed["tax_rate_percent"] == "14.00"
    assert parsed["items"][0]["unit_price"] == "2.5000"
    assert parsed["items"][0]["requested_quantity"] == "1000.000"
    assert parsed["excluded_items"][0]["quantity"] == "500.000"
    assert parsed["valid_until"] == "2027-01-15"
    assert parsed["deposit_percent"] is None
    # Equal values built differently hash the same; any change differs.
    same = _fixture_terms(items_subtotal=Decimal("2500.000"), total=Decimal(2964))
    assert snapshot_sha256(same) == snapshot_sha256(terms)
    assert snapshot_sha256(_fixture_terms(excluded_items=())) != snapshot_sha256(terms)
    assert snapshot_sha256(terms) == hashlib.sha256(text.encode()).hexdigest()
    assert snapshot_sha256(terms) == FIXTURE_SHA256


# ───────────────────────── the migration ─────────────────────────


async def test_downgrade_is_blocked_by_awards(client, db_session, actors, vocab):
    await _awarded(client, actors, vocab, db_session)
    with pytest.raises(m53.MigrationBlockedError):
        await _run(db_session, m53.downgrade)


async def test_downgrade_then_upgrade_restores_m53(db_session):
    tables = (
        "rfq_awards",
        "orders",
        "order_items",
        "order_charges",
        "order_documents",
        "order_events",
    )

    async def present() -> set[str]:
        rows = await db_session.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE tablename = ANY(:t)"),
            {"t": list(tables)},
        )
        return {r[0] for r in rows}

    async def pointer_columns() -> int:
        return await db_session.scalar(
            sa.text(
                "SELECT count(*) FROM information_schema.columns WHERE"
                " table_name = 'rfqs' AND column_name IN"
                " ('active_award_id', 'active_award_flag')"
            )
        )

    await _run(db_session, messages.downgrade)  # they reference the orders
    await _run(db_session, m55.downgrade)  # Step 5.5: M5.5 replaces the CHECK
    await _run(db_session, m54.downgrade)  # Step 5.4: M5.4 depends on M5.3
    await _run(db_session, m53.downgrade)
    assert await present() == set() and await pointer_columns() == 0
    await _run(db_session, m53.upgrade)
    await _run(db_session, m54.upgrade)
    await _run(db_session, m55.upgrade)
    await _run(db_session, messages.upgrade)
    assert await present() == set(tables) and await pointer_columns() == 2
    triggers = await db_session.scalar(
        sa.text(
            "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgname IN"
            " ('rfq_award_checks', 'rfq_award_status', 'orders_agreed_immutable',"
            " 'order_events_no_update_delete', 'order_events_no_truncate')"
        )
    )
    assert triggers == 5
