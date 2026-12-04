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
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from packly.core.models import Base, IdMixin, TimestampMixin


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

    governorate: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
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

    capabilities: Mapped[list["Capability"]] = relationship(
        back_populates="factory",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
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
