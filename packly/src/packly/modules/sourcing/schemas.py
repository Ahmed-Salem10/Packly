"""Request and response bodies for sourcing (API contracts section 2).

Money, quantities and rates are ``Decimal`` and travel as strings with fixed
decimals; ``quote_deadline`` must carry an explicit offset (``AwareDatetime``:
a value without one is 422). Every request body forbids unknown fields
(``StrictIn``).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from packly.modules.catalog.schemas import StrictIn
from packly.modules.identity.utils.phone import normalize_phone

_CONTROL = {chr(c) for c in range(32)} - {"\n"}


def _single_line(value: str) -> str:
    if any(ch in _CONTROL or ch in "\n\x7f" for ch in value):
        raise ValueError("control characters are not allowed")
    return value


def _multi_line(value: str) -> str:
    if any(ch in _CONTROL or ch == "\x7f" for ch in value):
        raise ValueError("control characters are not allowed")
    return value


def Line(min_length: int, max_length: int):
    return Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=min_length, max_length=max_length
        ),
        AfterValidator(_single_line),
    ]


def Text(max_length: int, min_length: int = 0):
    return Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=min_length, max_length=max_length
        ),
        AfterValidator(_multi_line),
    ]


Unit = Literal["piece", "sheet", "kg", "carton"]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Dimension = Annotated[int, Field(ge=1, le=100_000)]
CancelReason = Literal[
    "requirements_changed", "no_longer_needed", "budget", "no_suitable_offers", "other"
]
RfqStatus = Literal["draft", "published", "closed", "awarded", "cancelled"]


class AttributeWrite(StrictIn):
    name: Line(1, 60)  # type: ignore[valid-type]
    value: Line(1, 200)  # type: ignore[valid-type]


class RfqItemWrite(StrictIn):
    name: Line(1, 150)  # type: ignore[valid-type]
    packaging_type_id: uuid.UUID
    product_type_id: uuid.UUID | None = None
    quantity: Quantity
    unit: Unit
    length_mm: Dimension | None = None
    width_mm: Dimension | None = None
    height_mm: Dimension | None = None
    material_id: uuid.UUID
    printing_method_id: uuid.UUID | None = None
    colors_count: int | None = Field(None, ge=0, le=12)
    finish_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    quality_requirements: Text(1000) | None = None  # type: ignore[valid-type]
    notes: Text(1000) | None = None  # type: ignore[valid-type]
    attributes: list[AttributeWrite] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _distinct(self) -> "RfqItemWrite":
        if len(set(self.finish_ids)) != len(self.finish_ids):
            raise ValueError("finish_ids must be distinct")
        names = [a.name.casefold() for a in self.attributes]
        if len(set(names)) != len(names):
            raise ValueError("attribute names must be distinct")
        return self


class AttachmentWrite(StrictIn):
    file_id: uuid.UUID
    item_position: int | None = Field(None, ge=1, le=50)


class DesignRefWrite(StrictIn):
    """The design version to price, and the attached file made from it."""

    version_id: uuid.UUID
    file_id: uuid.UUID


class RfqWrite(StrictIn):
    """The whole draft (E02 create, E04 replace). Publish fields may be
    missing in a draft; publishing requires them (FR-RFQ-07)."""

    title: Line(3, 150)  # type: ignore[valid-type]
    description: Text(4000) = ""  # type: ignore[valid-type]
    packaging_type_id: uuid.UUID | None = None
    delivery_governorate_id: uuid.UUID | None = None
    delivery_address: Line(1, 200) | None = None  # type: ignore[valid-type]
    contact_name: Line(1, 100) | None = None  # type: ignore[valid-type]
    contact_phone: str | None = Field(None, max_length=30)
    target_delivery_date: date | None = None
    quote_deadline: AwareDatetime | None = None
    items: list[RfqItemWrite] = Field(default_factory=list, max_length=50)
    attachments: list[AttachmentWrite] = Field(default_factory=list, max_length=10)
    # Missing or null keeps the links the draft has, for clients that do not
    # know them; an empty list removes them.
    designs: list[DesignRefWrite] | None = Field(None, max_length=10)

    @field_validator("contact_phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return None if v is None else normalize_phone(v)

    @model_validator(mode="after")
    def _attachments(self) -> "RfqWrite":
        files = [a.file_id for a in self.attachments]
        if len(set(files)) != len(files):
            raise ValueError("an attachment is listed twice")
        for a in self.attachments:
            if a.item_position is not None and a.item_position > len(self.items):
                raise ValueError("item_position names no item")
        refs = self.designs or []
        if len({d.version_id for d in refs}) != len(refs):
            raise ValueError("a design is listed twice")
        if not {d.file_id for d in refs} <= set(files):
            raise ValueError("a design's file is not attached")
        return self


class RfqReplace(RfqWrite):
    version: int = Field(ge=1)


class VersionWrite(StrictIn):
    version: int = Field(ge=1)


class DeadlineWrite(StrictIn):
    version: int = Field(ge=1)
    quote_deadline: AwareDatetime


class CancelWrite(StrictIn):
    version: int = Field(ge=1)
    reason: CancelReason
    note: Text(500) | None = None  # type: ignore[valid-type]


class DuplicateWrite(StrictIn):
    pass


# ───────────────────────── responses ─────────────────────────


class ValueRead(BaseModel):
    id: uuid.UUID
    code: str
    label_ar: str
    active: bool


class AttributeRead(BaseModel):
    name: str
    value: str


class RfqItemRead(BaseModel):
    id: uuid.UUID
    position: int
    name: str
    packaging_type: ValueRead
    product_type: ValueRead | None
    quantity: Decimal
    unit: str
    length_mm: int | None
    width_mm: int | None
    height_mm: int | None
    material: ValueRead
    printing_method: ValueRead | None
    colors_count: int | None
    finishes: list[ValueRead]
    quality_requirements: str | None
    notes: str | None
    attributes: list[AttributeRead]


class AttachmentRead(BaseModel):
    file_id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    scanned: bool
    item_position: int | None
    position: int


class DesignRefRead(BaseModel):
    """Which design version the request is about (buyer and factories)."""

    version_id: uuid.UUID
    file_id: uuid.UUID
    name: str
    number: int
    sha256: str
    created_at: datetime


class RfqAwardRef(BaseModel):
    order_id: uuid.UUID
    order_number: int
    factory_name: str


class RfqRead(BaseModel):
    id: uuid.UUID
    number: int
    status: RfqStatus
    effective_status: RfqStatus
    version: int
    title: str
    description: str
    packaging_type: ValueRead | None
    delivery_governorate: ValueRead | None
    delivery_address: str | None
    target_delivery_date: date | None
    quote_deadline: datetime | None
    quote_deadline_cairo: str | None
    server_time: datetime
    currency: str
    items: list[RfqItemRead]
    attachments: list[AttachmentRead]
    designs: list[DesignRefRead] = []
    published_at: datetime | None
    closed_at: datetime | None
    close_reason: str | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    cancel_note: str | None
    created_at: datetime
    updated_at: datetime
    # Step 5.3: the active award, buyer side only (never sent to factories).
    award: RfqAwardRef | None = None
    # Buyer side only: a factory reads the contact from a confirmed order.
    contact_name: str | None = None
    contact_phone: str | None = None


class RfqSummary(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    status: RfqStatus
    effective_status: RfqStatus
    item_count: int
    # Submitted quotations now, and the lowest total among those that offer
    # every item (a partial offer would look cheaper than it is).
    quotation_count: int
    lowest_total: Decimal | None
    quote_deadline: datetime | None
    quote_deadline_cairo: str | None
    created_at: datetime
    updated_at: datetime


class RfqPage(BaseModel):
    items: list[RfqSummary]
    next_cursor: str | None
    server_time: datetime


class DashboardMonth(BaseModel):
    month: str  # YYYY-MM, a Cairo calendar month
    rfqs: int
    quotations: int


class DashboardEvent(BaseModel):
    kind: Literal["rfq_published", "quotation_received", "order"]
    id: uuid.UUID  # the order for ``order``, otherwise the RFQ
    number: int
    title: str
    factory_name: str | None = None
    order_status: str | None = None
    at: datetime


class BuyerDashboard(BaseModel):
    rfqs: int
    quotations: int
    active_orders: int
    # Average time from publishing to the first quotation; none yet: null.
    first_quotation_hours: float | None
    months: list[DashboardMonth]
    activity: list[DashboardEvent]


# ───────────── Step 5.2: directory, invitations, quotations ─────────────

DeclineReason = Literal["capacity", "not_our_products", "deadline_too_short", "other"]
RevokeReason = Literal[
    "factory_unsuitable", "invited_by_mistake", "requirements_changed", "other"
]
WithdrawReason = Literal["pricing_error", "capacity", "terms_changed", "other"]
InvitationStatus = Literal["pending", "accepted", "declined", "revoked"]
PaymentTerms = Literal["advance", "deposit_balance", "on_delivery", "net_days", "other"]
DeliveryMethod = Literal["delivered", "ex_works"]
VatTreatment = Literal["vat_added", "no_vat"]
ChargeKind = Literal["tooling", "mold", "setup", "sample", "shipping", "other"]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
UnitPrice = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


class ListingWrite(StrictIn):
    listed: bool
    version: int = Field(ge=1)


class ListingRead(BaseModel):
    listed: bool
    version: int


class DirectoryCapability(BaseModel):
    packaging_type: ValueRead | None
    product_type: ValueRead | None
    materials: list[ValueRead]
    printing_methods: list[ValueRead]
    finishes: list[ValueRead]
    moq: int
    moq_unit: str
    lead_days: int
    size_min_mm: int | None
    size_max_mm: int | None
    summary: str


class DirectoryCoverage(BaseModel):
    all: bool
    governorates: list[ValueRead]


class DirectoryEntry(BaseModel):
    """Exactly the public fields of FR-DIR-03 (S-09 checks this set)."""

    organization_id: uuid.UUID
    name: str
    display_name: str
    logo_file_id: uuid.UUID | None
    governorate: ValueRead | None
    city: str | None
    description: str | None
    established_year: int | None
    workforce_band: str | None
    coverage: DirectoryCoverage
    services: list[ValueRead]
    capabilities: list[DirectoryCapability]
    verified: bool


class DirectoryFactory(DirectoryEntry):
    """One factory's page: its public entry and its gallery, in its order."""

    photos: list[uuid.UUID]


