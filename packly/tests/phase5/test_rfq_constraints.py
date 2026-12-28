"""Phase 5, Step 5.1: the database proves the RFQ rules against direct SQL
(test plan DB-01–03, DB-05, DB-18, DB-20), Cairo time in PostgreSQL (U-06)
and M5.1's downgrade guard and round trip (OP-05).
"""

import importlib.util
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from packly.modules.sourcing import clock

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "e7b3d9f1a2c5_rfqs.py"
)


def _load(path=MIGRATION, name="m51_for_test"):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m51 = _load()
# Step 5.2: M5.2 depends on the M5.1 tables, so the M5.1 round trip below
# takes M5.2 down first and back up last.
m52 = _load(MIGRATION.with_name("f2a6c8e4b1d7_quotations.py"), "m52_for_test")
# Step 5.3: M5.3 depends on the M5.2 tables in the same way.
m53 = _load(MIGRATION.with_name("b7d3f5a9c2e8_awards_orders.py"), "m53_for_test")
# Step 5.4: M5.4 replaces the audit CHECK, so every round trip through an
# earlier step downgrades it first and upgrades it last.
m54 = _load(MIGRATION.with_name("c4e8a2f6d1b9_order_audit.py"), "m54_for_test")
# Step 5.5: M5.5 replaces the audit CHECK again (and adds a column), so it is
# taken down before M5.4 and brought back after it.
m55 = _load(
    MIGRATION.with_name("e9b3d7a5c2f8_staff_support_idempotency_tombstone.py"),
    "m55_for_test",
)
# Reminder correctness fix: the delivery ledger references rfq_invitations
# (M5.2), so every round trip through M5.2 takes it down first and back last.
m56 = _load(MIGRATION.with_name("d6a4c8e2f5b1_reminder_deliveries.py"), "m56_for_test")

# Messages between the two parties: its tables reference the orders.
messages = _load(
    MIGRATION.with_name("c7b1e5a3d9f2_order_messages.py"), "messages_for_test"
)
# Packly Studio: its links hold the RFQ tables, so it goes first and returns last.
studio = _load(MIGRATION.with_name("c1f7a4d9e3b8_packly_studio.py"), "studio_for_test")
# The buyer's contact is on the RFQ table itself: first down, last up.
contact = _load(MIGRATION.with_name("a4e9c2d7f5b8_rfq_contact.py"), "contact_for_test")


async def sql(db, statement: str, **params):
    return await db.execute(sa.text(statement), params)


async def refused(db, statement: str, **params) -> str:
    """The statement fails inside a savepoint; returns the error text."""
    with pytest.raises(sa.exc.DBAPIError) as info:
        async with db.begin_nested():
            await sql(db, statement, **params)
    return str(info.value.orig)


async def _org(db, org_type="buyer") -> uuid.UUID:
    org_id = uuid.uuid4()
    await sql(
        db,
        "INSERT INTO organizations (id, name, type, verified, created_at, updated_at)"
        " VALUES (:i, :n, :t, false, now(), now())",
        i=org_id,
        n=f"Org {org_id.hex[:6]}",
        t=org_type,
    )
    return org_id


async def _vocab(db, list_name: str, code: str) -> uuid.UUID:
    value = await db.scalar(
        sa.text("SELECT id FROM vocabulary_values WHERE list = :l AND code = :c"),
        {"l": list_name, "c": code},
    )
    assert value is not None
    return value


async def _rfq(db, buyer: uuid.UUID, status="draft") -> uuid.UUID:
    rfq_id = uuid.uuid4()
    pt = await _vocab(db, "packaging_type", "box")
    gov = await _vocab(db, "governorate", "cairo")
    if status == "draft":
        await sql(
            db,
            "INSERT INTO rfqs (id, buyer_org_id, title) VALUES (:i, :b, 'Draft RFQ')",
            i=rfq_id,
            b=buyer,
        )
    else:
        await sql(
            db,
            "INSERT INTO rfqs (id, buyer_org_id, title, status, packaging_type_id,"
            " delivery_governorate_id, target_delivery_date, quote_deadline,"
            " published_at) VALUES (:i, :b, 'Live RFQ', 'published', :pt, :g,"
            " current_date + 30, now() + interval '2 days', now())",
            i=rfq_id,
            b=buyer,
            pt=pt,
            g=gov,
        )
    return rfq_id


