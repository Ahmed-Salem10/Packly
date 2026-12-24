import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

from packly.modules.identity.models import MembershipType, OrgType
from packly.modules.identity.utils.email import MAX_EMAIL_LENGTH, normalize_email
from packly.modules.identity.utils.phone import normalize_phone

Name150 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]
Name100 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Address200 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class _EmailMixin(BaseModel):
    """Validates the syntax, then normalizes (trim, lower case).

    Only ASCII addresses are accepted: Python's and PostgreSQL's lower() agree
    on ASCII, so the stored form, lookups and ix_users_lower_email always
    compare the same way.
    """

    email: EmailStr

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        if not v.isascii():
            raise ValueError("Email must contain only ASCII characters.")
        v = normalize_email(v)
        if len(v) > MAX_EMAIL_LENGTH:
            raise ValueError(f"Email must be at most {MAX_EMAIL_LENGTH} characters.")
        return v


class _OptionalPhoneMixin(BaseModel):
    """Optional contact phone, normalized to +20XXXXXXXXXX when given.

    InvalidPhoneError subclasses ValueError, so pydantic reports it as a
    normal validation error.
    """

    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: str | None) -> str | None:
        return None if v is None else normalize_phone(v)


# ───────────────────────── Users ─────────────────────────
class UserCreate(_EmailMixin, _OptionalPhoneMixin):
    name: Name150


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    phone: str | None
    name: str
    email: str


# ───────────────────────── Organizations ─────────────────────────
# Only these types can be created through the API; ``staff`` never can (1.8).
SelfServiceOrgType = Literal[OrgType.buyer, OrgType.factory]


class OrganizationCreate(BaseModel):
    """``POST /v1/organizations``. Unknown fields (``verified``, ...) are 422."""

    model_config = ConfigDict(extra="forbid")

    name: Name100
    type: SelfServiceOrgType
    address: Address200 | None = None  # optional (Q12)


class OrganizationUpdate(BaseModel):
    """``PATCH /v1/organizations/{org_id}``: name and/or address only.

    ``type`` and ``verified`` cannot change here (422 as unknown fields).
    ``address: null`` clears the address; ``name`` cannot be null.
    """

    model_config = ConfigDict(extra="forbid")

    name: Name100 | None = None
    address: Address200 | None = None

    @model_validator(mode="after")
    def _check_fields(self) -> "OrganizationUpdate":
        if not self.model_fields_set:
            raise ValueError("Give at least one of: name, address.")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null.")
        return self


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    type: OrgType
    verified: bool
    address: str | None
    created_at: datetime
    logo_file_id: uuid.UUID | None


class OrganizationDetail(BaseModel):
    """An organization as seen by one of its members."""

    organization: OrganizationRead
    role: MembershipType
    member_count: int


# ───────────────────────── Memberships ─────────────────────────
class MemberRoleUpdate(BaseModel):
    """``PATCH …/members/{user_id}``: unknown fields are 422 (Step 2.5)."""

    model_config = ConfigDict(extra="forbid")

    role: MembershipType


class MemberUser(BaseModel):
    """The user part of a member list entry (Step 2.5, U6): never the phone."""

    id: uuid.UUID
    name: str
    email: str


class MemberRead(BaseModel):
    """One member of an organization (Step 2.5 design 8.1)."""

    user: MemberUser
    role: MembershipType
    joined_at: datetime


PreviousOwner = Literal["keep_owner", "member", "viewer"]


class OwnershipTransferCreate(BaseModel):
    """``POST …/ownership-transfers``: both fields required (Q4, design 8.4)."""

    model_config = ConfigDict(extra="forbid")

    target_user_id: uuid.UUID
    previous_owner: PreviousOwner


class OwnershipTransferResult(BaseModel):
    """Both memberships after the transfer (U4); ``target.role`` is owner."""

    target: MemberRead
    previous_owner: MemberRead


class MembershipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: MembershipType


class UserOrganizationRead(BaseModel):
    """An organization together with the caller's role in it (my organizations)."""

    organization: OrganizationRead
    role: MembershipType


# ───────────────────────── Email OTP ─────────────────────────
OTPCode = Annotated[str, Field(min_length=6, max_length=6, pattern=r"^\d{6}$")]


class EmailOTPRequest(_EmailMixin):
    model_config = ConfigDict(extra="forbid")


