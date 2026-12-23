"""Audit trail (Phase 2 plan 1.9, 3.1; tests 4.3 item 7), against the TEST database.

The writer and the database enforce the same rules independently: fixed
metadata keys per action, identifier-only values, actor consistency, and an
append-only table (UPDATE, DELETE and TRUNCATE rejected by a trigger).
"""

import uuid

import pytest
import sqlalchemy as sa
import structlog
from sqlalchemy import func, select

from packly.core.audit import (
    ALLOWED_METADATA,
    AuditEvents,
    AuditMetadataError,
    record,
    validate_metadata,
)

SAMPLE: dict[str, dict[str, object]] = {
    "organization.created": {"type": "buyer"},
    "organization.updated": {"fields": ["name", "address"]},
    "organization.verification_changed": {"verified": True},
    "invitation.created": {"invitation_id": str(uuid.uuid4()), "role": "member"},
    "invitation.revoked": {"invitation_id": str(uuid.uuid4()), "role": "viewer"},
    "invitation.accepted": {"invitation_id": str(uuid.uuid4()), "role": "member"},
    "invitation.declined": {"invitation_id": str(uuid.uuid4()), "role": "viewer"},
    "membership.role_changed": {"from_role": "member", "to_role": "owner"},
    "membership.removed": {"role": "viewer"},
    "membership.left": {"role": "member"},
    "ownership.transferred": {"previous_owner_role": "member"},
    "staff.bootstrapped": {"os_user": "deploy"},
    "admin.organization.viewed": {},
    "admin.organization.members_viewed": {},
    "job.requeued": {"kind": "email.send"},
    "job.cancelled": {"kind": "email.send"},
    "file.uploaded": {"type": "pdf"},
    "file.deleted": {"type": "png"},
    "file.scan_rejected": {"type": "pdf"},
    "vocabulary.created": {"list": "material", "code": "kraft"},
    "vocabulary.updated": {"list": "material", "code": "kraft", "fields": ["label_ar"]},
    "vocabulary.deactivated": {"list": "material", "code": "kraft"},
    "vocabulary.reactivated": {"list": "material", "code": "kraft"},
    "vocabulary.legacy_mapped": {"source_column": "governorate", "list": "governorate"},
    "factory.profile_created": {"source": "factory"},
    "factory.profile_updated": {"source": "staff", "fields": ["name"]},
    "factory.linked": {"source": "staff"},
    "factory.unlinked": {"source": "staff"},
    "capability.created": {"source": "factory"},
    "capability.updated": {"source": "factory", "fields": ["moq"]},
    "capability.deleted": {"source": "factory"},
    "verification.submitted": {"kind": "review", "source": "factory"},
    "verification.withdrawn": {"kind": "review", "source": "factory"},
    "verification.documents_added": {"document_types": ["tax_card"]},
    "verification.document_reviewed": {
        "document_type": "tax_card",
        "review_status": "accepted",
    },
    "verification.document_viewed": {"document_type": "tax_card"},
    "verification.approved": {"kind": "review", "reasons": []},
    "verification.changes_requested": {"reasons": ["document_expired"]},
    "verification.rejected": {"kind": "re_review", "reasons": ["other"]},
    "verification.revoked": {"reason": "fraud", "source": "staff"},
    "verification.override_granted": {},
    # Phase 5, Step 5.1 (M5.1).
    "rfq.created": {},
    "rfq.published": {},
    "rfq.deadline_extended": {},
    "rfq.closed": {"reason": "manual"},
    "rfq.cancelled": {"reason": "budget"},
    # Step 5.2 (M5.2).
    "factory.rfq_listing_changed": {"listed": True},
    "rfq.invitation_created": {},
    "rfq.invitation_accepted": {},
    "rfq.invitation_declined": {"reason": "capacity"},
    "rfq.invitation_revoked": {"reason": "invited_by_mistake"},
    "rfq.attachment_viewed": {},
    "quotation.submitted": {"revision_no": "1"},
    "quotation.withdrawn": {"reason": "pricing_error"},
    # Step 5.3 (M5.3).
    "award.created": {
        "quotation_id": "00000000-0000-0000-0000-000000000001",
        "revision_id": "00000000-0000-0000-0000-000000000002",
        "order_id": "00000000-0000-0000-0000-000000000003",
    },
    "quotation.attachment_viewed": {},
    "order.document_viewed": {},
    # Step 5.4 (M5.4).
    "order.confirmed": {},
    "order.declined": {"reason": "capacity"},
    "order.started": {},
    "order.completed": {},
    "order.cancelled": {"reason": "factory_unable", "from": "confirmed"},
    "order.completion_requested": {},
    "staff.sourcing_viewed": {"view": "rfq", "reason": "customer_request"},
    "staff.sourcing_file_downloaded": {"reason": "incident"},
    "organization.suspended": {},
    "organization.reactivated": {},
    "organization.rfq_blocked": {},
    "organization.rfq_unblocked": {},
    "organization.deleted": {"type": "factory"},
    "subscription.activated": {"period": "month", "amount_egp": "750"},
    "subscription.cancelled": {"period": "month", "amount_egp": "750"},
}