async def _item(db, rfq_id, buyer, position=1) -> uuid.UUID:
    item_id = uuid.uuid4()
    await sql(
        db,
        "INSERT INTO rfq_items (id, rfq_id, buyer_org_id, position, name,"
        " packaging_type_id, quantity, unit, material_id)"
        " VALUES (:i, :r, :b, :p, 'Box', :pt, 100, 'piece', :m)",
        i=item_id,
        r=rfq_id,
        b=buyer,
        p=position,
        pt=await _vocab(db, "packaging_type", "box"),
        m=await _vocab(db, "material", "kraft"),
    )
    return item_id


async def _file(db, org_id, purpose="rfq") -> uuid.UUID:
    file_id = uuid.uuid4()
    await sql(
        db,
        "INSERT INTO files (id, organization_id, filename, content_type, size_bytes,"
        " sha256, purpose) VALUES (:i, :o, 'a.pdf', 'application/pdf', 10, :h, :p)",
        i=file_id,
        o=org_id,
        h="a" * 64,
        p=purpose,
    )
    return file_id


# ───────────────────────── DB-01 status fields ─────────────────────────


@pytest.mark.parametrize(
    "update",
    [
        "status = 'published'",  # publish fields missing
        "status = 'closed'",
        "status = 'cancelled'",  # no cancel fields
        "published_at = now()",  # a draft is unpublished
        "close_reason = 'manual'",  # without closed_at
        "currency = 'USD'",
        "status = 'unknown'",
        "title = '  a '",
        "version = 0",
        "cancel_reason = 'whim'",
    ],
)
async def test_db01_draft_status_rules(db_session, update):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    await refused(db_session, f"UPDATE rfqs SET {update} WHERE id = :i", i=rfq)


@pytest.mark.parametrize(
    "update",
    [
        "quote_deadline = published_at",  # deadline after publish
        "status = 'cancelled', cancelled_at = now()",  # reason missing
        "status = 'cancelled', cancelled_at = now(), cancel_reason = 'other'",  # note
        "status = 'closed', closed_at = now(), close_reason = 'deadline'",  # != deadline
        "status = 'awarded'",  # never closed
    ],
)
async def test_db01_published_status_rules(db_session, update):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer, "published")
    await refused(db_session, f"UPDATE rfqs SET {update} WHERE id = :i", i=rfq)


async def test_db01_valid_transitions_pass(db_session):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer, "published")
    await sql(
        db_session,
        "UPDATE rfqs SET status = 'closed', closed_at = quote_deadline,"
        " close_reason = 'deadline' WHERE id = :i",
        i=rfq,
    )
    await sql(
        db_session,
        "UPDATE rfqs SET status = 'cancelled', cancelled_at = now(),"
        " cancel_reason = 'budget' WHERE id = :i",
        i=rfq,
    )


# ───────────────────────── DB-02, DB-05 tenants and types ─────────────────


async def test_db02_children_carry_the_parent_tenant(db_session):
    buyer, other = await _org(db_session), await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    await refused(
        db_session,
        "INSERT INTO rfq_items (id, rfq_id, buyer_org_id, position, name,"
        " packaging_type_id, quantity, unit, material_id)"
        " SELECT gen_random_uuid(), :r, :o, 1, 'Box', id, 1, 'piece',"
        " (SELECT id FROM vocabulary_values WHERE list = 'material' LIMIT 1)"
        " FROM vocabulary_values WHERE list = 'packaging_type' LIMIT 1",
        r=rfq,
        o=other,
    )
    file_of_other = await _file(db_session, other)
    await refused(
        db_session,
        "INSERT INTO rfq_attachments (rfq_id, file_id, buyer_org_id, position)"
        " VALUES (:r, :f, :b, 1)",
        r=rfq,
        f=file_of_other,
        b=buyer,
    )
    other_rfq = await _rfq(db_session, buyer)
    other_item = await _item(db_session, other_rfq, buyer)
    mine = await _file(db_session, buyer)
    await refused(  # an attachment cannot name another RFQ's item
        db_session,
        "INSERT INTO rfq_attachments (rfq_id, file_id, buyer_org_id, item_id, position)"
        " VALUES (:r, :f, :b, :it, 1)",
        r=rfq,
        f=mine,
        b=buyer,
        it=other_item,
    )


