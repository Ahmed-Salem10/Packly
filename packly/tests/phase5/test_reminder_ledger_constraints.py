"""Reminder correctness fix: the ``rfq_reminder_deliveries`` ledger and its
migration (``d6a4c8e2f5b1``).

One row per invitation and deadline value (primary key), deleted with its
invitation (``ON DELETE CASCADE``); the downgrade refuses while any delivery
is recorded (``MigrationBlockedError``), offline too (the SQL guard).
"""

import uuid
from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

from tests.phase5.conftest import invite, make_factory, published_rfq
from tests.phase5.test_rfq_constraints import _run, m56, refused, sql

INSERT = "INSERT INTO rfq_reminder_deliveries (invitation_id, deadline) VALUES (:i, :d)"


async def _invitation(client, actors, vocab, db) -> tuple[uuid.UUID, datetime]:
    await make_factory(db, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    [inv] = await invite(client, actors, rfq)
    return uuid.UUID(inv["id"]), datetime.fromisoformat(rfq["quote_deadline"])


async def _rows(db, invitation_id: uuid.UUID) -> int:
    return await db.scalar(
        sa.text(
            "SELECT count(*) FROM rfq_reminder_deliveries WHERE invitation_id = :i"
        ),
        {"i": invitation_id},
    )


async def _table(db) -> bool:
    return bool(
        await db.scalar(
            sa.text("SELECT to_regclass('public.rfq_reminder_deliveries') IS NOT NULL")
        )
    )


async def test_one_row_per_invitation_and_deadline(client, db_session, actors, vocab):
    inv, deadline = await _invitation(client, actors, vocab, db_session)
    await sql(db_session, INSERT, i=inv, d=deadline)
    message = await refused(db_session, INSERT, i=inv, d=deadline)
    assert "pk_rfq_reminder_deliveries" in message
    # Another deadline value of the same invitation is a new reminder.
    await sql(db_session, INSERT, i=inv, d=deadline + timedelta(hours=1))
    assert await _rows(db_session, inv) == 2
    delivered_at = await db_session.scalar(
        sa.text(
            "SELECT bool_and(delivered_at IS NOT NULL AND job_id IS NULL)"
            " FROM rfq_reminder_deliveries WHERE invitation_id = :i"
        ),
        {"i": inv},
    )
    assert delivered_at is True  # the default; the job id is optional


async def test_an_unknown_invitation_is_refused(db_session):
    message = await refused(
        db_session,
        INSERT,
        i=uuid.uuid4(),
        d=datetime.fromisoformat("2027-01-01T00:00Z"),
    )
    assert "fk_rfq_reminder_deliveries_invitation_id_rfq_invitations" in message


async def test_rows_are_deleted_with_their_invitation(
    client, db_session, actors, vocab
):
    inv, deadline = await _invitation(client, actors, vocab, db_session)
    await sql(db_session, INSERT, i=inv, d=deadline)
    await sql(db_session, "DELETE FROM rfq_invitations WHERE id = :i", i=inv)
    assert await _rows(db_session, inv) == 0


async def test_downgrade_is_blocked_by_a_recorded_delivery(
    client, db_session, actors, vocab
):
    inv, deadline = await _invitation(client, actors, vocab, db_session)
    await sql(db_session, INSERT, i=inv, d=deadline)
    with pytest.raises(m56.MigrationBlockedError):
        await _run(db_session, m56.downgrade)
    assert await _table(db_session)
    assert await _rows(db_session, inv) == 1  # the ledger is intact
    # The offline guard refuses the same state.
    message = await refused(db_session, m56.DOWNGRADE_GUARD_SQL)
    assert "d6a4c8e2f5b1 downgrade refused" in message


async def test_offline_downgrade_carries_the_guard():
    assert "d6a4c8e2f5b1 downgrade refused" in m56.DOWNGRADE_GUARD_SQL
    assert "FROM rfq_reminder_deliveries" in m56.DOWNGRADE_GUARD_SQL


async def test_downgrade_then_upgrade_restores_the_ledger(
    client, db_session, actors, vocab
):
    assert m56.down_revision == "e9b3d7a5c2f8"
    await _run(db_session, m56.downgrade)  # empty: allowed
    assert not await _table(db_session)
    await _run(db_session, m56.upgrade)
    assert await _table(db_session)
    inv, deadline = await _invitation(client, actors, vocab, db_session)
    await sql(db_session, INSERT, i=inv, d=deadline)
    assert "pk_rfq_reminder_deliveries" in await refused(
        db_session, INSERT, i=inv, d=deadline
    )