async def _count(db_session) -> int:
    return (
        await db_session.execute(select(func.count()).select_from(AuditEvents))
    ).scalar_one()


async def _insert_raw(
    db_session, *, action: str, metadata: str, actor_type="user", actor=True
):
    await db_session.execute(
        sa.text(
            "INSERT INTO audit_events (id, actor_type, actor_user_id, action, "
            "target_type, target_id, metadata) VALUES (gen_random_uuid(), :t, :a, "
            ":action, 'organization', gen_random_uuid(), CAST(:m AS jsonb))"
        ),
        {
            "t": actor_type,
            "a": uuid.uuid4() if actor else None,
            "action": action,
            "m": metadata,
        },
    )


def test_sample_covers_every_action():
    assert set(SAMPLE) == set(ALLOWED_METADATA)


# ───────────── writer ─────────────
async def test_record_writes_one_event_with_the_expected_fields(db_session):
    actor, org, target = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    before = await _count(db_session)
    structlog.contextvars.bind_contextvars(request_id="req-audit-1")
    try:
        record(
            db_session,
            action="membership.role_changed",
            target_type="membership",
            target_id=target,
            actor_user_id=actor,
            organization_id=org,
            target_user_id=target,
            metadata={"from_role": "member", "to_role": "viewer"},
        )
        await db_session.flush()
    finally:
        structlog.contextvars.unbind_contextvars("request_id")
    assert await _count(db_session) == before + 1
    event = (
        await db_session.execute(
            select(AuditEvents).where(AuditEvents.target_id == target)
        )
    ).scalar_one()
    assert event.actor_type == "user"
    assert event.actor_user_id == actor
    assert event.organization_id == org
    assert event.target_user_id == target
    assert event.request_id == "req-audit-1"
    assert event.event_metadata == {"from_role": "member", "to_role": "viewer"}
    assert event.occurred_at is not None


async def test_system_actor_has_no_user(db_session):
    target = uuid.uuid4()
    record(
        db_session,
        action="staff.bootstrapped",
        target_type="organization",
        target_id=target,
        actor_user_id=None,
        metadata={"os_user": "root"},
    )
    await db_session.flush()
    event = (
        await db_session.execute(
            select(AuditEvents).where(AuditEvents.target_id == target)
        )
    ).scalar_one()
    assert (event.actor_type, event.actor_user_id) == ("system", None)


@pytest.mark.parametrize("action", sorted(SAMPLE))
async def test_every_action_is_accepted_by_writer_and_database(db_session, action):
    """The application's rules and the database CHECKs agree for each action."""
    record(
        db_session,
        action=action,  # type: ignore[arg-type]
        target_type="organization",
        target_id=uuid.uuid4(),
        actor_user_id=uuid.uuid4(),
        metadata=SAMPLE[action],
    )
    await db_session.flush()


