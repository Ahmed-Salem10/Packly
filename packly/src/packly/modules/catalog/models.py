import enum
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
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
    __tablename__ = "capabilities"

    __table_args__ = (
        CheckConstraint(
            "moq > 0",
            name="moq_positive",
        ),
        CheckConstraint(
            "lead_days > 0",
            name="lead_days_positive",
        ),
        Index(
            "ix_capabilities_materials_gin",
            "materials",
            postgresql_using="gin",
        ),
        Index(
            "ix_capabilities_printing_gin",
            "printing",
            postgresql_using="gin",
        ),
    )

    factory_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("factories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    product_type: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
        index=True,
    )

    summary: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    moq: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    lead_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    materials: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        nullable=False,
        server_default=text("'{}'"),
    )

    printing: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        nullable=False,
        server_default=text("'{}'"),
    )

    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(1024),
        nullable=True,
        deferred=True,
    )

    factory: Mapped[Factory] = relationship(
        back_populates="capabilities",
    )
