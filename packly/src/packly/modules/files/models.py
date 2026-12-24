"""Tenant file records. The bytes live in :mod:`packly.core.storage` under a
key derived from the organization and file ids; this row is the only way to
reach them, and every query filters by organization."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin


class Files(Base, IdMixin):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'deleted')", name="status_known"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("char_length(sha256) = 64", name="sha256_hex"),
        CheckConstraint(
            "purpose IN ('general', 'gallery', 'verification', 'rfq', 'quotation',"
            " 'logo')",
            name="purpose_known",
        ),
        CheckConstraint(
            "(scanned_at IS NULL) = (scan_engine IS NULL)", name="scan_engine_with_scan"
        ),
        UniqueConstraint("id", "organization_id", name="uq_files_id_organization_id"),
        CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)", name="deleted_at_matches"
        ),
        Index(
            "ix_files_org_active_created",
            "organization_id",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "ix_files_deleted_at",
            "deleted_at",
            postgresql_where=text("status = 'deleted'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Phase 4 (M3): what the file is for, and the malware scan (TD-11).
    purpose: Mapped[str] = mapped_column(
        String(20), nullable=False, default="general", server_default="general"
    )
    scanned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    scan_engine: Mapped[str | None] = mapped_column(String(80), nullable=True)