async def test_rolled_back_change_leaves_no_event(db_session):
    before = await _count(db_session)
    async with db_session.begin_nested() as nested:
        record(
            db_session,
            action="organization.created",
            target_type="organization",
            target_id=uuid.uuid4(),
            actor_user_id=uuid.uuid4(),
            metadata={"type": "factory"},
        )
        await db_session.flush()
        await nested.rollback()
    assert await _count(db_session) == before


@pytest.mark.parametrize(
    ("action", "metadata", "reason"),
    [
        ("organization.nuked", {}, "unknown audit action"),
        ("organization.created", {}, "stores exactly"),
        ("organization.created", {"type": "buyer", "name": "x"}, "stores exactly"),
        ("admin.organization.viewed", {"note": "x"}, "stores exactly"),
        ("membership.removed", {"role": "ali@example.com"}, "short identifiers"),
        ("membership.removed", {"role": "a" * 65}, "short identifiers"),
        ("membership.removed", {"role": "two words"}, "short identifiers"),
        ("membership.removed", {"role": {"nested": "x"}}, "short identifiers"),
        ("membership.removed", {"role": 7}, "short identifiers"),
        ("organization.updated", {"fields": ["name", "x@y.z"]}, "short identifiers"),
        ("organization.updated", {"fields": ["f"] * 17}, "short identifiers"),
    ],
)
def test_writer_rejects_metadata_outside_the_rules(action, metadata, reason):
    with pytest.raises(AuditMetadataError, match=reason):
        validate_metadata(action, metadata)


def test_writer_rejection_adds_nothing_to_the_session():
    class Session:
        def __init__(self) -> None:
            self.added: list = []

        def add(self, obj):
            self.added.append(obj)

    session = Session()
    with pytest.raises(AuditMetadataError):
        record(
            session,  # type: ignore[arg-type]
            action="membership.left",
            target_type="membership",
            target_id=uuid.uuid4(),
            actor_user_id=uuid.uuid4(),
            metadata={"role": "owner", "email": "a@b.c"},
        )
    assert session.added == []


# ───────────── database rules (independent of the writer) ─────────────
@pytest.mark.parametrize(
    ("action", "metadata", "constraint"),
    [
        (
            "organization.created",
            '{"type": "buyer", "email": "a@b.c"}',
            "metadata_allowed",
        ),
        ("organization.created", "{}", "metadata_allowed"),
        ("admin.organization.viewed", '{"x": 1}', "metadata_allowed"),
        ("organization.created", '["type"]', "metadata_allowed"),
        ("organization.renamed", "{}", "action_known"),
    ],
)
async def test_database_rejects_metadata_and_actions_outside_the_rules(
    db_session, action, metadata, constraint
):
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match=constraint):
            await _insert_raw(db_session, action=action, metadata=metadata)
        await nested.rollback()


@pytest.mark.parametrize(
    ("actor_type", "actor"), [("user", False), ("system", True), ("robot", True)]
)
async def test_database_rejects_inconsistent_actors(db_session, actor_type, actor):
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="ck_audit_events_actor"):
            await _insert_raw(
                db_session,
                action="admin.organization.viewed",
                metadata="{}",
                actor_type=actor_type,
                actor=actor,
            )
        await nested.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'membership.left' WHERE target_id = :t",
        "DELETE FROM audit_events WHERE target_id = :t",
        "TRUNCATE audit_events",
    ],
)
async def test_audit_events_are_append_only(db_session, statement):
    target = uuid.uuid4()
    record(
        db_session,
        action="admin.organization.viewed",
        target_type="organization",
        target_id=target,
        actor_user_id=uuid.uuid4(),
    )
    await db_session.flush()
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.DBAPIError, match="audit_events is append-only"):
            await db_session.execute(sa.text(statement), {"t": target})
        await nested.rollback()
    remaining = (
        await db_session.execute(
            select(func.count())
            .select_from(AuditEvents)
            .where(AuditEvents.target_id == target)
        )
    ).scalar_one()
    assert remaining == 1
