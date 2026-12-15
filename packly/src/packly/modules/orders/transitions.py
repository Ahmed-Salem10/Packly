"""Order transitions O2–O8 and the completion request O10 (Phase 5, Step 5.4;
workflows section 6, architecture sections 4.2 and 8).

One transaction per action, committed by the router. Locks for O2–O8: RFQ
(``FOR UPDATE``) → award (``FOR UPDATE``) → order (``FOR UPDATE``), the
suffix of the global lock order; the IDs come from an unlocked read of the
order and everything is re-read under the locks. O10 changes no RFQ or award
and locks only the order. Then the database clock is read.

Checks, in order: the caller's side and role (routers and ``_authorise``),
the order's state (409 ``order_state``), the version (409
``version_mismatch``), then reasons and notes (422 ``reason_required``). The
database triggers refuse any illegal status move and any change of agreed
values on their own (INV-15, INV-17).

This module never imports ``sourcing`` (architecture 3.1). The RFQ and award
rows are locked by table name; what happens to them is the sourcing
module's business, run through ``TRANSITION_HOOKS`` in the same transaction:
at confirmation it tells the other factories they were not selected
(PD5-52); at an end before completion it ends the award and returns the RFQ
to ``closed`` (R10).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, Forbidden
from packly.modules.identity.models import MembershipType
from packly.modules.orders import notify, service
from packly.modules.orders.models import Order, OrderEvent
from packly.modules.orders.schemas import OrderAction, OrderTransition

DECLINE_REASONS = frozenset({"capacity", "price_or_terms", "specification", "other"})
CANCEL_REASONS = frozenset(
    {
        "buyer_changed_plans",
        "factory_unable",
        "payment_not_received",
        "delivery_delayed",
        "terms_dispute",
        "duplicate",
        "other",
    }
)


@dataclass(frozen=True)
class Actor:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: MembershipType


@dataclass(frozen=True)
class Change:
    """What a transition did, for the hooks: ``to_status`` is the new status
    (unchanged for a completion request), ``ended_from`` is set when the
    order ended before completion."""

    order: Order
    action: OrderAction
    from_status: str
    to_status: str
    ended_from: str | None
    actor: Actor
    now: datetime


TransitionHook = Callable[[AsyncSession, Change], Awaitable[None]]
TRANSITION_HOOKS: list[TransitionHook] = []


def order_state(status: str) -> AppError:
    return AppError(
        "order_state",
        "This order cannot do that in its current state; reload.",
        409,
        details={"status": status},
    )


def version_mismatch() -> AppError:
    return AppError(
        "version_mismatch", "This order was changed; reload and retry.", 409
    )


def owner_required() -> AppError:
    return AppError("owner_required", "Only an owner can do this.", 403)


def reason_required() -> AppError:
    return AppError(
        "reason_required", "A reason (and a note where required) is required.", 422
    )


def completion_already_requested() -> AppError:
    return AppError(
        "completion_already_requested",
        "Completion of this order was already requested.",
        409,
    )


def no_reason_expected() -> AppError:
    return AppError(
        "validation_error",
        "This action takes no reason or note.",
        422,
        details=[{"loc": ["body", "reason"], "msg": "not allowed for this action"}],
    )


# Who may do what (workflows section 7). The router admits only the side
# that has the action ("—" in the matrix is 404); here the role decides.
SIDES: dict[OrderAction, frozenset[str]] = {
    "confirm": frozenset({"factory"}),
    "decline": frozenset({"factory"}),
    "start": frozenset({"factory"}),
    "request_completion": frozenset({"factory"}),
    "complete": frozenset({"buyer"}),
    "cancel": frozenset({"buyer", "factory"}),
}
OWNER_ONLY: frozenset[OrderAction] = frozenset(
    {"confirm", "decline", "complete", "cancel"}
)
# The states each action starts from, by side.
FROM: dict[tuple[OrderAction, str], frozenset[str]] = {
    ("confirm", "factory"): frozenset({"pending_confirmation"}),
    ("decline", "factory"): frozenset({"pending_confirmation"}),
    ("start", "factory"): frozenset({"confirmed"}),
    ("request_completion", "factory"): frozenset({"confirmed", "in_progress"}),
    ("complete", "buyer"): frozenset({"confirmed", "in_progress"}),
    ("cancel", "buyer"): frozenset(
        {"pending_confirmation", "confirmed", "in_progress"}
    ),
    ("cancel", "factory"): frozenset({"confirmed", "in_progress"}),
}


def _authorise(action: OrderAction, role: MembershipType) -> None:
    if role == MembershipType.viewer:
        raise Forbidden("Insufficient role")
    if action in OWNER_ONLY and role != MembershipType.owner:
        raise owner_required()


def allowed(order: Order, side: str, role: MembershipType) -> list[OrderAction]:
    """The actions this caller may perform now (``actions`` on E34, E35)."""
    if role == MembershipType.viewer:
        return []
    result: list[OrderAction] = []
    for action in (
        "confirm",
        "decline",
        "start",
        "request_completion",
        "complete",
        "cancel",
    ):
        if side not in SIDES[action]:  # type: ignore[index]
            continue
        if action in OWNER_ONLY and role != MembershipType.owner:
            continue
        if order.status not in FROM[(action, side)]:  # type: ignore[index]
            continue
        if action == "request_completion" and order.completion_requested_at:
            continue
        result.append(action)  # type: ignore[arg-type]
    return result


def _clean_note(note: str | None) -> str | None:
    return note or None  # a blank note (after stripping) is no note


def _check_body(action: OrderAction, order: Order, data: OrderTransition) -> None:
    note = _clean_note(data.note)
    if action == "decline":
        if data.reason not in DECLINE_REASONS or (data.reason == "other" and not note):
            raise reason_required()
    elif action == "cancel":
        after_confirmation = order.status in ("confirmed", "in_progress")
        if data.reason not in CANCEL_REASONS:
            raise reason_required()
        if (data.reason == "other" or after_confirmation) and not note:
            raise reason_required()
    elif action == "request_completion":
        if data.reason is not None:
            raise no_reason_expected()
    elif data.reason is not None or note is not None:
        raise no_reason_expected()


async def _lock(db: AsyncSession, order_id: uuid.UUID, *, parents: bool) -> Order:
    found = await db.scalar(select(Order).where(Order.id == order_id))
    if found is None:
        raise service.order_not_found()
    if parents:
        await db.execute(
            text("SELECT id FROM rfqs WHERE id = :i FOR UPDATE"), {"i": found.rfq_id}
        )
        await db.execute(
            text("SELECT id FROM rfq_awards WHERE id = :i FOR UPDATE"),
            {"i": found.award_id},
        )
    order = await db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert order is not None
    return order


async def _next_seq(db: AsyncSession, order_id: uuid.UUID) -> int:
    last = await db.scalar(
        select(func.max(OrderEvent.seq)).where(OrderEvent.order_id == order_id)
    )
    return int(last or 0) + 1


async def transition(
    db: AsyncSession,
    actor: Actor,
    order_id: uuid.UUID,
    action: OrderAction,
    data: OrderTransition,
) -> Order:
    # 404 first: the order must name the caller's organization.
    found = await service.get_for_party(db, actor.org_id, order_id)
    side = service._role(found, actor.org_id)
    if side not in SIDES[action]:
        raise service.order_not_found()
    _authorise(action, actor.role)
    order = await _lock(db, order_id, parents=action != "request_completion")
    now = await service.db_clock(db)

    if order.status not in FROM[(action, side)]:
        raise order_state(order.status)
    if action == "request_completion" and order.completion_requested_at is not None:
        raise completion_already_requested()
    if data.version != order.version:
        raise version_mismatch()
    _check_body(action, order, data)

    from_status = order.status
    note = _clean_note(data.note)
    ended_from: str | None = None
    kind = "transition"
    if action == "confirm":
        order.status = "confirmed"
        order.confirmed_at = now
    elif action == "start":
        order.status = "in_progress"
        order.started_at = now
    elif action == "complete":
        order.status = "completed"
        order.completed_at = now
    elif action == "request_completion":
        kind = "completion_requested"
        order.completion_requested_at = now
        order.completion_requested_by = actor.user_id
    else:  # decline, cancel
        ended_from = from_status
        order.status = "declined" if action == "decline" else "cancelled"
        order.ended_at = now
        order.ended_from = from_status
        order.end_reason = data.reason
        order.end_note = note
        order.ended_by = actor.user_id
    order.version += 1
    db.add(
        OrderEvent(
            order_id=order.id,
            seq=await _next_seq(db, order.id),
            kind=kind,
            from_status=from_status,
            to_status=order.status,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            reason=data.reason if ended_from else None,
            note=note if (ended_from or kind == "completion_requested") else None,
            occurred_at=now,
        )
    )
    await db.flush()

    audit_action = {
        "confirm": "order.confirmed",
        "decline": "order.declined",
        "start": "order.started",
        "complete": "order.completed",
        "cancel": "order.cancelled",
        "request_completion": "order.completion_requested",
    }[action]
    metadata: dict[str, object] = {}
    if action == "decline":
        metadata = {"reason": data.reason}
    elif action == "cancel":
        metadata = {"reason": data.reason, "from": from_status}
    audit.record(
        db,
        action=audit_action,  # type: ignore[arg-type]
        target_type="order",
        target_id=order.id,
        actor_user_id=actor.user_id,
        organization_id=actor.org_id,
        metadata=metadata,
    )
    change = Change(
        order=order,
        action=action,
        from_status=from_status,
        to_status=order.status,
        ended_from=ended_from,
        actor=actor,
        now=now,
    )
    for hook in TRANSITION_HOOKS:
        await hook(db, change)
    await notify.transition(db, order, audit_action, side)
    return order
