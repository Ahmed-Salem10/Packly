"""Phase 4, Step 4.2: the capability limit under real concurrency (PD-15).

Same rig and proof as the member and invitation suites: two real HTTP
requests on their own connections to ``packly_e2e`` with real commits; a
blocker holds the organization row lock until an observer sees both request
backends waiting on it. Capability creates take the organization lock, then
the factory row lock, and count under it, so with one slot left exactly one
create succeeds and the other gets 409 ``capability_limit_reached``.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/phase4/test_capability_concurrency.py
"""

import uuid
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.config import get_settings
from packly.modules.catalog.models import Factory, FactoryKind
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests import test_members_concurrency
from tests.identity.auth_helpers import bearer
from tests.test_invitations_concurrency import _count, _race

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db


async def _factory_org(rig) -> tuple[uuid.UUID, dict[str, str], dict[str, str]]:
    """A factory org with a profile and two members; returns (org, h1, h2)."""
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        org = Organizations(name=f"Conc F {uuid.uuid4().hex[:6]}", type=OrgType.factory)
        db.add(org)
        await db.flush()
        headers = []
        for role in (MembershipType.owner, MembershipType.member):
            n = uuid.uuid4().int % 10**8
            user = await UserRepository(db).create_user(
                phone=f"+2015{n:08d}",
                name="Conc factory",
                email=f"concf{uuid.uuid4().hex[:10]}@example.com",
                email_verified_at=datetime.now(UTC),
            )
            db.add(Memberships(user_id=user.id, organization_id=org.id, role=role))
            await db.flush()
            headers.append(user.id)
        db.add(
            Factory(
                org_id=org.id,
                name="Conc factory",
                wa_phone=f"+2016{uuid.uuid4().int % 10**8:08d}",
                kind=FactoryKind.factory,
            )
        )
        await db.commit()
        tokens = [
            bearer((await SessionService(db).login(uid)).access_token)
            for uid in headers
        ]
    return org.id, tokens[0], tokens[1]


def _create(org_id, headers) -> tuple:
    return (
        "POST",
        f"/v1/organizations/{org_id}/factory/capabilities",
        {
            "packaging_type": "box",
            "summary": "race",
            "moq": 1,
            "lead_time": 1,
        },
        headers | {"Idempotency-Key": uuid.uuid4().hex},
    )


async def test_limit_holds_when_two_creates_race_for_the_last_slot(rig, monkeypatch):
    monkeypatch.setattr(get_settings(), "factory_max_capabilities", 1)
    org_id, owner, member = await _factory_org(rig)

    pair = await _race(rig, org_id, _create(org_id, owner), _create(org_id, member))

    assert sorted(pair, key=str) == sorted(
        [201, (409, "capability_limit_reached")], key=str
    ), pair
    count = await _count(
        rig,
        "SELECT count(*) FROM capabilities c JOIN factories f"
        " ON f.id = c.factory_id WHERE f.org_id = :o",
        o=org_id,
    )
    assert count == 1
    audits = await _count(
        rig,
        "SELECT count(*) FROM audit_events WHERE organization_id = :o"
        " AND action = 'capability.created'",
        o=org_id,
    )
    assert audits == 1


async def test_concurrent_patches_with_one_version_apply_once(rig):
    org_id, owner, member = await _factory_org(rig)
    method, url, body, headers = _create(org_id, owner)
    created = await rig.client.request(method, url, json=body, headers=headers)
    assert created.status_code == 201, created.text
    cap = created.json()
    url = f"/v1/organizations/{org_id}/factory/capabilities/{cap['id']}"

    pair = await _race(
        rig,
        org_id,
        ("PATCH", url, {"version": 1, "moq": 11}, owner),
        ("PATCH", url, {"version": 1, "moq": 22}, member),
    )

    assert sorted(pair, key=str) == sorted([200, (409, "version_mismatch")], key=str), (
        pair
    )
    async with rig.observer.connect() as conn:
        row = (
            await conn.execute(
                sa.text("SELECT moq, version FROM capabilities WHERE id = :i"),
                {"i": uuid.UUID(cap["id"])},
            )
        ).one()
    assert row.version == 2 and row.moq in (11, 22)