class DirectoryPage(BaseModel):
    items: list[DirectoryEntry]
    next_cursor: str | None


# ───────────────── Phase 6A.5: factory suggestions (D2, A-9.1) ─────────────────
# The factory is the directory's public entry (FR-DIR-03); per RFQ item only
# the fit and the three statuses. Never a capability id or index, an echoed
# capability value, an exclusion reason or count, ``offering`` or a legacy
# reason. The values are those of ``sourcing/matching/constants.py``.

SuggestionFit = Literal["confirmed", "possible", "below_minimum", "none"]
SuggestionProductType = Literal["confirmed", "not_stated_by_factory", "not_applicable"]
SuggestionMaterial = Literal[
    "confirmed", "not_listed_by_factory", "not_stated_by_factory"
]
SuggestionMoq = Literal["unverified", "meets_stated_minimum", "below_stated_minimum"]


class SuggestionSummary(BaseModel):
    """Counts over the RFQ's items (plan v1 3.1). ``specified_coverage``,
    ``untyped_coverage`` and ``blank_coverage`` are K1, U and B of the
    ranking (plan v2 3.2); ``covered`` is their sum."""

    rfq_items: int
    covered: int
    specified_coverage: int
    untyped_coverage: int
    blank_coverage: int
    confirmed: int
    below_minimum: int
    not_matched: int