async def test_db02_vocabulary_lists_are_typed(db_session):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    kraft = await _vocab(db_session, "material", "kraft")
    await refused(
        db_session,
        "UPDATE rfqs SET packaging_type_id = :v WHERE id = :i",
        v=kraft,
        i=rfq,
    )
    item = await _item(db_session, rfq, buyer)
    bag_product = await _vocab(db_session, "product_type", "paper_bag_handle")
    await refused(  # a bag product type under a box
        db_session,
        "UPDATE rfq_items SET product_type_id = :v WHERE id = :i",
        v=bag_product,
        i=item,
    )
    await refused(
        db_session,
        "INSERT INTO rfq_item_finishes (item_id, finish_id) VALUES (:i, :v)",
        i=item,
        v=kraft,
    )


@pytest.mark.parametrize("org_type", ["factory", "staff"])
async def test_db05_an_rfq_belongs_to_a_buyer(db_session, org_type):
    if org_type == "staff":
        org_id = await db_session.scalar(
            sa.text("SELECT id FROM organizations WHERE type = 'staff'")
        ) or await _org(db_session, "staff")
    else:
        org_id = await _org(db_session, org_type)
    await refused(
        db_session,
        "INSERT INTO rfqs (id, buyer_org_id, title) VALUES (gen_random_uuid(), :b, 'x y z')",
        b=org_id,
    )
    await refused(
        db_session,
        "INSERT INTO rfqs (id, buyer_org_id, buyer_org_type, title)"
        " VALUES (gen_random_uuid(), :b, :t, 'x y z')",
        b=org_id,
        t=org_type,
    )


# ───────────────────────── DB-03 triggers ─────────────────────────


@pytest.mark.parametrize(
    "update",
    [
        "title = 'Changed title'",
        "description = 'changed'",
        "delivery_address = 'elsewhere'",
        "target_delivery_date = target_delivery_date + 1",
        "quote_deadline = quote_deadline - interval '1 minute'",
        "quote_deadline = NULL",
        "status = 'draft', published_at = NULL",
        "buyer_org_id = buyer_org_id",  # allowed: no change; see below
    ],
)
async def test_db03_published_rfq_is_frozen(db_session, update):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer, "published")
    if update.startswith("buyer_org_id"):
        await sql(db_session, f"UPDATE rfqs SET {update} WHERE id = :i", i=rfq)
        return
    error = await refused(db_session, f"UPDATE rfqs SET {update} WHERE id = :i", i=rfq)
    assert "frozen" in error or "violates" in error


async def test_db03_deadline_may_grow_and_bookkeeping_changes(db_session):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer, "published")
    await sql(
        db_session,
        "UPDATE rfqs SET quote_deadline = quote_deadline + interval '1 day',"
        " version = version + 1 WHERE id = :i",
        i=rfq,
    )