class EmailOTPVerify(_EmailMixin):
    model_config = ConfigDict(extra="forbid")

    code: OTPCode


class OTPRequestResponse(BaseModel):
    message: str


class AccessTokenResponse(BaseModel):
    """The refresh token travels only in the HttpOnly cookie (design 5.10)."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class MeUser(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    phone: str | None


class MeOrganization(BaseModel):
    id: uuid.UUID
    name: str
    type: OrgType
    verified: bool
    logo_file_id: uuid.UUID | None


class MeMembership(BaseModel):
    organization: MeOrganization
    role: MembershipType


class MeStaff(BaseModel):
    role: MembershipType
    # Step 2.7 (S5, additive): the staff organization, for the team screens.
    organization_id: uuid.UUID


class MeResponse(BaseModel):
    user: MeUser
    memberships: list[MeMembership]
    staff: MeStaff | None


class NewOrganization(BaseModel):
    """The organization created together with a new account."""

    model_config = ConfigDict(extra="forbid")

    name: Name100
    type: SelfServiceOrgType


# The length bound only limits the work; the rules are in ``passwords``.
PasswordInput = Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class RegisterRequest(UserCreate):
    """Creates an account after the email OTP proves control of the address.

    Without ``password`` the account can sign in with an emailed code only.
    """

    model_config = ConfigDict(extra="forbid")

    code: OTPCode
    password: PasswordInput | None = None
    organization: NewOrganization | None = None


class PasswordLogin(_EmailMixin):
    model_config = ConfigDict(extra="forbid")

    password: PasswordInput


class PasswordReset(_EmailMixin):
    model_config = ConfigDict(extra="forbid")

    code: OTPCode
    password: PasswordInput


class SignInOptions(BaseModel):
    google: bool


class GooglePending(BaseModel):
    """The proven Google identity a new account will be created for."""

    email: str
    name: str


class GoogleRegister(_OptionalPhoneMixin):
    model_config = ConfigDict(extra="forbid")

    name: Name150
    organization: NewOrganization | None = None


# ───────────────────────── Invitations (Step 2.6) ─────────────────────────
InvitationRole = Literal["member", "viewer"]


class InvitationCreate(_EmailMixin):
    """``POST …/invitations``: invitations never grant ``owner`` (plan 1.4)."""

    model_config = ConfigDict(extra="forbid")

    role: InvitationRole


class InvitationInviter(BaseModel):
    id: uuid.UUID
    name: str


class InvitationRead(BaseModel):
    """A pending invitation as its organization's owners see it (O11)."""

    id: uuid.UUID
    email: str
    role: MembershipType
    status: Literal["pending", "expired"]
    expires_at: datetime
    created_at: datetime
    invited_by: InvitationInviter | None


class MyInvitationOrganization(BaseModel):
    id: uuid.UUID
    name: str
    type: OrgType
    verified: bool


class MyInvitationRead(BaseModel):
    """An invitation addressed to the caller; never anyone's email."""

    id: uuid.UUID
    organization: MyInvitationOrganization
    role: MembershipType
    invited_by_name: str | None
    expires_at: datetime
    created_at: datetime


class MyInvitationAccepted(BaseModel):
    organization_id: uuid.UUID
    role: MembershipType


# ───────── Step 2.7: platform staff (/v1/admin) ─────────
class AdminOrganizationRead(OrganizationRead):
    """A tenant organization in the staff directory (not audited, O6)."""

    member_count: int
    suspended_at: datetime | None
    rfq_blocked_at: datetime | None
    subscription_ends_at: datetime | None


class AdminOrganizationDetail(BaseModel):
    """One tenant organization as staff see it (audited read, O6)."""

    organization: OrganizationRead
    member_count: int
    owner_count: int


class VerificationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verified: StrictBool


class AuditEventRead(BaseModel):
    """An audit event for staff. ``request_id`` is not exposed (S7); the
    metadata never holds emails, codes, tokens or addresses (enforced when
    the event is written, O7)."""

    id: uuid.UUID
    occurred_at: datetime
    actor_type: Literal["user", "system"]
    actor_user_id: uuid.UUID | None
    organization_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: uuid.UUID
    target_user_id: uuid.UUID | None
    metadata: dict[str, str | bool | list[str]]