class SuggestionItem(BaseModel):
    """One RFQ item, in RFQ position order; the statuses are null when
    ``fit`` is ``none``."""

    item_id: uuid.UUID
    fit: SuggestionFit
    product_type: SuggestionProductType | None
    material: SuggestionMaterial | None
    moq: SuggestionMoq | None


class Suggestion(BaseModel):
    factory: DirectoryEntry
    summary: SuggestionSummary
    items: list[SuggestionItem]


class SuggestionPage(BaseModel):
    """Best first (DT-31). ``rfq_version`` and ``generated_at`` identify the
    snapshot the suggestions were computed on."""

    rfq_version: int
    generated_at: datetime
    suggestions: list[Suggestion]


class InviteWrite(StrictIn):
    factory_org_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _distinct(self) -> "InviteWrite":
        if len(set(self.factory_org_ids)) != len(self.factory_org_ids):
            raise ValueError("factory_org_ids must be distinct")
        return self


class RevokeWrite(StrictIn):
    version: int = Field(ge=1)
    reason: RevokeReason
    note: Text(500) | None = None  # type: ignore[valid-type]


class DeclineWrite(StrictIn):
    version: int = Field(ge=1)
    reason: DeclineReason
    note: Text(500) | None = None  # type: ignore[valid-type]


