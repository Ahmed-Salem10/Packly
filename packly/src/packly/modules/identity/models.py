import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from packly.core.models import Base, IdMixin, TimestampMixin


class Users(Base, IdMixin, TimestampMixin):
    """A person. Email is the sign-in identifier; phone is optional contact data.

    ``email`` is stored normalized (trimmed, lower case, ASCII) and is unique
    case-insensitively (``ix_users_lower_email``). ``email_verified_at`` is set
    when the user proves control of the address with an email OTP at
    registration. NULL means never verified: such an account can never sign in
    or refresh a session, and there is no re-verification flow.
    """

    __tablename__ = "users"
    phone: Mapped[str | None] = mapped_column(String(15), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Argon2id (PHC format); NULL until the owner chooses a password.
    password_hash: Mapped[str | None] = mapped_column(
        String(255), nullable=True, deferred=True, deferred_raiseload=True
    )
    # Google's stable account id, once the owner signed in with Google.
    google_subject: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True
    )


# Case-insensitive uniqueness of email (the column's own unique constraint is
# case-sensitive and is kept).
Index("ix_users_lower_email", func.lower(Users.email), unique=True)


class OrgType(str, enum.Enum):
    buyer = "buyer"
    factory = "factory"
    staff = "staff"


class MembershipType(str, enum.Enum):
    owner = "owner"
    member = "member"
    viewer = "viewer"


