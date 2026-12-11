"""Controlled vocabulary (Phase 4, Step 4.0; technical design 3.1, TD-1).

One table holds every business list. Other tables reference a value through
a composite foreign key ``(value_id, list)`` whose list column is a constant
with a CHECK, so a material slot can never point at a printing method: the
database proves it, not the service.

Values are never deleted (no route; every referencing FK is ``RESTRICT``).
Deactivation hides a value from new selections only.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    ARRAY,
    Boolean,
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from packly.core.models import Base, IdMixin, TimestampMixin

# Order matters only for display; the CHECK lists the same names.
VOCABULARY_LISTS: tuple[str, ...] = (
    "governorate",
    "packaging_type",
    "product_type",
    "material",
    "printing_method",
    "finish",
    "service",
)
# Seeded by migration and read-only in the application (TD-2).
READ_ONLY_LISTS: frozenset[str] = frozenset({"governorate"})


def _quoted(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


class VocabularyValue(Base, IdMixin, TimestampMixin):
    __tablename__ = "vocabulary_values"
    __table_args__ = (
        CheckConstraint(f"list IN ({_quoted(VOCABULARY_LISTS)})", name="list_known"),
        CheckConstraint("code ~ '^[a-z0-9_]{1,40}$'", name="code_format"),
        CheckConstraint(
            "(list = 'product_type') = (parent_id IS NOT NULL)",
            name="parent_only_for_product_type",
        ),
        CheckConstraint(
            "(parent_id IS NULL) = (parent_list IS NULL)", name="parent_list_matches"
        ),
        CheckConstraint(
            "parent_list IS NULL OR parent_list = 'packaging_type'",
            name="parent_is_packaging_type",
        ),
        CheckConstraint("char_length(btrim(label_ar)) > 0", name="label_ar_present"),
        CheckConstraint("version > 0", name="version_positive"),
        UniqueConstraint("list", "code", name="uq_vocabulary_values_list_code"),
        # Targets of the typed references below and in other tables.
        UniqueConstraint("id", "list", name="uq_vocabulary_values_id_list"),
        UniqueConstraint("id", "parent_id", name="uq_vocabulary_values_id_parent_id"),
        ForeignKeyConstraint(
            ["parent_id", "parent_list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_vocabulary_values_parent",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_vocabulary_values_list_label_ar",
            "list",
            text("lower(label_ar)"),
            unique=True,
        ),
    )

    list_name: Mapped[str] = mapped_column("list", String(20), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    label_ar: Mapped[str] = mapped_column(String(80), nullable=False)
    label_en: Mapped[str | None] = mapped_column(String(80), nullable=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    parent_list: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Reviewed alternative spellings used by exact/alias matching (PD-16).
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(String(80)), nullable=False, server_default=text("'{}'")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sort_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class LegacyValue(Base):
    """One original free-text value, archived by a migration (TD-10).

    Written once and never changed (a trigger refuses UPDATE and DELETE).
    ``row_id`` has no foreign key on purpose: the archive outlives the row.
    """

    __tablename__ = "catalog_legacy_values"
    __table_args__ = (
        CheckConstraint(
            "result IN ('exact', 'alias', 'unmatched')", name="result_known"
        ),
        CheckConstraint(
            "(result = 'unmatched') = (matched_value_id IS NULL)",
            name="match_matches_result",
        ),
        Index(
            "ix_catalog_legacy_values_unmatched",
            "source_table",
            "source_column",
            postgresql_where=text("result = 'unmatched'"),
        ),
        Index("ix_catalog_legacy_values_row_id", "row_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    source_table: Mapped[str] = mapped_column(String(40), nullable=False)
    source_column: Mapped[str] = mapped_column(String(40), nullable=False)
    row_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    original_text: Mapped[str] = mapped_column(String(200), nullable=False)
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    matched_value_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vocabulary_values.id", ondelete="RESTRICT"), nullable=True
    )
    migrated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class LegacyMapping(Base):
    """A manual mapping of one unmatched archive row (audited)."""

    __tablename__ = "catalog_legacy_mappings"

    archive_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalog_legacy_values.id", ondelete="RESTRICT"), primary_key=True
    )
    value_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vocabulary_values.id", ondelete="RESTRICT"), nullable=False
    )
    mapped_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    mapped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
