"""Factory subscriptions. Payment happens outside Packly (transfer, cash);
staff record the period here, and ``organizations.subscription_ends_at``
holds the end of the last period that was not cancelled."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin

PERIOD_MONTHS: dict[str, int] = {"month": 1, "quarter": 3, "year": 12}


class Subscriptions(Base, IdMixin):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint("period IN ('month', 'quarter', 'year')", name="period_known"),
        CheckConstraint("amount_egp BETWEEN 0 AND 1000000", name="amount_range"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        Index("ix_subscriptions_organization_id_ends_at", "organization_id", "ends_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    period: Mapped[str] = mapped_column(String(10), nullable=False)
    # Whole pounds; 0 is a free period.
    amount_egp: Mapped[int] = mapped_column(Integer, nullable=False)
    # Staff only, for example the transfer's reference.
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class SubscriptionReminders(Base):
    """One row per reminder sent, so none is sent twice."""

    __tablename__ = "subscription_reminders"
    __table_args__ = (
        CheckConstraint("stage IN ('week', 'day', 'ended')", name="stage_known"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    stage: Mapped[str] = mapped_column(String(10), primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
