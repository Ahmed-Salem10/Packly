import enum
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from packly.core.models import Base, IdMixin, TimestampMixin
from packly.modules.catalog.vocabulary.models import VocabularyValue


class FactoryKind(str, enum.Enum):
    factory = "factory"
    distributor = "distributor"


class Factory(Base, IdMixin, TimestampMixin):
    __tablename__ = "factories"

    __table_args__ = (
        CheckConstraint(
            "response_rate IS NULL OR (response_rate >= 0 AND response_rate <= 1)",
            name="response_rate_range",
        ),
        CheckConstraint(
            "avg_reply_min IS NULL OR avg_reply_min >= 0",
            name="avg_reply_min_non_negative",
        ),
        CheckConstraint(
            "governorate_list = 'governorate'", name="governorate_list_fixed"
        ),
        CheckConstraint(
            "established_year IS NULL OR established_year BETWEEN 1800 AND 2100",
            name="established_year_range",
        ),
        CheckConstraint(
            "workforce_band IS NULL OR workforce_band IN "
            "('1_10', '11_50', '51_200', '201_500', '500_plus')",
            name="workforce_band_known",
        ),
        CheckConstraint("version > 0", name="version_positive"),
        ForeignKeyConstraint(
            ["governorate_id", "governorate_list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_factories_governorate",
            ondelete="RESTRICT",
        ),
        Index("ix_factories_governorate_id", "governorate_id"),
        # Target of the gallery's org-bound reference (M3).
        UniqueConstraint("id", "org_id", name="uq_factories_id_org_id"),
    )

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    # Phase 4 (M1): a typed reference to the governorate vocabulary; the
    # former free text is archived in catalog_legacy_values. NULL until an
    # unmatched legacy value is mapped by staff.
    governorate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    governorate_list: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'governorate'")
    )

    wa_phone: Mapped[str] = mapped_column(
        String(15),
        nullable=False,
        unique=True,
    )

    kind: Mapped[FactoryKind] = mapped_column(
        Enum(
            FactoryKind,
            native_enum=False,
            length=20,
        ),
        nullable=False,
    )

    active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )

    response_rate: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    avg_reply_min: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    established_year: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    workforce_band: Mapped[str | None] = mapped_column(String(20), nullable=True)
    coverage_all: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # In the buyers' factory directory. On from the start; the owner may hide it.
    rfq_listing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    rfq_listing_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    governorate_value: Mapped[VocabularyValue | None] = relationship(
        primaryjoin="Factory.governorate_id == VocabularyValue.id",
        foreign_keys="Factory.governorate_id",
        viewonly=True,
        # A separate SELECT, never a join: factory rows are locked with
        # FOR UPDATE, which PostgreSQL refuses on the nullable side of an
        # outer join.
        lazy="selectin",
    )

    capabilities: Mapped[list["Capability"]] = relationship(
        back_populates="factory",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    @property
    def governorate(self) -> str | None:
        """The governorate code (the staff API keeps the field name, PD-16)."""
        return self.governorate_value.code if self.governorate_value else None

    @property
    def governorate_label_ar(self) -> str | None:
        return self.governorate_value.label_ar if self.governorate_value else None


class FactoryValue(Base):
    """Coverage governorates and services of a factory (typed references)."""

    __tablename__ = "factory_values"
    __table_args__ = (
        CheckConstraint("list IN ('governorate', 'service')", name="list_allowed"),
        ForeignKeyConstraint(
            ["value_id", "list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_factory_values_value",
            ondelete="RESTRICT",
        ),
        Index("ix_factory_values_value_id", "value_id"),
    )

    factory_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("factories.id", ondelete="CASCADE"), primary_key=True
    )
    value_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    list_name: Mapped[str] = mapped_column("list", String(20), nullable=False)

    value: Mapped[VocabularyValue] = relationship(
        primaryjoin="FactoryValue.value_id == VocabularyValue.id",
        foreign_keys="FactoryValue.value_id",
        viewonly=True,
        lazy="joined",
    )


class Capability(Base, IdMixin, TimestampMixin):
    """A product or service a factory offers (PD-1), with coded values.

    Phase 4 (M2): the former free-text ``product_type``, ``materials`` and
    ``printing`` are archived in ``catalog_legacy_values``; a row whose
    legacy text did not match is flagged ``needs_mapping`` until staff map
    it. The staff API keeps the old field names (PD-16) through the
    properties below.
    """

    __tablename__ = "capabilities"

    __table_args__ = (
        CheckConstraint("moq > 0", name="moq_positive"),
        CheckConstraint("lead_days > 0", name="lead_days_positive"),
        CheckConstraint("offering IN ('product', 'service')", name="offering_known"),
        CheckConstraint(
            "packaging_type_list = 'packaging_type'", name="packaging_type_list_fixed"
        ),
        CheckConstraint(
            "product_type_id IS NULL OR packaging_type_id IS NOT NULL",
            name="product_type_needs_packaging_type",
        ),
        CheckConstraint(
            "moq_unit IN ('piece', 'sheet', 'kg', 'carton')", name="moq_unit_known"
        ),
        CheckConstraint(
            "lead_time_unit IN ('day', 'week')", name="lead_time_unit_known"
        ),
        CheckConstraint(
            "lead_time_unit <> 'week' OR lead_days % 7 = 0",
            name="lead_time_whole_weeks",
        ),
        CheckConstraint(
            "size_min_mm IS NULL OR size_min_mm BETWEEN 1 AND 10000",
            name="size_min_range",
        ),
        CheckConstraint(
            "size_max_mm IS NULL OR size_max_mm BETWEEN 1 AND 10000",
            name="size_max_range",
        ),
        CheckConstraint(
            "size_min_mm IS NULL OR size_max_mm IS NULL OR size_min_mm <= size_max_mm",
            name="size_order",
        ),
        CheckConstraint("version > 0", name="version_positive"),
        ForeignKeyConstraint(
            ["packaging_type_id", "packaging_type_list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_capabilities_packaging_type",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["product_type_id", "packaging_type_id"],
            ["vocabulary_values.id", "vocabulary_values.parent_id"],
            name="fk_capabilities_product_type",
            ondelete="RESTRICT",
        ),
        Index("ix_capabilities_packaging_type_id", "packaging_type_id"),
        Index("ix_capabilities_product_type_id", "product_type_id"),
    )

    factory_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("factories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    offering: Mapped[str] = mapped_column(
        String(10), nullable=False, default="product", server_default=text("'product'")
    )
    # NULL only while an unmatched legacy value waits for staff mapping.
    packaging_type_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    packaging_type_list: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'packaging_type'")
    )
    product_type_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)

    summary: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    moq: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    moq_unit: Mapped[str] = mapped_column(
        String(10), nullable=False, default="piece", server_default=text("'piece'")
    )

    # Normalised; lead_time_unit records how it was entered (a week = 7 days).
    lead_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    lead_time_unit: Mapped[str] = mapped_column(
        String(10), nullable=False, default="day", server_default=text("'day'")
    )
    size_min_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_max_mm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sort_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    # When the described content last changed (for later re-embedding).
    content_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    needs_mapping: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(1024),
        nullable=True,
        deferred=True,
    )

    factory: Mapped[Factory] = relationship(
        back_populates="capabilities",
    )

    # Separate SELECTs, never joins: capability rows are locked FOR UPDATE.
    packaging_type_value: Mapped[VocabularyValue | None] = relationship(
        primaryjoin="Capability.packaging_type_id == VocabularyValue.id",
        foreign_keys="Capability.packaging_type_id",
        viewonly=True,
        lazy="selectin",
    )
    product_type_value: Mapped[VocabularyValue | None] = relationship(
        primaryjoin="Capability.product_type_id == VocabularyValue.id",
        foreign_keys="Capability.product_type_id",
        viewonly=True,
        lazy="selectin",
    )
    value_rows: Mapped[list["CapabilityValue"]] = relationship(
        primaryjoin="Capability.id == CapabilityValue.capability_id",
        foreign_keys="CapabilityValue.capability_id",
        viewonly=True,
        lazy="selectin",
    )

    def values_in(self, list_name: str) -> list[VocabularyValue]:
        found = [r.value for r in self.value_rows if r.list_name == list_name]
        return sorted(found, key=lambda v: (v.sort_order, v.code))

    # ── Staff API compatibility (PD-16): the old names, now codes ──
    @property
    def product_type(self) -> str | None:
        """The most specific code: the product type, else the packaging type."""
        value = self.product_type_value or self.packaging_type_value
        return value.code if value else None

    @property
    def product_type_label_ar(self) -> str | None:
        value = self.product_type_value or self.packaging_type_value
        return value.label_ar if value else None

    @property
    def packaging_type(self) -> str | None:
        return self.packaging_type_value.code if self.packaging_type_value else None

    @property
    def materials(self) -> list[str]:
        return [v.code for v in self.values_in("material")]

    @property
    def materials_label_ar(self) -> list[str]:
        return [v.label_ar for v in self.values_in("material")]

    @property
    def printing(self) -> list[str]:
        return [v.code for v in self.values_in("printing_method")]

    @property
    def printing_label_ar(self) -> list[str]:
        return [v.label_ar for v in self.values_in("printing_method")]

    @property
    def finishes(self) -> list[str]:
        return [v.code for v in self.values_in("finish")]


