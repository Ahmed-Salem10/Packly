"""Conflict of interest (PD-10, PD-25, TD-16).

A staff user is in conflict with an organization when they are a member of
it now or were one before. Former membership is proven by the append-only
audit trail: an event in that organization that only a member can cause
(``actor_user_id``), or a membership event about the user
(``target_user_id``). Staff-side actions on the organization
(``admin.*``, ``organization.verification_changed``, verification
decisions) are deliberately not evidence.

Limitation: memberships that ended before the audit trail existed (before
Phase 2, Step 2.3) leave no trace and cannot be detected.

Callers run the check after taking the organization lock, inside the
transaction of the action it protects, so a membership created concurrently
is either committed (and seen) or blocked by the lock.
"""

import uuid

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.audit import AuditEvents
from packly.core.errors import AppError
from packly.modules.identity.models import Memberships

# Only a member of the organization can be the actor of these.
MEMBER_ACTIONS: tuple[str, ...] = (
    "organization.created",
    "organization.updated",
    "invitation.created",
    "invitation.revoked",
    "invitation.accepted",
    "membership.role_changed",
    "membership.removed",
    "membership.left",
    "ownership.transferred",
    "file.uploaded",
    "file.deleted",
    # Phase 4, Step 4.4: only the factory owner submits, withdraws or adds
    # documents (the system withdrawal has no actor).
    "verification.submitted",
    "verification.withdrawn",
    "verification.documents_added",
)
# These name the member they are about.
MEMBERSHIP_SUBJECT_ACTIONS: tuple[str, ...] = (
    "invitation.accepted",
    "membership.role_changed",
    "membership.removed",
    "membership.left",
    "ownership.transferred",
)


async def has_conflict(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID
) -> bool:
    current = exists().where(
        Memberships.user_id == user_id,
        Memberships.organization_id == organization_id,
    )
    former = exists().where(
        AuditEvents.organization_id == organization_id,
        or_(
            (AuditEvents.actor_user_id == user_id)
            & AuditEvents.action.in_(MEMBER_ACTIONS),
            (AuditEvents.target_user_id == user_id)
            & AuditEvents.action.in_(MEMBERSHIP_SUBJECT_ACTIONS),
        ),
    )
    return bool(await session.scalar(select(current | former)))


def conflict_of_interest() -> AppError:
    return AppError(
        "conflict_of_interest",
        "You are or were a member of this organization and cannot act on it.",
        403,
    )


async def ensure_no_conflict(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID
) -> None:
    if await has_conflict(session, user_id, organization_id):
        raise conflict_of_interest()
