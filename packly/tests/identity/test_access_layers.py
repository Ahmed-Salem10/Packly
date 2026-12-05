"""Layers 2 and 3 (design 5.3, 5.4): T16 and T17.

``OrgAccess`` has no production route in Step 2.1, so it is exercised on a
test-only application that reuses the real dependencies, error handlers and
database session. These tests replace the removed ``require_role`` test and
the Step 2.0 characterization tests about organization selection at sign-in
and refresh after a role change or removal.
"""

import uuid
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update

from packly.core.db import get_db
from packly.core.errors import register_exception_handlers
from packly.modules.identity.deps import (
    OrgAccess,
    OrgContext,
    StaffAccess,
    StaffContext,
)
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from tests.identity.auth_helpers import bearer


def build_app() -> FastAPI:
    mini = FastAPI()
    register_exception_handlers(mini)

    @mini.get("/orgs/{org_id}/view")
    async def view(ctx: Annotated[OrgContext, Depends(OrgAccess())]):
        return {"org": str(ctx.org_id), "role": ctx.role.value}

    @mini.get("/orgs/{org_id}/edit")
    async def edit(
        ctx: Annotated[OrgContext, Depends(OrgAccess(MembershipType.owner))],
    ):
        return {"org": str(ctx.org_id), "role": ctx.role.value}

    @mini.get("/staff")
    async def staff(ctx: Annotated[StaffContext, Depends(StaffAccess())]):
        return {"role": ctx.role.value}

    return mini


@pytest.fixture
async def mini(db_session):
    app = build_app()

    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as c:
        yield c


async def make_org(db, user_id, org_type=OrgType.buyer, role=MembershipType.owner):
    org = Organizations(name=f"L {uuid.uuid4().hex[:8]}", type=org_type, address="x")
    db.add(org)
    await db.flush()
    org_id = org.id
    if user_id is not None:
        db.add(Memberships(user_id=user_id, organization_id=org_id, role=role))
    await db.commit()
    return org_id


async def add_member(db, user_id, org_id, role):
    db.add(Memberships(user_id=user_id, organization_id=org_id, role=role))
    await db.commit()


# ───────────────────────── layer 3 (T17) ─────────────────────────
async def test_member_reaches_own_organization(mini, db_session, make_user, sign_in):
    user = await make_user()
    org_id = await make_org(db_session, user.id)
    issued = await sign_in(user)
    r = await mini.get(f"/orgs/{org_id}/view", headers=bearer(issued.access_token))
    assert r.status_code == 200
    assert r.json() == {"org": str(org_id), "role": "owner"}


async def test_non_member_gets_404(mini, db_session, make_user, sign_in):
    owner = await make_user()
    outsider = await make_user()
    org_id = await make_org(db_session, owner.id)
    issued = await sign_in(outsider)
    for path in (f"/orgs/{org_id}/view", f"/orgs/{uuid.uuid4()}/view"):
        r = await mini.get(path, headers=bearer(issued.access_token))
        assert r.status_code == 404
        assert r.json()["code"] == "not_found"


async def test_insufficient_role_gets_403(mini, db_session, make_user, sign_in):
    owner = await make_user()
    viewer = await make_user()
    org_id = await make_org(db_session, owner.id)
    await add_member(db_session, viewer.id, org_id, MembershipType.viewer)
    issued = await sign_in(viewer)
    assert (
        await mini.get(f"/orgs/{org_id}/view", headers=bearer(issued.access_token))
    ).status_code == 200
    r = await mini.get(f"/orgs/{org_id}/edit", headers=bearer(issued.access_token))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"


async def test_role_change_and_removal_apply_on_the_next_request(
    mini, db_session, make_user, sign_in
):
    owner = await make_user()
    org_id = await make_org(db_session, owner.id)
    issued = await sign_in(owner)
    headers = bearer(issued.access_token)
    assert (await mini.get(f"/orgs/{org_id}/edit", headers=headers)).status_code == 200

    await db_session.execute(
        update(Memberships)
        .where(Memberships.organization_id == org_id)
        .values(role=MembershipType.viewer)
    )
    await db_session.commit()
    assert (await mini.get(f"/orgs/{org_id}/edit", headers=headers)).status_code == 403

    await db_session.execute(
        delete(Memberships).where(Memberships.organization_id == org_id)
    )
    await db_session.commit()
    assert (await mini.get(f"/orgs/{org_id}/view", headers=headers)).status_code == 404


async def test_staff_organization_is_never_reachable_through_org_access(
    mini, db_session, make_user, sign_in
):
    user = await make_user()
    staff_org = await make_org(db_session, user.id, OrgType.staff)
    issued = await sign_in(user)
    r = await mini.get(f"/orgs/{staff_org}/view", headers=bearer(issued.access_token))
    assert r.status_code == 404


async def test_staff_membership_grants_no_organization_access(
    mini, db_session, make_user, sign_in
):
    staff_user = await make_user()
    owner = await make_user()
    await make_org(db_session, staff_user.id, OrgType.staff, MembershipType.owner)
    tenant = await make_org(db_session, owner.id)
    issued = await sign_in(staff_user)
    r = await mini.get(f"/orgs/{tenant}/view", headers=bearer(issued.access_token))
    assert r.status_code == 404


async def test_org_access_requires_a_live_session(mini, db_session, make_user):
    user = await make_user()
    org_id = await make_org(db_session, user.id)
    r = await mini.get(f"/orgs/{org_id}/view")
    assert r.status_code == 401


# ───────────────────────── layer 2 (T16) ─────────────────────────
@pytest.mark.parametrize("role", list(MembershipType))
async def test_any_staff_role_passes_in_step_2_1(
    mini, db_session, make_user, sign_in, role
):
    user = await make_user()
    await make_org(db_session, user.id, OrgType.staff, role)
    issued = await sign_in(user)
    r = await mini.get("/staff", headers=bearer(issued.access_token))
    assert r.status_code == 200
    assert r.json() == {"role": role.value}


@pytest.mark.parametrize("org_type", [OrgType.buyer, OrgType.factory])
async def test_tenant_ownership_grants_no_staff_access(
    mini, db_session, make_user, sign_in, org_type
):
    user = await make_user()
    await make_org(db_session, user.id, org_type)
    issued = await sign_in(user)
    r = await mini.get("/staff", headers=bearer(issued.access_token))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"


async def test_staff_removal_applies_on_the_next_request(
    mini, db_session, make_user, sign_in
):
    user = await make_user()
    staff_org = await make_org(db_session, user.id, OrgType.staff)
    issued = await sign_in(user)
    headers = bearer(issued.access_token)
    assert (await mini.get("/staff", headers=headers)).status_code == 200
    await db_session.execute(
        delete(Memberships).where(Memberships.organization_id == staff_org)
    )
    await db_session.commit()
    assert (await mini.get("/staff", headers=headers)).status_code == 403
