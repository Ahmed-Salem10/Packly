import uuid
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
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
class OrganizationCreate(BaseModel):
    name: Name100
    org_type: OrgType
    address: Address200


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    type: OrgType
    verified: bool
    address: str


# ───────────────────────── Memberships ─────────────────────────
class MemberAdd(_EmailMixin):
    role: MembershipType = MembershipType.member


class MemberRoleUpdate(BaseModel):
    role: MembershipType


class MembershipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: MembershipType


class UserOrganizationRead(BaseModel):
    """An organization together with the current user's role in it."""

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


class MeMembership(BaseModel):
    organization: MeOrganization
    role: MembershipType


class MeStaff(BaseModel):
    role: MembershipType


class MeResponse(BaseModel):
    user: MeUser
    memberships: list[MeMembership]
    staff: MeStaff | None


class RegisterRequest(UserCreate):
    """Creates an account after the email OTP proves control of the address."""

    model_config = ConfigDict(extra="forbid")

    code: OTPCode
