"""Order responses (API contracts section 2, ``OrderRead``; E34, E35).

Money travels as strings with fixed decimals (``Decimal``). Names are
prefixed ``Order…`` so they never collide with the sourcing schemas in the
OpenAPI document. ``actions`` lists the transitions the caller may perform
now (Step 5.4); ``OrderTransition`` is the body of every transition (E36–E40,
E43).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

OrderStatus = Literal[
    "pending_confirmation",
    "confirmed",
    "in_progress",
    "completed",
    "cancelled",
    "declined",
]

OrderAction = Literal[
    "confirm", "decline", "start", "complete", "cancel", "request_completion"
]
# Decline reasons (O3) and cancellation reasons (O4, O7, O8); the database
# CHECK ``end_reason_known`` holds the same lists.
OrderDeclineReason = Literal["capacity", "price_or_terms", "specification", "other"]
OrderCancelReason = Literal[
    "buyer_changed_plans",
    "factory_unable",
    "payment_not_received",
    "delivery_delayed",
    "terms_dispute",
    "duplicate",
    "other",
]
_CONTROL = {chr(c) for c in range(32)} - {"\n"}


def _multi_line(value: str) -> str:
    if any(ch in _CONTROL or ch == "\x7f" for ch in value):
        raise ValueError("control characters are not allowed")
    return value


OrderNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=1000),
    AfterValidator(_multi_line),
]


class OrderTransition(BaseModel):
    """The body of every order transition. ``reason`` is required for a
    decline (a decline reason) and a cancellation (a cancellation reason);
    ``note`` is required for ``other`` and for every cancellation after
    confirmation, optional for a completion request, and refused elsewhere
    (workflows section 6). Unknown fields are refused (422)."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    reason: OrderDeclineReason | OrderCancelReason | None = None
    note: OrderNote | None = None


class OrderItemRead(BaseModel):
    position: int
    rfq_item_id: uuid.UUID
    name: str
    packaging_type_label: str
    product_type_label: str | None
    material_label: str
    printing_method_label: str | None
    finish_labels: list[str]
    length_mm: int | None
    width_mm: int | None
    height_mm: int | None
    colors_count: int | None
    quality_requirements: str | None
    item_notes: str | None
    attributes: list[dict[str, str]]
    requested_quantity: Decimal
    requested_unit: str
    offered_quantity: Decimal
    offered_unit: str
    unit_price: Decimal
    line_total: Decimal
    moq: Decimal | None
    lead_days: int
    deviates: bool
    deviation_note: str | None
    line_notes: str | None


class OrderExcludedItemRead(BaseModel):
    rfq_item_id: uuid.UUID
    position: int
    name: str
    quantity: Decimal
    unit: str


class OrderChargeRead(BaseModel):
    position: int
    kind: str
    description: str | None
    amount: Decimal


class OrderDocumentRead(BaseModel):
    file_id: uuid.UUID
    source: Literal["rfq", "quotation"]
    filename: str
    content_type: str
    size_bytes: int
    position: int


class OrderEventRead(BaseModel):
    seq: int
    kind: Literal["transition", "completion_requested"]
    from_status: OrderStatus | None
    to_status: OrderStatus
    at: datetime
    actor_name: str | None
    actor_side: Literal["buyer", "factory"] | None
    reason: str | None
    note: str | None


class OrderView(BaseModel):
    """The order as both parties agreed it (E35 and staff E47 share it)."""

    id: uuid.UUID
    number: int
    status: OrderStatus
    version: int
    rfq_id: uuid.UUID | None  # the buyer's own RFQ; never shown to the factory
    rfq_number: int
    rfq_title: str
    buyer_name: str
    factory_name: str
    currency: str
    items: list[OrderItemRead]
    excluded_items: list[OrderExcludedItemRead]
    charges: list[OrderChargeRead]
    items_subtotal: Decimal
    charges_total: Decimal
    total_excluding_vat: Decimal
    vat_treatment: Literal["vat_added", "no_vat"]
    tax_rate_percent: Decimal
    tax_amount: Decimal
    total: Decimal
    payment_terms: Literal[
        "advance", "deposit_balance", "on_delivery", "net_days", "other"
    ]
    deposit_percent: Decimal | None
    net_days: int | None
    payment_note: str | None
    delivery_method: Literal["delivered", "ex_works"]
    delivery_days: int
    delivery_governorate_label: str
    delivery_address: str | None
    target_delivery_date: date
    valid_until: date
    commercial_notes: str
    rfq_item_count: int
    documents: list[OrderDocumentRead]
    events: list[OrderEventRead]
    created_at: datetime
    confirmed_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    completion_requested_at: datetime | None
    ended_at: datetime | None
    ended_from: str | None
    end_reason: str | None
    end_note: str | None
    snapshot_sha256: str
    server_time: datetime


class BuyerContact(BaseModel):
    name: str | None
    phone: str | None


class OrderRead(OrderView):
    """E35: the order for one of its parties, with the caller's side and the
    transitions the caller may perform now (Step 5.4)."""

    role: Literal["buyer", "factory"]
    actions: list[OrderAction]
    # For the buyer only: whose logo to show, as it is now (not a term).
    factory_org_id: uuid.UUID | None
    factory_logo_file_id: uuid.UUID | None
    # Who the factory talks to: from its confirmation on, not before.
    buyer_contact: BuyerContact | None = None


class StaffOrderRead(OrderView):
    """E47 (Step 5.5, PD5-14): the order for staff support, read-only: no
    side and no actions; ``rfq_id`` is the RFQ the order came from."""


class OrderSummary(BaseModel):
    id: uuid.UUID
    number: int
    status: OrderStatus
    role: Literal["buyer", "factory"]
    rfq_number: int
    rfq_title: str
    counterparty_name: str
    currency: str
    total: Decimal
    item_count: int
    excluded_count: int
    created_at: datetime
    actions: list[OrderAction]
    # For the buyer only: whose logo to show, as it is now (not a term).
    factory_org_id: uuid.UUID | None
    factory_logo_file_id: uuid.UUID | None


class OrderPage(BaseModel):
    items: list[OrderSummary]
    next_cursor: str | None


# ───────────────────────── messages ─────────────────────────


class OrderMessageCreate(BaseModel):
    """A text, a file of the sender's organization (uploaded first, purpose
    ``general``), or both."""

    model_config = ConfigDict(extra="forbid")

    body: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=2000),
        AfterValidator(_multi_line),
    ] = ""
    file_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _something(self) -> "OrderMessageCreate":
        if not self.body and self.file_id is None:
            raise ValueError("a message needs a text or a file")
        return self


class OrderMessageFile(BaseModel):
    file_id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int


class OrderMessageRead(BaseModel):
    seq: int
    side: Literal["buyer", "factory"]
    sender_name: str | None
    body: str | None
    file: OrderMessageFile | None
    sent_at: datetime


class OrderMessagePage(BaseModel):
    """Oldest first. ``read_by_other``: the last ``seq`` anyone on the other
    side has read."""

    state: Literal["not_started", "open", "closed"]
    can_send: bool
    read_by_other: int
    has_older: bool
    items: list[OrderMessageRead]


class OrderMessagesSeen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=0, le=2**31 - 1)


class OrderUnread(BaseModel):
    order_id: uuid.UUID
    count: int


class OrderUnreadRead(BaseModel):
    total: int
    orders: list[OrderUnread]