async def test_db03_children_of_a_published_rfq_are_frozen(db_session):
    buyer = await _org(db_session)
    draft = await _rfq(db_session, buyer)
    item = await _item(db_session, draft, buyer)
    finish = await _vocab(db_session, "finish", "foil_stamping")
    await sql(
        db_session,
        "INSERT INTO rfq_item_finishes (item_id, finish_id) VALUES (:i, :f)",
        i=item,
        f=finish,
    )
    await sql(
        db_session,
        "INSERT INTO rfq_item_attributes (item_id, position, name, value)"
        " VALUES (:i, 1, 'Flute', 'E')",
        i=item,
    )
    file_id = await _file(db_session, buyer)
    await sql(
        db_session,
        "INSERT INTO rfq_attachments (rfq_id, file_id, buyer_org_id, position)"
        " VALUES (:r, :f, :b, 1)",
        r=draft,
        f=file_id,
        b=buyer,
    )
    await sql(
        db_session,
        "UPDATE rfqs SET status = 'published', packaging_type_id = :pt,"
        " delivery_governorate_id = :g, target_delivery_date = current_date + 30,"
        " quote_deadline = now() + interval '2 days', published_at = now()"
        " WHERE id = :i",
        i=draft,
        pt=await _vocab(db_session, "packaging_type", "box"),
        g=await _vocab(db_session, "governorate", "cairo"),
    )
    for statement in (
        "UPDATE rfq_items SET name = 'Other' WHERE id = :i",
        "DELETE FROM rfq_items WHERE id = :i",
        "UPDATE rfq_item_attributes SET value = 'B' WHERE item_id = :i",
        "DELETE FROM rfq_item_finishes WHERE item_id = :i",
        (
            "INSERT INTO rfq_item_attributes (item_id, position, name, value)"
            " VALUES (:i, 2, 'Extra', 'x')"
        ),
    ):
        error = await refused(db_session, statement, i=item)
        assert "frozen" in error
    await refused(db_session, "DELETE FROM rfq_attachments WHERE rfq_id = :i", i=draft)
    await refused(
        db_session,
        "INSERT INTO rfq_items (id, rfq_id, buyer_org_id, position,"
        " name, packaging_type_id, quantity, unit, material_id) SELECT gen_random_uuid(),"
        " :i, buyer_org_id, 9, 'New', packaging_type_id, 1, 'piece', material_id"
        " FROM rfq_items WHERE rfq_id = :i LIMIT 1",
        i=draft,
    )


async def test_db03_only_drafts_are_deleted_with_their_children(db_session):
    buyer = await _org(db_session)
    draft = await _rfq(db_session, buyer)
    item = await _item(db_session, draft, buyer)
    await sql(
        db_session,
        "INSERT INTO rfq_item_attributes (item_id, position, name, value)"
        " VALUES (:i, 1, 'Flute', 'E')",
        i=item,
    )
    file_id = await _file(db_session, buyer)
    await sql(
        db_session,
        "INSERT INTO rfq_attachments (rfq_id, file_id, buyer_org_id, item_id, position)"
        " VALUES (:r, :f, :b, :it, 1)",
        r=draft,
        f=file_id,
        b=buyer,
        it=item,
    )
    # The cascade runs the child triggers after the parent is gone (PD5-49).
    await sql(db_session, "DELETE FROM rfqs WHERE id = :i", i=draft)
    assert not await db_session.scalar(
        sa.text("SELECT count(*) FROM rfq_items WHERE rfq_id = :i"), {"i": draft}
    )
    published = await _rfq(db_session, buyer, "published")
    error = await refused(db_session, "DELETE FROM rfqs WHERE id = :i", i=published)
    assert "only a draft" in error


async def test_db03_cancelled_rfq_never_changes(db_session):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer, "published")
    await sql(
        db_session,
        "UPDATE rfqs SET status = 'cancelled', cancelled_at = now(),"
        " cancel_reason = 'budget' WHERE id = :i",
        i=rfq,
    )
    error = await refused(
        db_session, "UPDATE rfqs SET version = version + 1 WHERE id = :i", i=rfq
    )
    assert "cancelled" in error


# ───────────────────────── DB-18 attached files ─────────────────────────


async def test_db18_an_attached_file_row_cannot_be_removed(db_session):
    buyer = await _org(db_session)
    draft = await _rfq(db_session, buyer)
    file_id = await _file(db_session, buyer)
    await sql(
        db_session,
        "INSERT INTO rfq_attachments (rfq_id, file_id, buyer_org_id, position)"
        " VALUES (:r, :f, :b, 1)",
        r=draft,
        f=file_id,
        b=buyer,
    )
    await refused(db_session, "DELETE FROM files WHERE id = :i", i=file_id)


