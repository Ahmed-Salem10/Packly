"""Shared actors for the Phase 4 tests.

Two factory organizations (``f`` with an owner, member and viewer; ``g`` with
an owner), a buyer organization, a user without any membership, and the
three staff roles. Everything lives in the test's rolled-back transaction.
"""

import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import select

from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer


@dataclass
class Actors:
    users: dict[str, uuid.UUID]
    tokens: dict[str, str]
    orgs: dict[str, uuid.UUID]

    def h(self, who: str) -> dict[str, str]:
        return {} if who == "anonymous" else bearer(self.tokens[who])


PLACEMENT: dict[str, tuple[str, MembershipType] | None] = {
    "f_owner": ("f", MembershipType.owner),
    "f_member": ("f", MembershipType.member),
    "f_viewer": ("f", MembershipType.viewer),
    "g_owner": ("g", MembershipType.owner),
    "buyer": ("b", MembershipType.owner),
    "staff_owner": ("staff", MembershipType.owner),
    "staff_member": ("staff", MembershipType.member),
    "staff_viewer": ("staff", MembershipType.viewer),
    "nobody": None,
}


async def org(db, name: str, org_type: OrgType) -> uuid.UUID:
    if org_type is OrgType.staff:
        existing = await db.scalar(
            select(Organizations.id).where(Organizations.type == OrgType.staff)
        )
        if existing is not None:
            return existing
    row = Organizations(name=name, type=org_type, address="Cairo")
    db.add(row)
    await db.flush()
    return row.id


@pytest.fixture
async def actors(db_session, make_user) -> Actors:
    suffix = uuid.uuid4().hex[:6]
    orgs = {
        "f": await org(db_session, f"Factory F {suffix}", OrgType.factory),
        "g": await org(db_session, f"Factory G {suffix}", OrgType.factory),
        "b": await org(db_session, f"Buyer {suffix}", OrgType.buyer),
        "staff": await org(db_session, "Packly staff", OrgType.staff),
    }
    users: dict[str, uuid.UUID] = {}
    for name, place in PLACEMENT.items():
        user = await make_user()
        users[name] = user.id
        if place is not None:
            db_session.add(
                Memberships(
                    user_id=user.id, organization_id=orgs[place[0]], role=place[1]
                )
            )
    await db_session.commit()
    tokens = {
        name: (await SessionService(db_session).login(uid)).access_token
        for name, uid in users.items()
    }
    return Actors(users, tokens, orgs)
