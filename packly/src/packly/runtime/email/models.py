"""Email delivery records (Phase 3, Step 3.4, design 9.2).

The recipient's address is never stored here: the send handler resolves it
from ``to_user_id`` at send time (a user who changed their address gets mail
at the new one; a deleted user gets nothing). ``to_address_hash`` is a
pseudonymous SHA-256 of the normalized address used at send time, kept for
suppression matching only.

``context`` holds the small, non-secret values the template needs (an
organization name, a role), captured when the message is created, so every
retry renders byte-identical content (the provider's idempotency key refuses
a different body for the same key).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin

EMAIL_STATUSES = (
    "queued",
    "sent",
    "delivered",
    "bounced",
    "complained",
    "failed",
    "suppressed",
    "cancelled",
)
SUPPRESSION_REASONS = ("bounce", "complaint")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class EmailMessages(Base, IdMixin):
    __tablename__ = "email_messages"
    __table_args__ = (
        CheckConstraint(f"status IN ({_quoted(EMAIL_STATUSES)})", name="status_known"),
        CheckConstraint("octet_length(context::text) <= 4096", name="context_small"),
        Index(
            "ix_email_messages_provider_message_id",
            "provider_message_id",
            unique=True,
            postgresql_where=text("provider_message_id IS NOT NULL"),
        ),
        Index("ix_email_messages_created_at", "created_at"),
    )

    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    to_address_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    context: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="queued"
    )
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class EmailSuppressions(Base):
    __tablename__ = "email_suppressions"
    __table_args__ = (
        CheckConstraint(
            f"reason IN ({_quoted(SUPPRESSION_REASONS)})", name="reason_known"
        ),
    )

    address_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WebhookEvents(Base):
    """Provider event ids already processed (replay and duplicate guard)."""

    __tablename__ = "webhook_events"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
