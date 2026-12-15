"""Step 5.5 (M5.5): the staff support audit actions and the idempotency
tombstone column; OP-04 and OP-05 for M5.5.

The migration mirrors ``ALLOWED_METADATA``; the CHECK accepts the new keys
only; the downgrade refuses while a staff support audit event or a purged
key exists (online and offline) and leaves the data intact; a down and up
round trip restores the CHECK and the column.
"""

import json
import uuid

import pytest
import sqlalchemy as sa

from packly.core.audit import ALLOWED_METADATA
from tests.phase5.test_rfq_constraints import _run, m55, refused, sql

INSERT = (
    "INSERT INTO audit_events"
    " (id, actor_type, action, target_type, target_id, metadata)"
    " VALUES (:id, 'system', :a, 'rfq', :t, CAST(:m AS jsonb))"
)


async def _insert(db, action: str, metadata: dict) -> uuid.UUID:
    event_id = uuid.uuid4()
    await sql(db, INSERT, id=event_id, a=action, t=uuid.uuid4(), m=json.dumps(metadata))
    return event_id


async def _purged_key(db) -> uuid.UUID:
    key_id = uuid.uuid4()
    await sql(
        db,
        "INSERT INTO idempotency_keys (id, scope, key, request_hash, status_code,"
        " response_purged_at) VALUES (:id, 'scope', :k, :h, 201, now())",
        id=key_id,
        k=uuid.uuid4().hex,
        h="0" * 64,
    )
    return key_id


def test_migration_mirrors_the_allowlist():
    for action, keys in m55.AUDIT_METADATA.items():
        assert ALLOWED_METADATA[action] == frozenset(keys), action
    assert set(m55.NEW_ACTIONS) == {
        "staff.sourcing_viewed",
        "staff.sourcing_file_downloaded",
    }


async def test_check_accepts_the_new_keys_only(db_session):
    await _insert(
        db_session, "staff.sourcing_viewed", {"view": "order", "reason": "incident"}
    )
    await _insert(db_session, "staff.sourcing_file_downloaded", {"reason": "other"})
    for action, metadata in (
        ("staff.sourcing_viewed", {"view": "search", "query": "1001"}),
        ("staff.sourcing_file_downloaded", {"reason": "other", "view": "rfq"}),
    ):
        message = await refused(
            db_session,
            INSERT,
            id=uuid.uuid4(),
            a=action,
            t=uuid.uuid4(),
            m=json.dumps(metadata),
        )
        assert "ck_audit_events_metadata_allowed" in message


async def test_downgrade_is_blocked_by_staff_reads(db_session):
    event_id = await _insert(
        db_session, "staff.sourcing_viewed", {"view": "rfq", "reason": "incident"}
    )
    with pytest.raises(m55.MigrationBlockedError):
        await _run(db_session, m55.downgrade)
    assert (
        await db_session.scalar(
            sa.text("SELECT count(*) FROM audit_events WHERE id = :i"), {"i": event_id}
        )
        == 1
    )


async def test_downgrade_is_blocked_by_a_purged_key(db_session):
    key_id = await _purged_key(db_session)
    with pytest.raises(m55.MigrationBlockedError):
        await _run(db_session, m55.downgrade)
    purged = await db_session.scalar(
        sa.text("SELECT response_purged_at FROM idempotency_keys WHERE id = :i"),
        {"i": key_id},
    )
    assert purged is not None  # the column and the tombstone are intact


async def test_offline_downgrade_carries_the_guard():
    assert "e9b3d7a5c2f8 downgrade refused" in m55.DOWNGRADE_GUARD_SQL
    for action in m55.NEW_ACTIONS:
        assert f"'{action}'" in m55.DOWNGRADE_GUARD_SQL
    assert "response_purged_at IS NOT NULL" in m55.DOWNGRADE_GUARD_SQL


async def test_downgrade_then_upgrade_restores_m55(db_session):
    async def column() -> int:
        return await db_session.scalar(
            sa.text(
                "SELECT count(*) FROM information_schema.columns WHERE"
                " table_name = 'idempotency_keys' AND column_name ="
                " 'response_purged_at'"
            )
        )

    await _run(db_session, m55.downgrade)
    assert await column() == 0
    message = await refused(
        db_session,
        INSERT,
        id=uuid.uuid4(),
        a="staff.sourcing_viewed",
        t=uuid.uuid4(),
        m=json.dumps({"view": "rfq", "reason": "other"}),
    )
    assert "ck_audit_events_action_known" in message
    await _run(db_session, m55.upgrade)
    assert await column() == 1
    await _insert(
        db_session, "staff.sourcing_viewed", {"view": "rfq", "reason": "other"}
    )
