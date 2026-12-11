import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from packly.modules.catalog.models import FactoryKind
from packly.modules.catalog.units import MoqUnit
from packly.modules.identity.utils.phone import normalize_phone

# ───────────────────────── Reusable types ─────────────────────────
Name150 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]
Governorate = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]
ProductType = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]
Summary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Tag = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]

# allow_inf_nan=False: NaN would slip past ge/le in some clients.
ResponseRate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Minutes = Annotated[int, Field(ge=0, le=100_000)]
Moq = Annotated[int, Field(gt=0, le=100_000_000)]
LeadDays = Annotated[int, Field(gt=0, le=3650)]
Tags = Annotated[list[Tag], Field(max_length=30)]


# ───────────────────────── Base classes ─────────────────────────
class StrictIn(BaseModel):
    """Base for every request body: unknown fields are rejected (422).

    `non_nullable` lists fields that are NOT NULL in the database. In a PATCH
    they may be omitted, but sending an explicit `null` is a 422 here instead
    of a 500 from Postgres later.
    """

    model_config = ConfigDict(extra="forbid")

    non_nullable: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _reject_explicit_null(self):
        for name in self.non_nullable & self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ORMOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _normalize_wa_phone(v: str | None) -> str | None:
    # InvalidPhoneError subclasses ValueError -> pydantic turns it into a 422.
    return None if v is None else normalize_phone(v)


# ───────────────────────── Capability ─────────────────────────
# Phase 4 (PD-16): the staff routes keep the field names. ``product_type``
# takes a packaging-type or product-type code (or an exactly matching legacy
# text); ``materials`` and ``printing`` take material and printing-method
# codes. Responses return codes and add the Arabic labels. The other fields
# are additive and optional.
Offering = Literal["product", "service"]
SizeMm = Annotated[int, Field(ge=1, le=10_000)]


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


class CapabilityCreate(StrictIn):
    product_type: ProductType
    summary: Summary
    moq: Moq
    lead_days: LeadDays
    materials: Tags = Field(default_factory=list)
    printing: Tags = Field(default_factory=list)
    offering: Offering = "product"
    moq_unit: MoqUnit = MoqUnit.piece
    finishes: Tags = Field(default_factory=list)
    size_min_mm: SizeMm | None = None
    size_max_mm: SizeMm | None = None

    @field_validator("materials", "printing", "finishes")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return _dedupe(v)


class CapabilityUpdate(StrictIn):
    non_nullable = frozenset(
        {
            "product_type",
            "summary",
            "moq",
            "lead_days",
            "materials",
            "printing",
            "offering",
            "moq_unit",
            "finishes",
        }
    )

    product_type: ProductType | None = None
    summary: Summary | None = None
    moq: Moq | None = None
    lead_days: LeadDays | None = None
    materials: Tags | None = None
    printing: Tags | None = None
    offering: Offering | None = None
    moq_unit: MoqUnit | None = None
    finishes: Tags | None = None
    size_min_mm: SizeMm | None = None
    size_max_mm: SizeMm | None = None

    @field_validator("materials", "printing", "finishes")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _dedupe(v)


class CapabilityResponse(ORMOut):
    # No `embedding` here, on purpose: it is 1024 numbers per row and must
    # never appear in a response. Only the fields listed below are serialized.
    id: uuid.UUID
    factory_id: uuid.UUID
    # The most specific code: the product type, else the packaging type.
    # NULL while an unmatched legacy value waits for staff mapping.
    product_type: str | None
    product_type_label_ar: str | None
    packaging_type: str | None
    offering: str
    summary: str
    moq: int
    moq_unit: str
    lead_days: int
    lead_time_unit: str
    materials: list[str]
    materials_label_ar: list[str]
    printing: list[str]
    printing_label_ar: list[str]
    finishes: list[str]
    size_min_mm: int | None
    size_max_mm: int | None
    needs_mapping: bool
    version: int
    created_at: datetime
    updated_at: datetime


# ───────────────────────── Factory ─────────────────────────
class FactoryCreate(StrictIn):
    org_id: uuid.UUID | None = None
    name: Name150
    governorate: Governorate
    wa_phone: str
    kind: FactoryKind

    @field_validator("wa_phone")
    @classmethod
    def _wa_phone(cls, v: str) -> str:
        return normalize_phone(v)  # 01012345678 / +20... / 0020... -> +20...


class FactoryUpdate(StrictIn):
    # Nullable on purpose: org_id=None un-links the org, response_rate=None /
    # avg_reply_min=None go back to "unknown".
    non_nullable = frozenset({"name", "governorate", "wa_phone", "kind", "active"})

    org_id: uuid.UUID | None = None
    name: Name150 | None = None
    governorate: Governorate | None = None
    wa_phone: str | None = None
    kind: FactoryKind | None = None
    active: bool | None = None
    response_rate: ResponseRate | None = None
    avg_reply_min: Minutes | None = None

    @field_validator("wa_phone")
    @classmethod
    def _wa_phone(cls, v: str | None) -> str | None:
        return _normalize_wa_phone(v)


class FactoryResponse(ORMOut):
    id: uuid.UUID
    org_id: uuid.UUID | None
    name: str
    # A vocabulary code since Phase 4 (PD-16: same field name; requests accept
    # a code or an exactly matching legacy text). NULL while an unmatched
    # legacy value waits for staff mapping.
    governorate: str | None
    governorate_label_ar: str | None
    wa_phone: str
    kind: FactoryKind
    active: bool
    response_rate: float | None
    avg_reply_min: int | None
    city: str | None
    address: str | None
    description: str | None
    established_year: int | None
    workforce_band: str | None
    coverage_all: bool
    version: int
    created_at: datetime
    updated_at: datetime


class FactoryDetailResponse(FactoryResponse):
    # The repository must load this with selectinload (the relationship is
    # lazy="raise"). The list endpoint uses FactoryResponse (no capabilities).
    capabilities: list[CapabilityResponse]
