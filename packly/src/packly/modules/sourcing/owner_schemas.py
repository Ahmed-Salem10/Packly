"""Responses of the Packly owner's pages (``owner_router``)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from packly.modules.orders.schemas import OrderStatus, StaffOrderRead

OwnerPeriod = Literal["today", "week", "month", "all"]


class OwnerFunnel(BaseModel):
    """Of the requests sent in the period, how many got this far."""

    sent: int
    quoted: int
    ordered: int
    confirmed: int
    completed: int


class OwnerAttentionOrder(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    buyer_name: str
    factory_name: str
    waiting_for: Literal["confirmation", "completion"]
    since: datetime


class OwnerAttentionRfq(BaseModel):
    buyer_org_id: uuid.UUID
    number: int
    title: str
    buyer_name: str
    since: datetime


class OwnerOverview(BaseModel):
    """``order_value``: what buyers and factories agreed on, without the
    declined and cancelled orders. It is not Packly's income."""

    period: OwnerPeriod
    order_value: Decimal
    orders: int
    orders_completed: int
    orders_ended: int
    new_buyers: int
    new_factories: int
    funnel: OwnerFunnel
    waiting_orders: list[OwnerAttentionOrder]
    waiting_rfqs: list[OwnerAttentionRfq]
    server_time: datetime


class OwnerOrderRow(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    buyer_org_id: uuid.UUID
    buyer_name: str
    factory_org_id: uuid.UUID
    factory_name: str
    total: Decimal
    status: OrderStatus
    created_at: datetime


class OwnerOrderPage(BaseModel):
    items: list[OwnerOrderRow]
    next_cursor: str | None


class OwnerOrderPath(BaseModel):
    rfq_published_at: datetime | None
    factories_invited: int
    invited_at: datetime | None
    quotations: int
    lowest_total: Decimal | None
    highest_total: Decimal | None
    last_quotation_at: datetime | None
    chosen_at: datetime
    messages: int


class OwnerOrderRead(BaseModel):
    order: StaffOrderRead
    buyer_org_id: uuid.UUID
    factory_org_id: uuid.UUID
    path: OwnerOrderPath


class OwnerStatusCount(BaseModel):
    status: str
    count: int


class OwnerRfq(BaseModel):
    """A draft is listed by these fields only; its contents are not shown."""

    id: uuid.UUID
    number: int
    title: str
    status: Literal["draft", "published", "closed", "awarded", "cancelled"]
    created_at: datetime
    published_at: datetime | None
    invited: int
    quotations: int


class OwnerInvitation(BaseModel):
    """``total`` is null until the quotation was submitted."""

    id: uuid.UUID
    rfq_id: uuid.UUID
    rfq_number: int
    rfq_title: str
    buyer_name: str
    status: str
    invited_at: datetime
    quotation_status: str | None
    total: Decimal | None


class OwnerDesign(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    updated_at: datetime


class OwnerFile(BaseModel):
    id: uuid.UUID
    filename: str
    purpose: str
    size_bytes: int
    created_at: datetime


class OwnerActivity(BaseModel):
    """Each list holds the newest ``limit`` rows; the counts are of all."""

    limit: int
    order_count: int
    order_value: Decimal
    orders: list[OwnerOrderRow]
    rfq_counts: list[OwnerStatusCount]
    rfqs: list[OwnerRfq]
    invitation_count: int
    invitations: list[OwnerInvitation]
    design_count: int
    designs: list[OwnerDesign]
    has_brand_kit: bool
    file_count: int
    file_bytes: int
    files: list[OwnerFile]
