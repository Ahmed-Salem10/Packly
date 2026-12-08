"""Business events that notify users (Phase 3, Step 3.5).

Called by the identity services inside their own transaction, after the
audit record and before the commit: the notification and its email exist
only if the business change commits.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Organizations, Users
from packly.modules.notifications.service import notify


async def _org_name(session: AsyncSession, org_id: uuid.UUID) -> str:
    return (
        await session.scalar(
            select(Organizations.name).where(Organizations.id == org_id)
        )
    ) or ""


async def on_invitation_created(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    invitation_id: uuid.UUID,
    email: str,
    role: str,
) -> None:
    """Notify the invitee if a verified account owns the address. Invitations
    to addresses without an account are found in-app after registration
    (Step 2.6); no email is sent to addresses we hold no account for."""
    user_id = await session.scalar(
        select(Users.id).where(
            func.lower(Users.email) == email.lower(),
            Users.email_verified_at.is_not(None),
        )
    )
    if user_id is None:
        return
    # The invitee is not a member yet: the notification names no
    # organization (visibility rule) and carries the invitation id only.
    await notify(
        session,
        user_id=user_id,
        kind="invitation.received",
        data={"invitation_id": str(invitation_id)},
        email_context={
            "organization_name": await _org_name(session, org_id),
            "role": role,
        },
    )


async def on_ownership_transferred(
    session: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    await notify(
        session,
        user_id=user_id,
        kind="ownership.received",
        organization_id=org_id,
        email_context={"organization_name": await _org_name(session, org_id)},
    )
