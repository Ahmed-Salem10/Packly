"""Step 5.4 (M5.4): the order transition audit actions in the database and
the migration (OP-04, OP-05; S-11).

The audit CHECK mirrors ``ALLOWED_METADATA``: each new action accepts its
keys only; the downgrade refuses while order transition audit events (or an
``award_ended`` close) exist, and otherwise removes the actions again.
"""

import json
import uuid

import pytest
import sqlalchemy as sa

from packly.core.audit import ALLOWED_METADATA
from tests.phase5.conftest import award, close_rfq, quoted
from tests.phase5.test_rfq_constraints import _run, m54, m55, refused, sql

INSERT = (
    "INSERT INTO audit_events"
    " (id, actor_type, action, target_type, target_id, metadata)"
    " VALUES (:id, 'system', :a, 'order', :t, CAST(:m AS jsonb))"
)


async def _insert(db, action: str, metadata: dict) -> None:
    await sql(
        db,
        INSERT,
        id=uuid.uuid4(),
        a=action,
        t=uuid.uuid4(),
        m=json.dumps(metadata),
    )


def test_migration_mirrors_the_allowlist():
    for action, keys in m54.AUDIT_METADATA.items():
        assert ALLOWED_METADATA[action] == frozenset(keys), action
    assert set(m54.NEW_ACTIONS) == {
        "order.confirmed",
        "order.declined",
        "order.started",
        "order.completed",
        "order.cancelled",
        "order.completion_requested",
    }


async def test_check_accepts_the_new_keys_only(db_session):
    await _insert(
        db_session, "order.cancelled", {"reason": "duplicate", "from": "confirmed"}
    )
    await _insert(db_session, "order.confirmed", {})
    message = await refused(
        db_session,
        INSERT,
        id=uuid.uuid4(),
        a="order.confirmed",
        t=uuid.uuid4(),
        m=json.dumps({"note": "free text"}),
    )
    assert "ck_audit_events_metadata_allowed" in message
    await db_session.rollback()


async def test_downgrade_is_blocked_by_order_transitions(
    client, db_session, actors, vocab
):
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    order_id = r.json()["order_id"]
    path = f"/v1/organizations/{actors.orgs['f']}/orders/{order_id}"
    version = (await client.get(path, headers=actors.h("f_owner"))).json()["version"]
    r = await client.post(
        f"{path}/confirm", json={"version": version}, headers=actors.h("f_owner")
    )
    assert r.status_code == 200, r.text
    with pytest.raises(m54.MigrationBlockedError):
        await _run(db_session, m54.downgrade)


async def test_downgrade_is_blocked_by_an_award_ended_close(db_session):
    await sql(
        db_session,
        "INSERT INTO audit_events"
        " (id, actor_type, action, target_type, target_id, metadata)"
        " VALUES (:id, 'system', 'rfq.closed', 'rfq', :t,"
        " CAST(:m AS jsonb))",
        m=json.dumps({"reason": "award_ended"}),
        id=uuid.uuid4(),
        t=uuid.uuid4(),
    )
    with pytest.raises(m54.MigrationBlockedError):
        await _run(db_session, m54.downgrade)


async def test_offline_downgrade_carries_the_guard():
    assert "c4e8a2f6d1b9 downgrade refused" in m54.DOWNGRADE_GUARD_SQL
    for action in m54.NEW_ACTIONS:
        assert f"'{action}'" in m54.DOWNGRADE_GUARD_SQL
    assert "award_ended" in m54.DOWNGRADE_GUARD_SQL


async def test_downgrade_then_upgrade_restores_m54(db_session):
    await _run(db_session, m55.downgrade)  # Step 5.5: M5.5 replaces the CHECK
    await _run(db_session, m54.downgrade)
    message = await refused(
        db_session,
        INSERT,
        id=uuid.uuid4(),
        a="order.confirmed",
        t=uuid.uuid4(),
        m="{}",
    )
    assert "ck_audit_events_action_known" in message
    await _run(db_session, m54.upgrade)
    await _run(db_session, m55.upgrade)
    await _insert(db_session, "order.confirmed", {})
    count = await db_session.scalar(
        sa.text("SELECT count(*) FROM audit_events WHERE action = 'order.confirmed'")
    )
    assert count >= 1
    await db_session.rollback()
