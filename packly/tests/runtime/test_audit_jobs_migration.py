"""Phase 3 review C: migration b7e2a9c1d0f4 (job audit actions).

Runs the real upgrade()/downgrade() inside the test's rolled-back
transaction (as tests/test_org_migration.py does).
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tests.test_org_migration import _exec, _migrate

PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/b7e2a9c1d0f4_audit_job_actions.py"
)
_spec = importlib.util.spec_from_file_location("_audit_jobs_mig", PATH)
assert _spec and _spec.loader
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)


async def _job_event(db_session, metadata='{"kind": "x"}'):
    await _exec(
        db_session,
        "INSERT INTO audit_events (id, actor_type, action, target_type, target_id,"
        " metadata) VALUES (:i, 'system', 'job.requeued', 'job', :t, CAST(:m AS jsonb))",
        i=uuid.uuid4(),
        t=uuid.uuid4(),
        m=metadata,
    )


async def test_downgrade_refuses_while_job_audit_events_exist(db_session):
    await _job_event(db_session)
    with pytest.raises(mig._BASE.MigrationBlockedError):
        await _migrate(db_session, mig.downgrade)


async def test_downgrade_then_upgrade_without_job_events(db_session):
    await _migrate(db_session, mig.downgrade)
    nested = await db_session.begin_nested()
    with pytest.raises(IntegrityError, match="action_known"):
        await _job_event(db_session)
    await nested.rollback()
    await _migrate(db_session, mig.upgrade)
    await _job_event(db_session)  # allowed again


async def test_database_refuses_wrong_job_metadata(db_session):
    nested = await db_session.begin_nested()
    with pytest.raises(IntegrityError, match="metadata_allowed"):
        await _job_event(db_session, '{"kind": "x", "payload": "leak"}')
    await nested.rollback()


async def test_job_audit_events_are_append_only(db_session):
    await _job_event(db_session)
    nested = await db_session.begin_nested()
    with pytest.raises(sa.exc.DBAPIError, match="append-only"):
        await _exec(
            db_session, "DELETE FROM audit_events WHERE action = 'job.requeued'"
        )
    await nested.rollback()
