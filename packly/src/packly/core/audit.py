"""Append-only audit trail (Phase 2 plan 1.9 and 3.1).

* ``record()`` adds one event to the caller's session: it is written in the
  same transaction as the change, so an action is never recorded without
  happening, nor done without being recorded. It never commits.
* Each action may store only its own metadata keys (``ALLOWED_METADATA``);
  the database enforces the same rule with a CHECK, and a trigger rejects
  UPDATE, DELETE and TRUNCATE. There is no update or delete function here.
* Values are restricted to short identifiers: no email addresses, codes,
  tokens or IP addresses (O7). Denied attempts go to logs, not here.
"""

import re
import uuid
from datetime import datetime
from typing import Literal

import structlog
from sqlalchemy import CheckConstraint, DateTime, Index, String, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from packly.core.models import Base

AuditAction = Literal[
    "organization.created",
    "organization.updated",
    "organization.verification_changed",
    "invitation.created",
    "invitation.revoked",
    "invitation.accepted",
    "invitation.declined",
    "membership.role_changed",
    "membership.removed",
    "membership.left",
    "ownership.transferred",
    "staff.bootstrapped",
    "admin.organization.viewed",
    "admin.organization.members_viewed",
    "job.requeued",
    "job.cancelled",
    "file.uploaded",
    "file.deleted",
    "file.scan_rejected",
    "vocabulary.created",
    "vocabulary.updated",
    "vocabulary.deactivated",
    "vocabulary.reactivated",
    "vocabulary.legacy_mapped",
    "factory.profile_created",
    "factory.profile_updated",
    "factory.linked",
    "factory.unlinked",
    "capability.created",
    "capability.updated",
    "capability.deleted",
    "verification.submitted",
    "verification.withdrawn",
    "verification.documents_added",
    "verification.document_reviewed",
    "verification.document_viewed",
    "verification.approved",
    "verification.changes_requested",
    "verification.rejected",
    "verification.revoked",
    "verification.override_granted",
]

ALLOWED_METADATA: dict[str, frozenset[str]] = {
    "organization.created": frozenset({"type"}),
    "organization.updated": frozenset({"fields"}),
    "organization.verification_changed": frozenset({"verified"}),
    "invitation.created": frozenset({"invitation_id", "role"}),
    "invitation.revoked": frozenset({"invitation_id", "role"}),
    "invitation.accepted": frozenset({"invitation_id", "role"}),
    "invitation.declined": frozenset({"invitation_id", "role"}),
    "membership.role_changed": frozenset({"from_role", "to_role"}),
    "membership.removed": frozenset({"role"}),
    "membership.left": frozenset({"role"}),
    "ownership.transferred": frozenset({"previous_owner_role"}),
    "staff.bootstrapped": frozenset({"os_user"}),
    "admin.organization.viewed": frozenset(),
    "admin.organization.members_viewed": frozenset(),
    # Phase 3 (Step 3.1): operator actions on jobs; target is the job.
    "job.requeued": frozenset({"kind"}),
    "job.cancelled": frozenset({"kind"}),
    # File storage step: target is the file; "type" is its extension.
    "file.uploaded": frozenset({"type"}),
    "file.deleted": frozenset({"type"}),
    "file.scan_rejected": frozenset({"type"}),
    # Phase 4, Step 4.0: staff vocabulary management (PD-14); target is the
    # value (or the archive row for a manual legacy mapping).
    "vocabulary.created": frozenset({"list", "code"}),
    "vocabulary.updated": frozenset({"list", "code", "fields"}),
    "vocabulary.deactivated": frozenset({"list", "code"}),
    "vocabulary.reactivated": frozenset({"list", "code"}),
    "vocabulary.legacy_mapped": frozenset({"source_column", "list"}),
    # Phase 4, Step 4.1: catalog writes from the factory and staff routes
    # (technical design 4.5); "source" is "factory" or "staff".
    "factory.profile_created": frozenset({"source"}),
    "factory.profile_updated": frozenset({"source", "fields"}),
    "factory.linked": frozenset({"source"}),
    "factory.unlinked": frozenset({"source"}),
    "capability.created": frozenset({"source"}),
    "capability.updated": frozenset({"source", "fields"}),
    "capability.deleted": frozenset({"source"}),
    # Phase 4, Step 4.4: verification (requirements 8.3). Reasons are the
    # PD-5 codes; "source" is factory, profile_edit, staff, re_review or
    # system. Notes are never audited.
    "verification.submitted": frozenset({"kind", "source"}),
    "verification.withdrawn": frozenset({"kind", "source"}),
    "verification.documents_added": frozenset({"document_types"}),
    "verification.document_reviewed": frozenset({"document_type", "review_status"}),
    "verification.document_viewed": frozenset({"document_type"}),
    "verification.approved": frozenset({"kind", "reasons"}),
    "verification.changes_requested": frozenset({"reasons"}),
    "verification.rejected": frozenset({"kind", "reasons"}),
    "verification.revoked": frozenset({"reason", "source"}),
    "verification.override_granted": frozenset(),
}

# Identifiers only: lower-case words, field names, uuids, OS user names.
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

MetadataValue = str | bool | list[str]


class AuditMetadataError(ValueError):
    """The metadata does not match the action's allowed keys or value rules."""


class AuditEvents(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("actor_type IN ('user', 'system')", name="actor_type_known"),
        CheckConstraint(
            "(actor_type = 'user') = (actor_user_id IS NOT NULL)",
            name="actor_user_matches_type",
        ),
        Index(
            "ix_audit_events_organization_id_occurred_at",
            "organization_id",
            text("occurred_at DESC"),
        ),
        Index(
            "ix_audit_events_actor_user_id_occurred_at",
            "actor_user_id",
            text("occurred_at DESC"),
        ),
        Index("ix_audit_events_target_id", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # No foreign keys: the record outlives the users and organizations it names.
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_metadata: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


def _check_value(value: object) -> MetadataValue:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and _SAFE_VALUE.match(value):
        return value
    if (
        isinstance(value, list)
        and len(value) <= 16
        and all(isinstance(v, str) and _SAFE_VALUE.match(v) for v in value)
    ):
        return list(value)
    raise AuditMetadataError("audit metadata values must be short identifiers")


def validate_metadata(
    action: str, metadata: dict[str, object]
) -> dict[str, MetadataValue]:
    allowed = ALLOWED_METADATA.get(action)
    if allowed is None:
        raise AuditMetadataError(f"unknown audit action {action!r}")
    if set(metadata) != allowed:
        raise AuditMetadataError(f"{action} stores exactly {sorted(allowed)}")
    return {key: _check_value(value) for key, value in metadata.items()}


def _request_id() -> str | None:
    rid = structlog.contextvars.get_contextvars().get("request_id")
    return rid[:64] if isinstance(rid, str) else None


def record(
    session: AsyncSession,
    *,
    action: AuditAction,
    target_type: str,
    target_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    organization_id: uuid.UUID | None = None,
    target_user_id: uuid.UUID | None = None,
    metadata: dict[str, object] | None = None,
) -> AuditEvents:
    """Add one audit event to ``session`` (flushed with the caller's change)."""
    event = AuditEvents(
        actor_type="user" if actor_user_id is not None else "system",
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        target_user_id=target_user_id,
        request_id=_request_id(),
        event_metadata=validate_metadata(action, metadata or {}),
    )
    session.add(event)
    return event
