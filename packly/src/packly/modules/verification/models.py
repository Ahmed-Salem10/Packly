"""Verification requests, their documents, and grants (technical design 3.3).

The database proves the grant invariant (M4): a factory organization is
``verified`` exactly when it points at an active grant of its own. These
models mirror M4 for Alembic's drift check; the CHECKs are written once, in
the migration.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin


class VerificationRequest(Base, IdMixin):
    __tablename__ = "verification_requests"
    __table_args__ = (
        UniqueConstraint(
            "id", "organization_id", name="uq_verification_requests_id_org"
        ),
        Index(
            "uq_verification_requests_one_open",
            "organization_id",
            unique=True,
            postgresql_where=text("status = 'submitted'"),
        ),
        Index(
            "uq_verification_requests_event_seq",
            "organization_id",
            "event_seq",
            unique=True,
            postgresql_where=text("event_seq IS NOT NULL"),
        ),
        Index("ix_verification_requests_status_submitted_at", "status", "submitted_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # No FKs to users: the history outlives the people it names (as audit).
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reason_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(40)), server_default=text("'{}'::varchar[]"), nullable=False
    )
    staff_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    internal_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    profile_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    event_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)


class VerificationRequestDocument(Base):
    __tablename__ = "verification_request_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_request_documents_request",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["file_id", "organization_id"],
            ["files.id", "files.organization_id"],
            name="fk_verification_request_documents_file",
            ondelete="RESTRICT",
        ),
        Index("ix_verification_request_documents_file_id", "file_id"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", nullable=False
    )
    review_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class VerificationGrant(Base, IdMixin):
    __tablename__ = "verification_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_grants_request",
        ),
        ForeignKeyConstraint(
            ["revoked_by_request_id", "organization_id"],
            ["verification_requests.id", "verification_requests.organization_id"],
            name="fk_verification_grants_revoked_by_request",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            "active",
            name="uq_verification_grants_id_org_active",
        ),
        UniqueConstraint(
            "organization_id", "granted_seq", name="uq_verification_grants_granted_seq"
        ),
        Index(
            "uq_verification_grants_one_active",
            "organization_id",
            unique=True,
            postgresql_where=text("active"),
        ),
        Index(
            "uq_verification_grants_revoked_seq",
            "organization_id",
            "revoked_seq",
            unique=True,
            postgresql_where=text("revoked_seq IS NOT NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    request_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    revoke_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    granted_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    revoked_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revoked_by_request_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
