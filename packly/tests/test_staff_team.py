"""Step 2.7 (U8, design 4.5): the staff team through the ordinary member and
invitation routes on the staff organization, where "owner" means staff owner
(plan 1.3). Non-staff get 404 there; staff viewers and members may list the
team but not manage it; the last-owner rule applies; an accepted invitation
makes the invitee staff on their next request.
"""

import uuid

import pytest
from sqlalchemy import update

from packly.modules.identity.models import Memberships, MembershipType, Users
from packly.modules.identity.sessions import SessionService
from tests import test_organizations
from tests.identity.auth_helpers import bearer
from tests.test_organizations import World

world = test_organizations.world  # the shared 2.4 fixture

MEMBERS = "/v1/organizations/{org}/members"
MEMBER = "/v1/organizations/{org}/members/{user}"
INVITATIONS = "/v1/organizations/{org}/invitations"


@pytest.fixture
async def team(db_session, world: World, make_user):
    """A staff member and a staff viewer next to the world's staff owner."""
    users = {"owner": world.users["staff"]}
    tokens = {"owner": world.tokens["staff"], "tenant": world.tokens["owner"]}
    for name, role in (
        ("member", MembershipType.member),
        ("viewer", MembershipType.viewer),
    ):
        user = await make_user()
        db_session.add(
            Memberships(user_id=user.id, organization_id=world.staff_org, role=role)
        )
        users[name] = user.id
    await db_session.commit()
    for name in ("member", "viewer"):
        tokens[name] = (
            await SessionService(db_session).login(users[name])
        ).access_token
    return world.staff_org, users, tokens


@pytest.mark.parametrize("who", ["owner", "member", "viewer"])
async def test_every_staff_role_can_list_the_team(client, team, who):
    org, users, tokens = team
    r = await client.get(
        MEMBERS.format(org=org), params={"limit": 100}, headers=bearer(tokens[who])
    )
    assert r.status_code == 200
    listed = {m["user"]["id"] for m in r.json()["items"]}
    assert {str(u) for u in users.values()} <= listed


async def test_non_staff_get_404_on_the_team_routes(client, team):
    org, users, tokens = team
    headers = bearer(tokens["tenant"])
    for r in (
        await client.get(MEMBERS.format(org=org), headers=headers),
        await client.patch(
            MEMBER.format(org=org, user=users["member"]),
            json={"role": "viewer"},
            headers=headers,
        ),
        await client.post(
            INVITATIONS.format(org=org),
            json={"email": "x@example.com", "role": "member"},
            headers=headers,
        ),
        await client.get(f"/v1/organizations/{org}", headers=headers),
    ):
        assert (r.status_code, r.json()["code"]) == (404, "not_found")


@pytest.mark.parametrize("who", ["member", "viewer"])
async def test_only_a_staff_owner_manages_the_team(client, team, who):
    org, users, tokens = team
    headers = bearer(tokens[who])
    target = users["viewer"] if who == "member" else users["member"]
    for r in (
        await client.patch(
            MEMBER.format(org=org, user=target), json={"role": "owner"}, headers=headers
        ),
        await client.delete(MEMBER.format(org=org, user=target), headers=headers),
        await client.post(
            INVITATIONS.format(org=org),
            json={"email": f"s{uuid.uuid4().hex[:8]}@example.com", "role": "member"},
            headers=headers,
        ),
        await client.get(INVITATIONS.format(org=org), headers=headers),
    ):
        assert (r.status_code, r.json()["code"]) == (403, "forbidden")


async def test_staff_owner_promotes_demotes_and_removes(client, db_session, team):
    org, users, tokens = team
    headers = bearer(tokens["owner"])
    r = await client.patch(
        MEMBER.format(org=org, user=users["viewer"]),
        json={"role": "member"},
        headers=headers,
    )
    assert (r.status_code, r.json()["role"]) == (200, "member")
    # The promoted viewer can now write the catalog area: staff member rights.
    me = (await client.get("/v1/me", headers=bearer(tokens["viewer"]))).json()
    assert me["staff"] == {"role": "member", "organization_id": str(org)}
    r = await client.delete(
        MEMBER.format(org=org, user=users["member"]), headers=headers
    )
    assert r.status_code == 204
    gone = await client.get("/v1/admin/organizations", headers=bearer(tokens["member"]))
    assert (gone.status_code, gone.json()["code"]) == (403, "forbidden")


async def test_the_staff_team_keeps_an_owner(client, db_session, team):
    org, users, tokens = team
    # Make the world's staff owner the only owner of the staff organization.
    await db_session.execute(
        update(Memberships)
        .where(
            Memberships.organization_id == org,
            Memberships.role == MembershipType.owner,
            Memberships.user_id != users["owner"],
        )
        .values(role=MembershipType.member)
    )
    await db_session.commit()
    headers = bearer(tokens["owner"])
    leave = await client.delete(
        MEMBER.format(org=org, user=users["owner"]), headers=headers
    )
    assert (leave.status_code, leave.json()["code"]) == (409, "last_owner")
    demote = await client.patch(
        MEMBER.format(org=org, user=users["owner"]),
        json={"role": "member"},
        headers=headers,
    )
    assert (demote.status_code, demote.json()["code"]) == (409, "last_owner")


async def test_an_accepted_staff_invitation_makes_the_invitee_staff(
    client, db_session, team, make_user
):
    org, _, tokens = team
    email = f"staff{uuid.uuid4().hex[:10]}@example.com"
    created = await client.post(
        INVITATIONS.format(org=org),
        json={"email": email, "role": "viewer"},
        headers=bearer(tokens["owner"]),
    )
    assert created.status_code == 201
    owner_invite = await client.post(
        INVITATIONS.format(org=org),
        json={"email": f"o{uuid.uuid4().hex[:8]}@example.com", "role": "owner"},
        headers=bearer(tokens["owner"]),
    )
    assert owner_invite.status_code == 422  # invitations never grant owner
    invitee = await make_user()
    invitee_id = invitee.id
    await db_session.execute(
        update(Users).where(Users.id == invitee_id).values(email=email)
    )
    await db_session.commit()
    headers = bearer((await SessionService(db_session).login(invitee_id)).access_token)
    assert (await client.get("/v1/me", headers=headers)).json()["staff"] is None
    accepted = await client.post(
        f"/v1/me/invitations/{created.json()['id']}/accept", headers=headers
    )
    assert accepted.status_code == 200
    me = (await client.get("/v1/me", headers=headers)).json()
    assert me["staff"] == {"role": "viewer", "organization_id": str(org)}
    assert str(org) not in str(me["memberships"])
    # Staff viewer: reads the directory, cannot change verification.
    assert (
        await client.get("/v1/admin/organizations", headers=headers)
    ).status_code == 200
    r = await client.put(
        f"/v1/admin/organizations/{uuid.uuid4()}/verification",
        json={"verified": True},
        headers=headers,
    )
    assert r.status_code == 403


async def test_the_staff_organization_cannot_be_edited(client, team):
    org, _, tokens = team
    r = await client.patch(
        f"/v1/organizations/{org}",
        json={"name": "Renamed"},
        headers=bearer(tokens["owner"]),
    )
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