class QuotationWithdrawWrite(StrictIn):
    version: int = Field(ge=1)
    reason: WithdrawReason
    note: Text(500) | None = None  # type: ignore[valid-type]


class FactoryRef(BaseModel):
    organization_id: uuid.UUID
    name: str
    verified: bool
    logo_file_id: uuid.UUID | None


class QuotationSummary(BaseModel):
    """What the buyer's invitation list shows: never prices."""

    id: uuid.UUID
    status: Literal["draft", "submitted", "withdrawn"]
    current_revision_no: int | None
    submitted_at: datetime | None


class BuyerInvitationRead(BaseModel):
    id: uuid.UUID
    factory: FactoryRef
    status: InvitationStatus
    effective_status: Literal["pending", "accepted", "declined", "revoked", "expired"]
    invited_at: datetime
    viewed_at: datetime | None
    responded_at: datetime | None
    decline_reason: DeclineReason | None
    decline_note: str | None
    revoke_reason: RevokeReason | None
    revoke_note: str | None
    version: int
    # Only submitted or withdrawn quotations: drafts are never shown.
    quotation: QuotationSummary | None


class InvitationSummary(BaseModel):
    id: uuid.UUID
    status: InvitationStatus
    effective_status: Literal["pending", "accepted", "declined", "expired"]
    rfq_id: uuid.UUID
    rfq_number: int
    rfq_title: str
    buyer_name: str
    quote_deadline: datetime | None
    quote_deadline_cairo: str | None
    rfq_effective_status: RfqStatus
    invited_at: datetime
    quotation_status: Literal["draft", "submitted", "withdrawn"] | None


class InvitationPage(BaseModel):
    items: list[InvitationSummary]
    next_cursor: str | None
    server_time: datetime


class LineWrite(StrictIn):
    rfq_item_id: uuid.UUID
    offered_quantity: Quantity
    unit: Unit
    unit_price: UnitPrice
    moq: Quantity | None = None
    lead_days: int = Field(ge=1, le=365)
    deviates: bool = False
    deviation_note: Text(1000, 1) | None = None  # type: ignore[valid-type]
    notes: Text(1000) | None = None  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _deviation(self) -> "LineWrite":
        if self.deviates != (self.deviation_note is not None):
            raise ValueError("deviation_note is required exactly when deviates")
        return self