class CapabilityValue(Base):
    """Materials, printing methods and finishes of a capability (typed)."""

    __tablename__ = "capability_values"
    __table_args__ = (
        CheckConstraint(
            "list IN ('material', 'printing_method', 'finish')", name="list_allowed"
        ),
        ForeignKeyConstraint(
            ["value_id", "list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_capability_values_value",
            ondelete="RESTRICT",
        ),
        Index("ix_capability_values_value_id", "value_id"),
    )

    capability_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("capabilities.id", ondelete="CASCADE"), primary_key=True
    )
    value_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    list_name: Mapped[str] = mapped_column("list", String(20), nullable=False)

    value: Mapped[VocabularyValue] = relationship(
        primaryjoin="CapabilityValue.value_id == VocabularyValue.id",
        foreign_keys="CapabilityValue.value_id",
        viewonly=True,
        lazy="joined",
    )


class FactoryGallery(Base):
    """Ordered gallery images of a factory (Phase 4, Step 4.3; R-GAL).

    Composite FKs bind each row to the factory's own organization and to a
    file of that same organization (M3), so a gallery can never show another
    organization's file.
    """

    __tablename__ = "factory_gallery"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position_non_negative"),
        ForeignKeyConstraint(
            ["factory_id", "organization_id"],
            ["factories.id", "factories.org_id"],
            name="fk_factory_gallery_factory",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["file_id", "organization_id"],
            ["files.id", "files.organization_id"],
            name="fk_factory_gallery_file",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "factory_id", "position", name="uq_factory_gallery_factory_id_position"
        ),
        Index("ix_factory_gallery_file_id", "file_id"),
    )

    factory_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