async def test_db18_files_accept_the_rfq_purpose(db_session):
    buyer = await _org(db_session)
    await _file(db_session, buyer, "rfq")
    # 'quotation' became a known purpose in M5.2 (Step 5.2); an unknown
    # purpose is still refused.
    await refused(
        db_session,
        "INSERT INTO files (id, organization_id, filename, content_type, size_bytes,"
        " sha256, purpose) VALUES (gen_random_uuid(), :o, 'a', 'application/pdf', 1,"
        " :h, 'not_a_purpose')",
        o=buyer,
        h="b" * 64,
    )


# ───────────────────────── DB-20 quantities and ranges ─────────────────────


@pytest.mark.parametrize(
    "update",
    [
        "quantity = 0",
        "quantity = -1",
        "unit = 'litre'",
        "length_mm = 0",
        "height_mm = 100001",
        "colors_count = 13",
        "position = 51",
        "name = ' '",
    ],
)
async def test_db20_item_ranges(db_session, update):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    item = await _item(db_session, rfq, buyer)
    await refused(db_session, f"UPDATE rfq_items SET {update} WHERE id = :i", i=item)


async def test_db20_attribute_names_are_unique_case_insensitively(db_session):
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    item = await _item(db_session, rfq, buyer)
    await sql(
        db_session,
        "INSERT INTO rfq_item_attributes (item_id, position, name, value)"
        " VALUES (:i, 1, 'Flute', 'E')",
        i=item,
    )
    await refused(
        db_session,
        "INSERT INTO rfq_item_attributes (item_id, position, name, value)"
        " VALUES (:i, 2, 'FLUTE', 'B')",
        i=item,
    )


async def test_rfq_numbers_are_generated_only(db_session):
    buyer = await _org(db_session)
    await refused(
        db_session,
        "INSERT INTO rfqs (id, number, buyer_org_id, title)"
        " VALUES (gen_random_uuid(), 7, :b, 'x y z')",
        b=buyer,
    )


# ───────────────────────── U-06 Cairo time (SQL) ─────────────────────────


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (datetime(2026, 1, 10, 21, 59, 59, tzinfo=UTC), date(2026, 1, 10)),
        (datetime(2026, 1, 10, 22, 0, 0, tzinfo=UTC), date(2026, 1, 11)),
        (datetime(2026, 7, 10, 20, 59, 59, tzinfo=UTC), date(2026, 7, 10)),
        (datetime(2026, 7, 10, 21, 0, 0, tzinfo=UTC), date(2026, 7, 11)),
    ],
)
async def test_u06_cairo_date(db_session, instant, expected):
    assert await clock.cairo_date(db_session, instant) == expected


async def test_u06_cairo_wall_times_across_the_2026_changes(db_session):
    walls = await clock.cairo_wall_times(
        db_session,
        [
            datetime(2026, 4, 23, 21, 59, tzinfo=UTC),
            datetime(2026, 4, 23, 22, 0, tzinfo=UTC),  # spring: 00:00 → 01:00
            datetime(2026, 10, 29, 20, 59, tzinfo=UTC),
            datetime(2026, 10, 29, 21, 0, tzinfo=UTC),  # autumn: 00:00 → 23:00
            None,
        ],
    )
    assert walls == [
        "2026-04-23T23:59:00+02:00",
        "2026-04-24T01:00:00+03:00",
        "2026-10-29T23:59:00+03:00",
        "2026-10-29T23:00:00+02:00",
        None,
    ]


async def test_db_clock_moves_within_a_transaction(db_session):
    first = await clock.db_clock(db_session)
    second = await clock.db_clock(db_session)
    assert second >= first
    now_value = await db_session.scalar(sa.text("SELECT now()"))
    assert first >= now_value  # clock_timestamp, not the transaction start


