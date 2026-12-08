"""Verification notifications and the decisions metric (Phase 4, Step 4.5).

A transition hook (``service.TRANSITION_HOOKS``) runs inside the
transition's transaction, so the in-app rows and the queued emails exist
only if the decision commits (PD-11); delivery is the existing retrying
``email.send`` job, and a delivery failure never touches the decision.

Recipients (requirements 8.3, "Notified"):

- T1 and T7: staff members and owners, in-app only. Their notification names
  the staff organization (in-app rows naming another organization are shown
  only to its members).
- T7 also: the factory's owners and members, in-app.
- T4–T6, T8–T11: the factory's owners and members, in-app and email.

Templates carry no factory-supplied text and no notes: only a code-owned
outcome. The category ``verification`` is transactional (no opt-out).
"""

import uuid

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from packly.core import metrics
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.notifications.service import notify
from packly.modules.verification import service

DECISIONS = metrics.counter(
    "packly_verification_decisions_total",
    "Committed verification decisions by outcome.",
    ("decision",),
)

# Transition -> (notification kind, email outcome) for the factory.
FACTORY_OUTCOMES: dict[str, str] = {
    "T4": "approved",
    "T8": "approved",
    "T5": "changes_requested",
    "T6": "rejected",
    "T9": "rejected",
    "T10": "revoked",
    "T11": "override_granted",
}
_PENDING = "verification_decisions"


async def _members(
    session: AsyncSession, org_id: uuid.UUID, roles: tuple[MembershipType, ...]
) -> list[uuid.UUID]:
    return list(
        (
            await session.scalars(
                select(Memberships.user_id)
                .where(
                    Memberships.organization_id == org_id,
                    Memberships.role.in_([r.value for r in roles]),
                )
                .order_by(Memberships.user_id)
            )
        ).all()
    )


async def _staff(session: AsyncSession) -> tuple[uuid.UUID | None, list[uuid.UUID]]:
    staff_org = await session.scalar(
        select(Organizations.id).where(Organizations.type == OrgType.staff)
    )
    if staff_org is None:
        return None, []
    return staff_org, await _members(
        session, staff_org, (MembershipType.owner, MembershipType.member)
    )


FACTORY_ROLES = (MembershipType.owner, MembershipType.member)


async def on_transition(session: AsyncSession, t: service.Transition) -> None:
    if t.name in ("T1", "T7"):
        assert t.request_id is not None
        staff_org, staff = await _staff(session)
        for user_id in staff:
            if user_id != t.actor_id:
                await notify(
                    session,
                    user_id=user_id,
                    kind="verification.submitted",
                    organization_id=staff_org,
                    data={"request_id": str(t.request_id)},
                )
        if t.name == "T7":
            for user_id in await _members(session, t.organization_id, FACTORY_ROLES):
                await notify(
                    session,
                    user_id=user_id,
                    kind="verification.re_review_opened",
                    organization_id=t.organization_id,
                    data={"request_id": str(t.request_id)},
                )
        return
    outcome = FACTORY_OUTCOMES.get(t.name)
    if outcome is None:  # T2: nobody is notified
        return
    for user_id in await _members(session, t.organization_id, FACTORY_ROLES):
        await notify(
            session,
            user_id=user_id,
            kind=f"verification.{outcome}",
            organization_id=t.organization_id,
            email_context={"outcome": outcome},
        )
    session.sync_session.info.setdefault(_PENDING, []).append(outcome)


@event.listens_for(Session, "after_commit")
def _count_committed(sync_session: Session) -> None:
    for outcome in sync_session.info.pop(_PENDING, []):
        DECISIONS.inc(decision=outcome)


@event.listens_for(Session, "after_rollback")
def _drop_rolled_back(sync_session: Session) -> None:
    sync_session.info.pop(_PENDING, None)


def register() -> None:
    if on_transition not in service.TRANSITION_HOOKS:
        service.TRANSITION_HOOKS.append(on_transition)
