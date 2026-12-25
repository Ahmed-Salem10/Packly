"""Packaging designs (the buyers' design tool): drafts, versions, brand kit.

``PackagingDesign`` is the document being edited; a save overwrites it.
``DesignVersion`` is a frozen copy: a database trigger refuses any change to
it, so what a request for quotation names is what the factory was sent.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin, TimestampMixin

DESIGN_KINDS = ("design", "template")
VERSION_KINDS = ("auto", "manual", "submitted")


class PackagingDesign(Base, IdMixin, TimestampMixin):
    __tablename__ = "packaging_designs"
    __table_args__ = (
        CheckConstraint(
            "char_length(btrim(name)) BETWEEN 1 AND 100", name="name_length"
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(f"kind IN {DESIGN_KINDS!r}", name="kind_known"),
        UniqueConstraint(
            "id", "organization_id", name="uq_packaging_designs_id_organization_id"
        ),
        Index(
            "ix_packaging_designs_organization_id_created_at",
            "organization_id",
            "created_at",
            "id",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="design", server_default="design"
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class DesignVersion(Base, IdMixin):
    __tablename__ = "design_versions"
    __table_args__ = (
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint(f"kind IN {VERSION_KINDS!r}", name="kind_known"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        UniqueConstraint(
            "design_id", "number", name="uq_design_versions_design_id_number"
        ),
        UniqueConstraint(
            "id", "organization_id", name="uq_design_versions_id_organization_id"
        ),
        Index("ix_design_versions_organization_id", "organization_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    # Null once the design is deleted: a version named by an RFQ outlives it.
    design_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("packaging_designs.id", ondelete="SET NULL"), nullable=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RfqDesign(Base):
    """The exact design version an RFQ asks to have priced."""

    __tablename__ = "rfq_designs"
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 10", name="position_range"),
        ForeignKeyConstraint(
            ["rfq_id", "buyer_org_id"],
            ["rfqs.id", "rfqs.buyer_org_id"],
            name="fk_rfq_designs_rfq",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["version_id", "buyer_org_id"],
            ["design_versions.id", "design_versions.organization_id"],
            name="fk_rfq_designs_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["file_id", "buyer_org_id"],
            ["files.id", "files.organization_id"],
            name="fk_rfq_designs_file",
            ondelete="RESTRICT",
        ),
        Index("ix_rfq_designs_version_id", "version_id"),
        Index("ix_rfq_designs_file_id", "file_id"),
    )

    rfq_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    version_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    buyer_org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class BrandKit(Base, TimestampMixin):
    """One per buyer organization: colours, fonts and logos to reuse."""

    __tablename__ = "brand_kits"
    __table_args__ = (CheckConstraint("version > 0", name="version_positive"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kit: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