class ChargeWrite(StrictIn):
    kind: ChargeKind
    description: Line(1, 200) | None = None  # type: ignore[valid-type]
    amount: Amount

    @model_validator(mode="after")
    def _description(self) -> "ChargeWrite":
        if (self.kind == "other") != (self.description is not None):
            raise ValueError("description is required exactly for other")
        return self


class QuotationFileWrite(StrictIn):
    file_id: uuid.UUID


class QuotationDraftWrite(StrictIn):
    """A whole draft revision (all prices and charges exclude VAT)."""

    version: int | None = Field(None, ge=1)
    valid_until: date
    payment_terms: PaymentTerms
    deposit_percent: (
        Annotated[Decimal, Field(ge=1, le=99, max_digits=5, decimal_places=2)] | None
    ) = None
    net_days: int | None = Field(None, ge=1, le=180)
    payment_note: Text(500, 1) | None = None  # type: ignore[valid-type]
    delivery_method: DeliveryMethod
    delivery_days: int = Field(ge=0, le=365)
    vat_treatment: VatTreatment
    tax_rate_percent: Rate
    commercial_notes: Text(2000) = ""  # type: ignore[valid-type]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "EGP"
    lines: list[LineWrite] = Field(default_factory=list, max_length=50)
    charges: list[ChargeWrite] = Field(default_factory=list, max_length=10)
    attachments: list[QuotationFileWrite] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _consistent(self) -> "QuotationDraftWrite":
        if (self.payment_terms == "deposit_balance") != (
            self.deposit_percent is not None
        ):
            raise ValueError("deposit_percent is required exactly for deposit_balance")
        if (self.payment_terms == "net_days") != (self.net_days is not None):
            raise ValueError("net_days is required exactly for net_days")
        if (self.payment_terms == "other") != (self.payment_note is not None):
            raise ValueError("payment_note is required exactly for other")
        items = [line.rfq_item_id for line in self.lines]
        if len(set(items)) != len(items):
            raise ValueError("one line per RFQ item")
        files = [a.file_id for a in self.attachments]
        if len(set(files)) != len(files):
            raise ValueError("attachments must be distinct")
        return self


class LineRead(BaseModel):
    rfq_item_id: uuid.UUID
    position: int
    name: str
    requested_quantity: Decimal
    requested_unit: str
    offered_quantity: Decimal
    unit: str
    unit_price: Decimal
    line_total: Decimal
    moq: Decimal | None
    lead_days: int
    deviates: bool
    deviation_note: str | None
    notes: str | None
    quantity_differs: bool
    unit_differs: bool


class ChargeRead(BaseModel):
    position: int
    kind: ChargeKind
    description: str | None
    amount: Decimal


class QuotationFileRead(BaseModel):
    file_id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    position: int


class RevisionRead(BaseModel):
    id: uuid.UUID
    revision_no: int
    status: Literal["draft", "submitted", "superseded"]
    is_current: bool
    offer_state: Literal["draft", "current", "superseded", "withdrawn"]
    submitted_at: datetime | None
    superseded_at: datetime | None
    valid_until: date
    expired: bool
    currency: str
    payment_terms: PaymentTerms
    deposit_percent: Decimal | None
    net_days: int | None
    payment_note: str | None
    delivery_method: DeliveryMethod
    delivery_days: int
    commercial_notes: str
    lines: list[LineRead]
    not_quoted: list[uuid.UUID]
    charges: list[ChargeRead]
    items_subtotal: Decimal
    charges_total: Decimal
    total_excluding_vat: Decimal
    vat_treatment: VatTreatment
    tax_rate_percent: Decimal
    tax_amount: Decimal
    total: Decimal
    attachments: list[QuotationFileRead]


