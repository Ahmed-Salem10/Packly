"""Step 5.2: M5.2 constraints and triggers (DB-04, DB-06–DB-11, DB-21) and
the migration's guard and round trip. State is built through the API; each
probe writes SQL directly, as a bug or an operator could."""

import uuid

import pytest
import sqlalchemy as sa

from tests.phase5.conftest import (
    accept,
    draft_body,
    fac,
    invite,
    make_due,
    make_factory,
    published_rfq,
    quoted,
)
from tests.phase5.test_rfq_constraints import (
    _run,
    m52,
    m53,
    m54,
    m55,
    m56,
    messages,
    refused,
    sql,
)


async def _revision(db, quotation_id: str, status: str) -> uuid.UUID:
    return await db.scalar(
        sa.text(
            "SELECT id FROM quotation_revisions WHERE quotation_id = :q AND status = :s"
        ),
        {"q": uuid.UUID(quotation_id), "s": status},
    )


# ───────────────────────── DB-04 invitations ─────────────────────────


async def test_db04_one_active_invitation_and_reasons(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    columns = (
        "INSERT INTO rfq_invitations (id, rfq_id, buyer_org_id, factory_org_id,"
        " status, invited_by, invited_at) VALUES (gen_random_uuid(), :r, :b, :f,"
        " 'pending', :u, now())"
    )
    params = {
        "r": uuid.UUID(rfq["id"]),
        "b": actors.orgs["b"],
        "f": actors.orgs["f"],
        "u": actors.users["b_owner"],
    }
    assert "uq_rfq_invitations_active" in await refused(db_session, columns, **params)
    # A buyer organization on the factory side (INV-05 typed FK).
    message = await refused(db_session, columns, **(params | {"f": actors.orgs["c"]}))
    assert "fk_rfq_invitations_factory_org" in message
    message = await refused(
        db_session,
        "UPDATE rfq_invitations SET status = 'revoked', revoked_at = now(),"
        " revoked_by = :u, revoke_reason = 'bored' WHERE id = :i",
        u=actors.users["b_owner"],
        i=uuid.UUID(inv["id"]),
    )
    assert "revoke_reason_known" in message


# ───────────────────── DB-06, DB-07, DB-10 quotations ─────────────────────


async def test_db06_quotation_matches_invitation(client, db_session, actors, vocab):
    _, _, q = await quoted(client, actors, vocab, db_session)
    other = await published_rfq(client, actors, vocab)
    message = await refused(
        db_session,
        "UPDATE quotations SET rfq_id = :r WHERE id = :q",
        r=uuid.UUID(other["id"]),
        q=uuid.UUID(q["id"]),
    )
    # Refused by the composite FKs (the invitation's and the revisions').
    assert "violates foreign key constraint" in message
    message = await refused(
        db_session,
        "UPDATE quotations SET status = 'withdrawn', withdrawn_at = now(),"
        " withdrawn_by = :u, withdraw_reason = 'whim' WHERE id = :q",
        u=actors.users["f_owner"],
        q=uuid.UUID(q["id"]),
    )
    assert "withdraw_reason_known" in message


async def test_db07_one_draft_one_submitted(client, db_session, actors, vocab):
    _, inv_id, q = await quoted(client, actors, vocab, db_session)
    r = await client.post(
        f"{fac(actors)}/{inv_id}/quotation/draft/from-current",
        json={"version": q["version"]},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200
    r = await client.post(
        f"{fac(actors)}/{inv_id}/quotation/draft/from-current",
        json={"version": r.json()["version"]},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "quotation_draft_exists"
    draft = await _revision(db_session, q["id"], "draft")
    message = await refused(
        db_session,
        "INSERT INTO quotation_revisions SELECT (r).* FROM (SELECT"
        " jsonb_populate_record(NULL::quotation_revisions, to_jsonb(x)"
        " || jsonb_build_object('id', gen_random_uuid(), 'revision_no', 9)) AS r"
        " FROM quotation_revisions x WHERE id = :d) s",
        d=draft,
    )
    assert "uq_quotation_revisions_one_draft" in message


async def test_db10_currency_and_vat(client, db_session, actors, vocab):
    _, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    draft = await _revision(db_session, q["id"], "draft")
    assert "currency" in await refused(
        db_session,
        "UPDATE quotation_revisions SET currency = 'USD' WHERE id = :d",
        d=draft,
    )
    assert "vat_rate_consistent" in await refused(
        db_session,
        "UPDATE quotation_revisions SET vat_treatment = 'no_vat' WHERE id = :d",
        d=draft,
    )


# ───────────────────────── DB-08 immutability ─────────────────────────


async def test_db08_submitted_revision_and_children_immutable(
    client, db_session, actors, vocab
):
    _, _, q = await quoted(client, actors, vocab, db_session)
    rev = uuid.UUID(q["current_revision"]["id"])
    for statement in (
        "UPDATE quotation_revisions SET commercial_notes = 'x' WHERE id = :r",
        "UPDATE quotation_revisions SET status = 'draft' WHERE id = :r",
        "DELETE FROM quotation_revisions WHERE id = :r",
        "UPDATE quotation_items SET notes = 'x' WHERE revision_id = :r",
        "DELETE FROM quotation_items WHERE revision_id = :r",
    ):
        assert "cannot change" in await refused(db_session, statement, r=rev)
    assert "cannot change" in await refused(
        db_session, "DELETE FROM quotations WHERE id = :q", q=uuid.UUID(q["id"])
    )
    # The one allowed change.
    await sql(
        db_session,
        "UPDATE quotation_revisions SET status = 'superseded',"
        " superseded_at = clock_timestamp() WHERE id = :r",
        r=rev,
    )


# ───────────────────── DB-09, DB-11, DB-21 the submit trigger ─────────────────────


async def _submit_sql(db, draft) -> str:
    return await refused(
        db,
        "UPDATE quotation_revisions SET status = 'submitted' WHERE id = :d",
        d=draft,
    )


async def test_db09_line_rule_and_sums(client, db_session, actors, vocab):
    _, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    draft = await _revision(db_session, q["id"], "draft")
    assert "line_total_rule" in await refused(
        db_session,
        "UPDATE quotation_items SET line_total = line_total + 1 WHERE revision_id = :d",
        d=draft,
    )
    await sql(
        db_session,
        # Internally consistent (VAT and total CHECKs hold), but not the sum
        # of the lines (2,500.00): only the submit trigger can see that.
        "UPDATE quotation_revisions SET items_subtotal = 2600, tax_amount = 364,"
        " total = 2964 WHERE id = :d",
        d=draft,
    )
    assert "sums do not match" in await _submit_sql(db_session, draft)


async def test_db11_lines_deviations_and_shipping(client, db_session, actors, vocab):
    _, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    draft = await _revision(db_session, q["id"], "draft")
    async with db_session.begin_nested() as nested:
        await sql(
            db_session,
            "UPDATE quotation_items SET offered_quantity = 500, line_total = 1250"
            " WHERE revision_id = :d",
            d=draft,
        )
        await sql(
            db_session,
            "UPDATE quotation_revisions SET items_subtotal = 1250, tax_amount = 175,"
            " total = 1425 WHERE id = :d",
            d=draft,
        )
        assert "unflagged deviations" in await _submit_sql(db_session, draft)
        await nested.rollback()
    assert "pk_quotation_items" in await refused(
        db_session,
        "INSERT INTO quotation_items SELECT * FROM quotation_items WHERE revision_id = :d",
        d=draft,
    )
    async with db_session.begin_nested() as nested:
        await sql(
            db_session, "DELETE FROM quotation_items WHERE revision_id = :d", d=draft
        )
        assert "has no line" in await _submit_sql(db_session, draft)
        await nested.rollback()
    async with db_session.begin_nested() as nested:
        await sql(
            db_session,
            "UPDATE quotation_revisions SET delivery_method = 'ex_works' WHERE id = :d",
            d=draft,
        )
        await sql(
            db_session,
            "INSERT INTO quotation_charges (id, revision_id, position, kind, amount)"
            " VALUES (gen_random_uuid(), :d, 1, 'shipping', 0)",
            d=draft,
        )
        assert "shipping charge" in await _submit_sql(db_session, draft)
        await nested.rollback()


async def test_db11_partial_revision_is_allowed(client, db_session, actors, vocab):
    from tests.phase5.conftest import item_body

    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(
        client,
        actors,
        vocab,
        items=[item_body(vocab), item_body(vocab, name="Second box")],
    )
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    r = await client.put(
        f"{fac(actors)}/{inv['id']}/quotation/draft",
        json=draft_body(rfq),
        headers=actors.h("f_member"),
    )
    draft = await _revision(db_session, r.json()["id"], "draft")
    await sql(
        db_session,
        "UPDATE quotation_revisions SET status = 'submitted' WHERE id = :d",
        d=draft,
    )


async def test_db21_trigger_sets_clock_and_refuses_after_deadline(
    client, db_session, actors, vocab
):
    rfq, _, q = await quoted(client, actors, vocab, db_session, submit=False)
    draft = await _revision(db_session, q["id"], "draft")
    async with db_session.begin_nested() as nested:
        await sql(
            db_session,
            "UPDATE quotation_revisions SET status = 'submitted',"
            " submitted_at = '2000-01-01T00:00:00Z' WHERE id = :d",
            d=draft,
        )
        stamped = await db_session.scalar(
            sa.text(
                "SELECT submitted_at > now() - interval '1 hour'"
                " FROM quotation_revisions WHERE id = :d"
            ),
            {"d": draft},
        )
        assert stamped is True  # the caller's value is ignored
        await nested.rollback()
    await make_due(db_session, rfq["id"])
    assert "not open for quotations" in await _submit_sql(db_session, draft)


# ───────────────────────── the migration ─────────────────────────


async def test_downgrade_is_blocked_by_invitations(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    await invite(client, actors, rfq)
    with pytest.raises(m52.MigrationBlockedError):
        await _run(db_session, m52.downgrade)


async def test_downgrade_then_upgrade_restores_m52(db_session):
    tables = (
        "rfq_invitations",
        "quotations",
        "quotation_revisions",
        "quotation_items",
        "quotation_charges",
        "quotation_attachments",
    )

    async def present() -> set[str]:
        rows = await db_session.execute(
            sa.text("SELECT tablename FROM pg_tables WHERE tablename = ANY(:t)"),
            {"t": list(tables)},
        )
        return {r[0] for r in rows}

    async def listing_column() -> bool:
        return bool(
            await db_session.scalar(
                sa.text(
                    "SELECT count(*) FROM information_schema.columns WHERE"
                    " table_name = 'factories' AND column_name = 'rfq_listing'"
                )
            )
        )

    await _run(db_session, messages.downgrade)  # they reference the orders
    await _run(db_session, m56.downgrade)  # the ledger references invitations
    await _run(db_session, m55.downgrade)  # Step 5.5: M5.5 replaces the CHECK
    await _run(db_session, m54.downgrade)  # Step 5.4: M5.4 replaces the CHECK
    await _run(db_session, m53.downgrade)  # Step 5.3: M5.3 depends on M5.2
    await _run(db_session, m52.downgrade)
    assert await present() == set() and not await listing_column()
    await _run(db_session, m52.upgrade)
    await _run(db_session, m53.upgrade)
    await _run(db_session, m54.upgrade)
    await _run(db_session, m55.upgrade)
    await _run(db_session, m56.upgrade)
    await _run(db_session, messages.upgrade)
    assert await present() == set(tables) and await listing_column()
    triggers = await db_session.scalar(
        sa.text(
            "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgname IN"
            " ('quotation_revision_immutable', 'quotation_revision_submit',"
            " 'quotation_items_immutable', 'quotation_charges_immutable',"
            " 'quotation_attachments_immutable')"
        )
    )
    assert triggers == 5
