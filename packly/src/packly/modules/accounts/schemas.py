import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    model_validator,
)

Period = Literal["month", "quarter", "year"]
SubscriptionState = Literal["none", "active", "ending", "ended"]
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
Note = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SuspensionUpdate(_Strict):
    """The reason is shown to the organization's members."""

    suspended: StrictBool
    reason: Reason | None = None

    @model_validator(mode="after")
    def _reason_with_suspension(self):
        if self.suspended != (self.reason is not None):
            raise ValueError("a reason is required to suspend, and only then")
        return self


class RfqBlockUpdate(_Strict):
    """The reason is shown to the factory's members."""

    blocked: StrictBool
    reason: Reason | None = None

    @model_validator(mode="after")
    def _reason_with_block(self):
        if self.blocked != (self.reason is not None):
            raise ValueError("a reason is required to block, and only then")
        return self


class SubscriptionCreate(_Strict):
    period: Period
    amount_egp: Annotated[StrictInt, Field(ge=0, le=1_000_000)]
    note: Note | None = None
    # The end the staff user saw (null: none). A different current value is
    # refused, so a repeated click cannot add a second period.
    current_ends_at: AwareDatetime | None


class SubscriptionRead(BaseModel):
    """A period as the factory sees it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    period: Period
    amount_egp: int
    starts_at: datetime
    ends_at: datetime


class AdminSubscriptionRead(SubscriptionRead):
    note: str | None
    created_at: datetime
    cancelled_at: datetime | None


class FactorySubscription(BaseModel):
    """What the factory's members see: the subscription and a staff block."""

    state: SubscriptionState
    ends_at: datetime | None
    receives_rfqs: bool
    rfq_blocked: bool
    rfq_block_reason: str | None
    periods: list[SubscriptionRead]


class AccountControls(BaseModel):
    """Staff view of one tenant's controls."""

    suspended_at: datetime | None
    suspension_reason: str | None
    rfq_blocked_at: datetime | None
    rfq_block_reason: str | None
    subscription_state: SubscriptionState
    subscription_ends_at: datetime | None
    subscriptions: list[AdminSubscriptionRead]
    # Why the account cannot be deleted permanently; empty when it can.
    delete_blockers: list[
        Literal["rfqs", "invitations", "files", "verification", "payments"]
    ]