class FactoryQuotationRead(BaseModel):
    id: uuid.UUID
    status: Literal["draft", "submitted", "withdrawn"]
    version: int
    withdraw_reason: WithdrawReason | None
    withdraw_note: str | None
    current_revision: RevisionRead | None
    draft: RevisionRead | None
    history: list[RevisionRead]
    # PD5-58: the current revision's validity ends before the deadline's
    # Cairo date (after an extension), so the factory may want to revise.
    validity_before_deadline: bool
    server_time: datetime


class FactoryInvitationRead(BaseModel):
    id: uuid.UUID
    status: InvitationStatus
    effective_status: Literal["pending", "accepted", "declined", "expired"]
    version: int
    buyer_name: str
    invited_at: datetime
    responded_at: datetime | None
    decline_reason: DeclineReason | None
    decline_note: str | None
    rfq: RfqRead
    quotation: QuotationSummary | None


# ───────────────────────── Step 5.3: buyer reads, comparison, award ─────────────────────────


class Coverage(BaseModel):
    quoted_items: int
    rfq_items: int


class BuyerQuotationSummary(BaseModel):
    """E28: one row per quotation the buyer may see (submitted or withdrawn)."""

    id: uuid.UUID
    invitation_id: uuid.UUID
    status: Literal["submitted", "withdrawn"]
    factory: FactoryRef
    current_revision_no: int | None
    submitted_at: datetime | None
    coverage: Coverage | None
    total: Decimal | None
    total_excluding_vat: Decimal | None
    valid_until: date | None
    expired: bool
    withdraw_reason: WithdrawReason | None
    awardable: bool


class BuyerQuotationRead(BaseModel):
    """E29 (PD5-41, PD5-57 b): the current revision of a submitted quotation
    and its history, every revision with its contents and ``offer_state``;
    a withdrawn quotation has no current revision. Never a draft."""

    id: uuid.UUID
    status: Literal["submitted", "withdrawn"]
    withdraw_reason: WithdrawReason | None
    factory: FactoryRef
    current_revision: RevisionRead | None
    history: list[RevisionRead]


class ComparisonItem(BaseModel):
    id: uuid.UUID
    position: int
    name: str
    quantity: Decimal
    unit: str


class ComparisonRfq(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    currency: str
    status: RfqStatus
    effective_status: RfqStatus
    version: int
    items: list[ComparisonItem]


class ComparisonCell(BaseModel):
    rfq_item_id: uuid.UUID
    not_quoted: bool
    line: LineRead | None


class ComparisonRevision(BaseModel):
    id: uuid.UUID
    revision_no: int
    submitted_at: datetime | None
    charges: list[ChargeRead]
    items_subtotal: Decimal
    charges_total: Decimal
    total_excluding_vat: Decimal
    vat_treatment: VatTreatment
    tax_rate_percent: Decimal
    tax_amount: Decimal
    total: Decimal
    payment_terms: PaymentTerms
    deposit_percent: Decimal | None
    net_days: int | None
    payment_note: str | None
    delivery_method: DeliveryMethod
    delivery_days: int
    valid_until: date
    expired: bool
    expiring_soon: bool
    estimated_days: int
    like_for_like: bool
    zero_price: bool


class ComparisonColumn(BaseModel):
    quotation_id: uuid.UUID
    status: Literal["submitted"]
    factory: FactoryRef
    revision: ComparisonRevision
    coverage: Coverage
    cells: list[ComparisonCell]
    awardable: bool
    not_awardable_reason: str | None


class Comparison(BaseModel):
    """E31 (FR-AWD-02–05): submitted quotations only, in invitation order;
    no score, ranking or recommendation."""

    rfq: ComparisonRfq
    columns: list[ComparisonColumn]
    server_time: datetime


class AwardWrite(StrictIn):
    quotation_id: uuid.UUID
    revision_id: uuid.UUID
    version: int = Field(ge=1)
    note: Text(500) | None = None  # type: ignore[valid-type]


class AwardRead(BaseModel):
    award_id: uuid.UUID
    order_id: uuid.UUID
    order_number: int
    rfq: RfqRead
