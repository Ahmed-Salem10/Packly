"""Staff controls on tenant accounts, and the factory's own subscription.

Every staff role reads; staff member and above suspend, block and record
subscriptions; only a staff owner deletes an organization permanently."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response

from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.ratelimit import admin_flood_limit
from packly.modules.accounts import service
from packly.modules.accounts.schemas import (
    AccountControls,
    FactorySubscription,
    RfqBlockUpdate,
    SubscriptionCreate,
    SuspensionUpdate,
)
from packly.modules.identity.deps import StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType
from packly.modules.sourcing.deps import Db, FactoryViewer

admin_router = APIRouter(
    prefix="/v1/admin/organizations/{org_id}", tags=["Admin - Accounts"]
)
router = APIRouter(prefix="/v1/organizations/{org_id}", tags=["Subscription"])

StaffReader = Annotated[StaffContext, Depends(StaffAccess(MembershipType.viewer))]
StaffMember = Annotated[StaffContext, Depends(StaffAccess(MembershipType.member))]
StaffOwner = Annotated[StaffContext, Depends(StaffAccess(MembershipType.owner))]

Responses = dict[int | str, dict[str, Any]]
_READ: Responses = {
    401: {"description": "unauthorized"},
    403: {"description": "forbidden: not staff, or staff role too low"},
    404: {"description": "not_found: no such tenant organization"},
    503: {"description": "service_unavailable"},
}
_WRITE: Responses = {
    **_READ,
    422: {"description": "validation_error"},
    429: {"description": "rate_limited, with Retry-After"},
}


async def _commit(db: Db, work) -> Any:
    try:
        result = await work
        await db.commit()
    except Exception as exc:
        await db.rollback()
        if is_db_unavailable(exc):
            raise service_unavailable() from None
        raise
    return result


async def _controls(db: Db, org_id: uuid.UUID, response: Response) -> AccountControls:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await service.controls(db, org_id)
    except Exception as exc:
        if is_db_unavailable(exc):
            raise service_unavailable() from None
        raise


@admin_router.get("/controls", response_model=AccountControls, responses=_READ)
async def get_controls(
    org_id: uuid.UUID, response: Response, staff: StaffReader, db: Db
) -> AccountControls:
    """Suspension, RFQ block and subscription of one tenant organization."""
    return await _controls(db, org_id, response)


@admin_router.put(
    "/suspension",
    response_model=AccountControls,
    dependencies=[Depends(admin_flood_limit)],
    responses=_WRITE,
)
async def set_suspension(
    org_id: uuid.UUID,
    data: SuspensionUpdate,
    response: Response,
    staff: StaffMember,
    db: Db,
) -> AccountControls:
    """Suspend with a reason, or lift. Nothing is deleted."""
    await _commit(db, service.set_suspension(db, staff.user_id, org_id, data.reason))
    return await _controls(db, org_id, response)


@admin_router.put(
    "/rfq-block",
    response_model=AccountControls,
    dependencies=[Depends(admin_flood_limit)],
    responses={**_WRITE, 409: {"description": "factory_required"}},
)
async def set_rfq_block(
    org_id: uuid.UUID,
    data: RfqBlockUpdate,
    response: Response,
    staff: StaffMember,
    db: Db,
) -> AccountControls:
    """Stop, or allow again, new RFQs reaching a factory."""
    await _commit(db, service.set_rfq_block(db, staff.user_id, org_id, data.reason))
    return await _controls(db, org_id, response)


@admin_router.post(
    "/subscriptions",
    response_model=AccountControls,
    status_code=201,
    dependencies=[Depends(admin_flood_limit)],
    responses={
        **_WRITE,
        409: {"description": "factory_required / subscription_changed"},
    },
)
async def activate_subscription(
    org_id: uuid.UUID,
    data: SubscriptionCreate,
    response: Response,
    staff: StaffMember,
    db: Db,
) -> AccountControls:
    """Record a paid or free period; payment itself happens outside Packly."""
    await _commit(db, service.activate(db, staff.user_id, org_id, data))
    return await _controls(db, org_id, response)


@admin_router.post(
    "/subscriptions/{subscription_id}/cancel",
    response_model=AccountControls,
    dependencies=[Depends(admin_flood_limit)],
    responses={**_WRITE, 409: {"description": "subscription_not_last"}},
)
async def cancel_subscription(
    org_id: uuid.UUID,
    subscription_id: uuid.UUID,
    response: Response,
    staff: StaffMember,
    db: Db,
) -> AccountControls:
    """Undo the last period (recorded by mistake)."""
    await _commit(db, service.cancel(db, staff.user_id, org_id, subscription_id))
    return await _controls(db, org_id, response)


@admin_router.delete(
    "",
    status_code=204,
    dependencies=[Depends(admin_flood_limit)],
    responses={**_WRITE, 409: {"description": "organization_in_use, with blockers"}},
)
async def delete_organization(
    org_id: uuid.UUID, staff: StaffOwner, db: Db, test_account: bool = False
) -> None:
    """Permanent. Refused when the organization has anything to keep.
    ``test_account=true`` also deletes its files, and its members' accounts
    when they belong to no other organization."""
    await _commit(
        db,
        service.delete_organization(
            db, staff.user_id, org_id, test_account=test_account
        ),
    )


@router.get(
    "/subscription",
    response_model=FactorySubscription,
    responses={
        401: {"description": "unauthorized"},
        403: {"description": "organization_suspended"},
        404: {"description": "not_found: not a member, or not a factory"},
        503: {"description": "service_unavailable"},
    },
)
async def get_subscription(
    ctx: FactoryViewer, response: Response, db: Db
) -> FactorySubscription:
    """The factory's subscription, for all its members."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return await service.factory_view(db, ctx.org_id)
    except Exception as exc:
        if is_db_unavailable(exc):
            raise service_unavailable() from None
        raise
