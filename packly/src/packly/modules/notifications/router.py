"""Notification inbox and email preferences API (Phase 3, Step 3.5).

Every route acts on the caller's own notifications only; a notification id
that is unknown, someone else's, or about an organization the caller left
answers the same 404.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError
from packly.core.pagination import decode_cursor, encode_cursor
from packly.modules.identity.deps import CurrentPrincipal
from packly.modules.notifications import service

router = APIRouter(prefix="/v1/me", tags=["Notifications"])
Db = Annotated[AsyncSession, Depends(get_db)]

Responses = dict[int | str, dict[str, Any]]
_401: Responses = {401: {"description": "unauthorized"}}
_503: Responses = {503: {"description": "service_unavailable"}}


class NotificationOrganization(BaseModel):
    id: uuid.UUID
    name: str


class NotificationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    kind: str
    created_at: datetime
    read_at: datetime | None
    organization: NotificationOrganization | None
    invitation_id: uuid.UUID | None = None
    # Phase 5 (additive): the sourcing and order kinds link to these.
    rfq_id: uuid.UUID | None = None
    quotation_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None


class NotificationPage(BaseModel):
    items: list[NotificationRead]
    next_cursor: str | None
    unread_count: int


class UnreadCount(BaseModel):
    unread_count: int


class EmailPreference(BaseModel):
    category: Literal[
        "invitations", "security", "verification", "sourcing", "orders", "account"
    ]
    email_enabled: bool
    editable: bool


class EmailPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Literal["invitations", "sourcing"]
    email_enabled: bool


def _read(view: service.NotificationView) -> NotificationRead:
    invitation = view.data.get("invitation_id")
    return NotificationRead(
        id=view.id,
        kind=view.kind,
        created_at=view.created_at,
        read_at=view.read_at,
        organization=(
            NotificationOrganization(
                id=view.organization_id, name=view.organization_name
            )
            if view.organization_id and view.organization_name
            else None
        ),
        invitation_id=uuid.UUID(invitation) if invitation else None,
        rfq_id=_ref(view.data, "rfq_id"),
        quotation_id=_ref(view.data, "quotation_id"),
        order_id=_ref(view.data, "order_id"),
    )


def _ref(data: dict, key: str) -> uuid.UUID | None:
    value = data.get(key)
    return uuid.UUID(value) if value else None


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


async def _guard(call):
    try:
        return await call
    except Exception as exc:
        if is_db_unavailable(exc):
            raise service_unavailable() from None
        raise


@router.get(
    "/notifications",
    response_model=NotificationPage,
    responses={**_401, 400: {"description": "invalid_cursor"}, **_503},
)
async def list_notifications(
    response: Response,
    principal: CurrentPrincipal,
    db: Db,
    after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    unread: bool = False,
) -> NotificationPage:
    cursor = decode_cursor(after) if after else None
    views = await _guard(
        service.list_page(
            db, principal.user_id, after=cursor, limit=limit + 1, unread_only=unread
        )
    )
    count = await _guard(service.unread_count(db, principal.user_id))
    items = views[:limit]
    _no_store(response)
    return NotificationPage(
        items=[_read(v) for v in items],
        next_cursor=encode_cursor(items[-1]) if len(views) > limit else None,
        unread_count=count,
    )


@router.get(
    "/notifications/unread-count",
    response_model=UnreadCount,
    responses={**_401, **_503},
)
async def get_unread_count(
    response: Response, principal: CurrentPrincipal, db: Db
) -> UnreadCount:
    _no_store(response)
    return UnreadCount(
        unread_count=await _guard(service.unread_count(db, principal.user_id))
    )


@router.post(
    "/notifications/{notification_id}/read",
    status_code=204,
    responses={**_401, 404: {"description": "notification_not_found"}, **_503},
)
async def read_notification(
    notification_id: uuid.UUID, principal: CurrentPrincipal, db: Db
) -> Response:
    found = await _guard(service.mark_read(db, principal.user_id, notification_id))
    if not found:
        await db.rollback()
        raise AppError("notification_not_found", "Notification not found.", status=404)
    await db.commit()
    return Response(status_code=204)


@router.post("/notifications/read-all", status_code=204, responses={**_401, **_503})
async def read_all(principal: CurrentPrincipal, db: Db) -> Response:
    await _guard(service.mark_all_read(db, principal.user_id))
    await db.commit()
    return Response(status_code=204)


@router.get(
    "/notification-preferences",
    response_model=list[EmailPreference],
    responses={**_401, **_503},
)
async def get_preferences(
    response: Response, principal: CurrentPrincipal, db: Db
) -> list[EmailPreference]:
    values = await _guard(service.preferences(db, principal.user_id))
    _no_store(response)
    return [
        EmailPreference(category=c, email_enabled=v, editable=service.CATEGORIES[c])  # type: ignore[arg-type]
        for c, v in values.items()
    ]


@router.put(
    "/notification-preferences",
    response_model=list[EmailPreference],
    responses={**_401, 422: {"description": "validation_error"}, **_503},
)
async def put_preference(
    body: EmailPreferenceUpdate, response: Response, principal: CurrentPrincipal, db: Db
) -> list[EmailPreference]:
    await _guard(
        service.set_preference(db, principal.user_id, body.category, body.email_enabled)
    )
    await db.commit()
    return await get_preferences(response, principal, db)