class Organizations(Base, IdMixin, TimestampMixin):
    """A buyer, a factory, or Packly's own staff organization (at most one).

    Names are not unique (Q2) and the address is optional (Q12).
    """

    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("type IN ('buyer', 'factory', 'staff')", name="type_known"),
        Index(
            "uq_organizations_one_staff",
            "type",
            unique=True,
            postgresql_where=text("type = 'staff'"),
        ),
        # Phase 5 (M5.1): target of the typed references that prove an RFQ's
        # side is a buyer and an invitation's a factory (INV-05).
        UniqueConstraint("id", "type", name="uq_organizations_id_type"),
        CheckConstraint("verification_seq >= 0", name="verification_seq_non_negative"),
        CheckConstraint(
            "type <> 'factory' OR verified = (verification_grant_id IS NOT NULL)",
            name="factory_verified_iff_grant",
        ),
        CheckConstraint(
            "type = 'factory' OR verification_grant_id IS NULL",
            name="grant_only_for_factories",
        ),
        CheckConstraint(
            "(suspended_at IS NULL) = (suspension_reason IS NULL)",
            name="suspension_has_reason",
        ),
        CheckConstraint(
            "(rfq_blocked_at IS NULL) = (rfq_block_reason IS NULL)",
            name="rfq_block_has_reason",
        ),
        CheckConstraint(
            "type <> 'staff' OR suspended_at IS NULL", name="staff_never_suspended"
        ),
        CheckConstraint(
            "type = 'factory' OR (rfq_blocked_at IS NULL"
            " AND subscription_ends_at IS NULL)",
            name="factory_only_controls",
        ),
        Index(
            "ix_organizations_subscription_ends_at",
            "subscription_ends_at",
            postgresql_where=text("subscription_ends_at IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["verification_grant_id", "id", "verified"],
            [
                "verification_grants.id",
                "verification_grants.organization_id",
                "verification_grants.active",
            ],
            name="fk_organizations_verification_grant",
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["logo_file_id", "id"],
            ["files.id", "files.organization_id"],
            name="fk_organizations_logo_file",
            use_alter=True,
        ),
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[OrgType] = mapped_column(
        Enum(OrgType, native_enum=False, length=20), nullable=False
    )
    verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # One of its own files, purpose ``logo`` (modules/files/logo.py).
    logo_file_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    # Phase 4 (M4): for factory organizations ``verified`` equals "points at
    # an active grant of its own" (CHECKs and the composite FK below).
    verification_grant_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    verification_seq: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # Staff controls (modules/accounts): a suspended organization is closed to
    # its members; a blocked factory, or one whose subscription ended, gets no
    # new RFQs. ``subscription_ends_at`` NULL: no period was ever recorded.
    suspended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    suspension_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rfq_blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rfq_block_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    subscription_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Memberships(Base, IdMixin, TimestampMixin):
    __tablename__ = "memberships"

    __table_args__ = (
        UniqueConstraint("user_id", "organization_id"),
        CheckConstraint("role IN ('owner', 'member', 'viewer')", name="role_known"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )

    role: Mapped[MembershipType] = mapped_column(
        Enum(MembershipType, native_enum=False, length=20),
        nullable=False,
    )


SESSION_REVOKE_REASONS = (
    "logout",
    "logout_all",
    "refresh_reuse",
    "idle_timeout",
    "email_changed",
    "email_unverified",
    "migration",
    # Phase 7.1C-2: every session is revoked after a restore from backup.
    "restore",
    # The owner set a new password with an emailed code.
    "password_reset",
)


class Sessions(Base, TimestampMixin):
    """One sign-in in one browser (design 9.1). Its id is the token's ``sid``.

    Ids are standard-library UUID4 (D18), not the UUID7 of ``IdMixin``: a sid
    travels in every access token and must not reveal when the user signed in.
    """

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)",
            name="revocation_consistent",
        ),
        CheckConstraint(
            "revoke_reason IN ("
            + ", ".join(f"'{r}'" for r in SESSION_REVOKE_REASONS)
            + ")",
            name="revoke_reason_known",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_refreshed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoke_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class RefreshTokens(Base, TimestampMixin):
    """One refresh token of a session; exactly one is unused at a time.

    Only ``sha256(token)`` is stored. While a token is unused and inside its
    recovery window it also carries its own AES-256-GCM ciphertext, sealed
    with its parent token (design 7.3); never a plaintext token.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index(
            "uq_refresh_tokens_one_active",
            "session_id",
            unique=True,
            postgresql_where=text("used_at IS NULL"),
        ),
        CheckConstraint(
            "(recovery_ciphertext IS NULL) = (recovery_nonce IS NULL)",
            name="recovery_nonce_paired",
        ),
        CheckConstraint(
            "(recovery_ciphertext IS NULL) = (recovery_expires_at IS NULL)",
            name="recovery_expiry_paired",
        ),
        CheckConstraint(
            "(recovery_ciphertext IS NULL) = (recovery_version IS NULL)",
            name="recovery_version_paired",
        ),
        CheckConstraint(
            "used_at IS NULL OR recovery_ciphertext IS NULL",
            name="no_recovery_when_used",
        ),
        CheckConstraint(
            "recovery_nonce IS NULL OR octet_length(recovery_nonce) = 12",
            name="recovery_nonce_length",
        ),
        CheckConstraint(
            "recovery_version IS NULL OR recovery_version = 1",
            name="recovery_version_known",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="CASCADE"),
        nullable=True,
        unique=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recovery_ciphertext: Mapped[bytes | None] = mapped_column(
        LargeBinary, nullable=True
    )
    recovery_nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    recovery_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    recovery_version: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


INVITATION_STATUSES = ("pending", "accepted", "declined", "revoked", "expired")


class OrganizationInvitations(Base, IdMixin, TimestampMixin):
    """An invitation to join an organization (endpoints arrive in Step 2.6).

    No secret link: the invitee proves the address by signing in with an
    email OTP (plan 1.5).
    """

    __tablename__ = "organization_invitations"
    __table_args__ = (
        CheckConstraint("email = lower(btrim(email))", name="email_normalized"),
        CheckConstraint("role IN ('member', 'viewer')", name="role_known"),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'declined', 'revoked', 'expired')",
            name="status_known",
        ),
        CheckConstraint(
            "(responded_at IS NULL) = (status = 'pending')",
            name="responded_when_not_pending",
        ),
        CheckConstraint(
            "accepted_user_id IS NULL OR status = 'accepted'",
            name="accepted_user_only_when_accepted",
        ),
        Index(
            "uq_organization_invitations_one_pending",
            "organization_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_organization_invitations_pending_email",
            "email",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_organization_invitations_organization_id_status",
            "organization_id",
            "status",
        ),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="pending"
    )
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    accepted_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# The grant pointer's target table must be in the same metadata wherever the
# organization model is used (scripts included).
from packly.modules.verification import models as _verification_models  # noqa: F401