# ───────────────────────── OP-05 the downgrade guard ─────────────────────


async def _run(db_session, fn):
    conn = await db_session.connection()

    def go(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            fn()

    await conn.run_sync(go)


async def test_downgrade_refuses_while_rfqs_exist(db_session):
    buyer = await _org(db_session)
    await _rfq(db_session, buyer)
    with pytest.raises(m51.MigrationBlockedError):
        await _run(db_session, m51.downgrade)


async def test_downgrade_refuses_while_rfq_files_exist(db_session):
    buyer = await _org(db_session)
    await _file(db_session, buyer, "rfq")
    with pytest.raises(m51.MigrationBlockedError):
        await _run(db_session, m51.downgrade)


async def test_downgrade_then_upgrade_restores_every_object(db_session):
    tables = (
        "rfqs",
        "rfq_items",
        "rfq_item_finishes",
        "rfq_item_attributes",
        "rfq_attachments",
    )

    async def present() -> set[str]:
        rows = await db_session.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE tablename = ANY(:t)"),
            {"t": list(tables)},
        )
        return {r[0] for r in rows}

    await _run(db_session, messages.downgrade)
    await _run(db_session, contact.downgrade)
    await _run(db_session, studio.downgrade)
    await _run(db_session, m56.downgrade)
    await _run(db_session, m55.downgrade)
    await _run(db_session, m54.downgrade)
    await _run(db_session, m53.downgrade)
    await _run(db_session, m52.downgrade)
    await _run(db_session, m51.downgrade)
    assert await present() == set()
    buyer = await _org(db_session)
    await refused(  # the purpose CHECK is back to the Phase 4 list
        db_session,
        "INSERT INTO files (id, organization_id, filename, content_type, size_bytes,"
        " sha256, purpose) VALUES (gen_random_uuid(), :o, 'a', 'application/pdf', 1,"
        " :h, 'rfq')",
        o=buyer,
        h="c" * 64,
    )
    await _run(db_session, m51.upgrade)
    await _run(db_session, m52.upgrade)
    await _run(db_session, m53.upgrade)
    await _run(db_session, m54.upgrade)
    await _run(db_session, m55.upgrade)
    await _run(db_session, m56.upgrade)
    await _run(db_session, studio.upgrade)
    await _run(db_session, contact.upgrade)
    await _run(db_session, messages.upgrade)
    assert await present() == set(tables)
    triggers = await db_session.scalar(
        sa.text(
            "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgname IN"
            " ('rfqs_freeze', 'rfqs_delete_draft_only', 'rfq_items_freeze',"
            " 'rfq_item_finishes_freeze', 'rfq_item_attributes_freeze',"
            " 'rfq_attachments_freeze')"
        )
    )
    assert triggers == 6


async def test_contact_migration_keeps_what_is_in_use(db_session):
    """The downgrade refuses a contact or an item that needs it, and the
    material comes back once."""
    buyer = await _org(db_session)
    rfq = await _rfq(db_session, buyer)
    await sql(
        db_session,
        "UPDATE rfqs SET contact_phone = '+201012345678' WHERE id = :i",
        i=rfq,
    )
    assert "downgrade refused" in await refused(db_session, contact.DOWNGRADE_GUARD_SQL)
    await sql(db_session, "UPDATE rfqs SET contact_phone = NULL WHERE id = :i", i=rfq)
    item = await _item(db_session, rfq, buyer)
    not_sure = await _vocab(db_session, "material", "not_sure")
    await sql(
        db_session,
        "UPDATE rfq_items SET material_id = :m WHERE id = :i",
        m=not_sure,
        i=item,
    )
    assert "downgrade refused" in await refused(db_session, contact.DOWNGRADE_GUARD_SQL)
    await sql(db_session, "DELETE FROM rfq_items WHERE id = :i", i=item)
    await _run(db_session, contact.downgrade)
    await _run(db_session, contact.upgrade)
    assert await _vocab(db_session, "material", "not_sure") == not_sure
