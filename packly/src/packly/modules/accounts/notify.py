"""Notices to an organization's owners and members: in-app and by email.

A suspended organization's members still get theirs. No reason, note or
amount is sent, only what happened and, for a subscription, its end date."""

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import MembershipType
from packly.modules.notifications.service import notify
from packly.modules.sourcing import clock
from packly.modules.verification.notify import _members

ROLES = (MembershipType.owner, MembershipType.member)


async def to_members(
    db: AsyncSession, org_id: uuid.UUID, event: str, ends_at: datetime | None = None
) -> None:
    ends_on = (await clock.cairo_date(db, ends_at)).isoformat() if ends_at else ""
    for user_id in await _members(db, org_id, ROLES):
        await notify(
            db,
            user_id=user_id,
            kind=f"account.{event}",
            organization_id=org_id,
            email_context={"event": event, "ends_on": ends_on},
        )
