"""Invitations (Phase 2 Step 2.6; plan 1.5, 4.1, 4.3 item 5; design 3–7).

Owner routes are checked as a permission matrix (owner, member, viewer of
organization A, the owner of B, a staff owner, anonymous), with the database
unchanged for every refusal. The invitee side is checked for every mismatch
(answering always the same 404), the account-existence oracle, limits and
audit. Per-organization limit keys are deleted afterwards.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from redis.exceptions import RedisError
from sqlalchemy import func, select, update

from packly.core import user_limits as ul
from packly.core.audit import AuditEvents
from packly.core.redis import redis_client
from packly.modules.identity.invitation_service import MAX_LIVE_PENDING
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    OrganizationInvitations,
    Users,
)
from tests import test_organizations
from tests.identity.auth_helpers import bearer
from tests.test_organizations import ACTORS, World, _headers

world = test_organizations.world  # the shared 2.4 fixture

P_LIST = "/v1/organizations/{org}/invitations"
P_ONE = "/v1/organizations/{org}/invitations/{invitation}"
P_MINE = "/v1/me/invitations"


@pytest.fixture(autouse=True)
async def _clean_limits(world):
    yield
    keys = [
        k
        for org in (world.org_a, world.org_b)
        for k in ul.keys_for(ul.INVITATION_CREATE_ACTION, org, ul.INVITATION_CREATE)
    ]
    await redis_client.delete(*keys)


def _email() -> str:
    return f"inv{uuid.uuid4().hex[:10]}@example.com"


async def _invite(client, w: World, email: str | None = None, role="member", org=None):
    return await client.post(
        P_LIST.format(org=org or w.org_a),
        json={"email": email or _email(), "role": role},
        headers=_headers(w, "owner"),
    )


async def _invitee(db, make_user, sign_in, email: str | None = None):
    """A verified user (optionally with a given address) and their token."""
    user = await make_user()
    if email is not None:
        await db.execute(update(Users).where(Users.id == user.id).values(email=email))
        await db.commit()
    token = (await sign_in(user)).access_token
    return user, bearer(token)


async def _rows(db, org_id):
    return (
        await db.execute(
            select(
                OrganizationInvitations.id,
                OrganizationInvitations.status,
                OrganizationInvitations.updated_at,
            )
            .where(OrganizationInvitations.organization_id == org_id)
            .order_by(OrganizationInvitations.id)
        )
    ).all()


async def _audit(db, org_id, action=None):
    query = select(AuditEvents).where(AuditEvents.organization_id == org_id)
    if action:
        query = query.where(AuditEvents.action == action)
    return list((await db.execute(query)).scalars())


async def _members(db, org_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(Memberships)
        .where(Memberships.organization_id == org_id)
    )


# ───────────── permission matrix (plan 4.1) ─────────────
OWNER_ONLY = {
    "owner": None,
    "member": 403,
    "viewer": 403,
    "outsider": 404,
    "staff": 404,
    "anonymous": 401,
}
INVITATION_ROUTES = {
    ("POST", "/v1/organizations/{org}/invitations"),
    ("GET", "/v1/organizations/{org}/invitations"),
    ("DELETE", "/v1/organizations/{org}/invitations/{invitation}"),
}
_SUCCESS = {"POST": 201, "GET": 200, "DELETE": 204}


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize(("method", "path"), sorted(INVITATION_ROUTES))
async def test_owner_routes_matrix(client, db_session, world, method, path, actor):
    pending = (await _invite(client, world)).json()["id"]
    before = (
        await _rows(db_session, world.org_a),
        len(await _audit(db_session, world.org_a)),
    )
    r = await client.request(
        method,
        path.format(org=world.org_a, invitation=pending),
        json={"email": _email(), "role": "viewer"} if method == "POST" else None,
        headers=_headers(world, actor),
    )
    expected = OWNER_ONLY[actor] or _SUCCESS[method]
    assert r.status_code == expected, r.text
    if expected >= 400:
        assert (
            r.json()["code"]
            == {401: "unauthorized", 403: "forbidden", 404: "not_found"}[expected]
        )
        after = (
            await _rows(db_session, world.org_a),
            len(await _audit(db_session, world.org_a)),
        )
        assert after == before
    else:
        assert r.headers["Cache-Control"] == "no-store"


async def test_staff_organization_is_unreachable_for_non_staff(client, world):
    """A tenant owner gets 404 on the staff organization's invitations;
    staff owners invite to their team since Step 2.7 (tests/test_staff_team.py)."""
    r = await client.post(
        P_LIST.format(org=world.staff_org),
        json={"email": _email(), "role": "member"},
        headers=_headers(world, "owner"),
    )
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


# ───────────── create ─────────────
async def test_create_answers_the_same_for_registered_and_unknown_addresses(
    client,
    db_session,
    world,
    make_user,
):
    registered = (await make_user()).email
    a = await _invite(client, world, registered)
    b = await _invite(client, world, _email())
    assert a.status_code == b.status_code == 201
    shape = lambda body: {k: type(v).__name__ for k, v in body.items()}
    assert shape(a.json()) == shape(b.json())
    for r in (a, b):
        body = r.json()
        assert body["status"] == "pending" and body["role"] == "member"
        assert body["invited_by"]["id"] == str(world.users["owner"])
        assert set(body) == {
            "id",
            "email",
            "role",
            "status",
            "expires_at",
            "created_at",
            "invited_by",
        }


async def test_create_normalizes_and_sets_seven_days(client, world):
    r = await _invite(client, world, "  Mixed.Case@Example.COM ")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "mixed.case@example.com"
    created = datetime.fromisoformat(body["created_at"])
    expires = datetime.fromisoformat(body["expires_at"])
    assert (
        timedelta(days=7) - timedelta(seconds=5)
        < expires - created
        <= timedelta(days=7, seconds=5)
    )


@pytest.mark.parametrize(
    "body",
    [
        {"email": "x@example.com", "role": "owner"},
        {"email": "x@example.com"},
        {"email": "not-an-email", "role": "member"},
        {"email": "x@example.com", "role": "member", "organization_id": "x"},
        {"email": "ü@example.com", "role": "member"},
    ],
)
async def test_invalid_bodies_are_422_and_create_nothing(
    client,
    db_session,
    world,
    body,
):
    r = await client.post(
        P_LIST.format(org=world.org_a), json=body, headers=_headers(world, "owner")
    )
    assert r.status_code == 422
    assert await _rows(db_session, world.org_a) == []


async def test_inviting_a_member_is_409_already_member(client, db_session, world):
    email = await db_session.scalar(
        select(Users.email).where(Users.id == world.users["viewer"])
    )
    r = await _invite(client, world, email.upper())
    assert (r.status_code, r.json()["code"]) == (409, "already_member")
    assert await _rows(db_session, world.org_a) == []


async def test_duplicate_pending_is_409_and_expired_is_replaced(
    client,
    db_session,
    world,
):
    email = _email()
    first = (await _invite(client, world, email)).json()["id"]
    dup = await _invite(client, world, email, role="viewer")
    assert (dup.status_code, dup.json()["code"]) == (409, "invitation_pending")
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.id == uuid.UUID(first))
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()
    again = await _invite(client, world, email, role="viewer")
    assert again.status_code == 201
    statuses = {str(r.id): r.status for r in await _rows(db_session, world.org_a)}
    assert statuses == {first: "expired", again.json()["id"]: "pending"}
    # Expiry is housekeeping: two created events, nothing else.
    assert len(await _audit(db_session, world.org_a, "invitation.created")) == 2
    assert len(await _audit(db_session, world.org_a)) == 2


async def test_pending_cap_is_409(client, db_session, world):
    now = datetime.now(UTC)
    db_session.add_all(
        OrganizationInvitations(
            organization_id=world.org_a,
            email=_email(),
            role="member",
            invited_by_user_id=world.users["owner"],
            expires_at=now + timedelta(days=1),
        )
        for _ in range(MAX_LIVE_PENDING)
    )
    # Expired pending rows do not count.
    db_session.add(
        OrganizationInvitations(
            organization_id=world.org_a,
            email=_email(),
            role="member",
            expires_at=now - timedelta(days=1),
        )
    )
    await db_session.commit()
    r = await _invite(client, world)
    assert (r.status_code, r.json()["code"]) == (409, "pending_invitation_limit")
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.organization_id == world.org_a)
        .where(OrganizationInvitations.expires_at > now)
        .values(status="revoked", responded_at=now)
        .execution_options(synchronize_session=False)
    )
    await db_session.commit()
    assert (await _invite(client, world)).status_code == 201


async def test_thirty_first_creation_in_an_hour_is_429(client, db_session, world):
    for _ in range(ul.INVITATION_CREATE[0].limit):
        assert (await _invite(client, world)).status_code == 201
    r = await _invite(client, world)
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    assert 0 < int(r.headers["Retry-After"]) <= 3600
    # Per organization: B is unaffected.
    other = await client.post(
        P_LIST.format(org=world.org_b),
        json={"email": _email(), "role": "member"},
        headers=_headers(world, "outsider"),
    )
    assert other.status_code == 201
    assert len(await _rows(db_session, world.org_a)) == ul.INVITATION_CREATE[0].limit


async def test_limit_key_holds_the_organization_id_only(client, world):
    """Only the keys this request created are inspected (other tests may
    leave keys of their own organizations behind)."""
    email = _email()
    pattern = "ul:invite_create:*"
    before = {k async for k in redis_client.scan_iter(match=pattern)}
    await _invite(client, world, email)
    after = {k async for k in redis_client.scan_iter(match=pattern)}
    assert after - before == {f"ul:invite_create:{world.org_a}:hour"}
    assert not any(email in k for k in after)


async def test_limit_store_unavailable_is_503_and_creates_nothing(
    client,
    db_session,
    world,
    monkeypatch,
):
    async def down(*args, **kwargs):
        raise RedisError("down")

    monkeypatch.setattr(ul, "consume", down)
    r = await _invite(client, world)
    assert (r.status_code, r.json()["code"]) == (503, "service_unavailable")
    assert await _rows(db_session, world.org_a) == []


async def test_create_writes_one_event_without_the_email(client, db_session, world):
    email = _email()
    body = (await _invite(client, world, email, role="viewer")).json()
    [event] = await _audit(db_session, world.org_a)
    assert event.action == "invitation.created"
    assert event.actor_user_id == world.users["owner"]
    assert event.target_type == "invitation"
    assert str(event.target_id) == body["id"]
    assert event.target_user_id is None
    assert event.event_metadata == {"invitation_id": body["id"], "role": "viewer"}
    assert email not in str(event.event_metadata)


# ───────────── list and cancel ─────────────
async def test_list_shows_pending_newest_first_with_expired_status(
    client,
    db_session,
    world,
):
    ids = [(await _invite(client, world)).json()["id"] for _ in range(3)]
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.id == uuid.UUID(ids[0]))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    await client.delete(
        P_ONE.format(org=world.org_a, invitation=ids[1]),
        headers=_headers(world, "owner"),
    )
    page1 = (
        await client.get(
            P_LIST.format(org=world.org_a) + "?limit=1",
            headers=_headers(world, "owner"),
        )
    ).json()
    assert [i["id"] for i in page1["items"]] == [ids[2]]
    page2 = (
        await client.get(
            P_LIST.format(org=world.org_a) + f"?limit=1&after={page1['next_cursor']}",
            headers=_headers(world, "owner"),
        )
    ).json()
    assert [(i["id"], i["status"]) for i in page2["items"]] == [(ids[0], "expired")]
    assert page2["next_cursor"] is None


async def test_cancel_revokes_once_and_foreign_ids_are_404(client, db_session, world):
    mine = (await _invite(client, world)).json()["id"]
    theirs = (
        await client.post(
            P_LIST.format(org=world.org_b),
            json={"email": _email(), "role": "member"},
            headers=_headers(world, "outsider"),
        )
    ).json()["id"]
    foreign = await client.delete(
        P_ONE.format(org=world.org_a, invitation=theirs),
        headers=_headers(world, "owner"),
    )
    unknown = await client.delete(
        P_ONE.format(org=world.org_a, invitation=uuid.uuid4()),
        headers=_headers(world, "owner"),
    )
    ok = await client.delete(
        P_ONE.format(org=world.org_a, invitation=mine), headers=_headers(world, "owner")
    )
    again = await client.delete(
        P_ONE.format(org=world.org_a, invitation=mine), headers=_headers(world, "owner")
    )
    assert ok.status_code == 204
    for r in (foreign, unknown, again):
        assert (r.status_code, r.json()["code"]) == (404, "invitation_not_found")
    [revoked] = await _audit(db_session, world.org_a, "invitation.revoked")
    assert revoked.event_metadata == {"invitation_id": mine, "role": "member"}
    statuses = {str(r.id): r.status for r in await _rows(db_session, world.org_b)}
    assert statuses == {theirs: "pending"}


# ───────────── invitee side ─────────────
async def test_my_invitations_only_for_my_verified_email(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    invitation = (await _invite(client, world, email, role="viewer")).json()
    _, mine = await _invitee(db_session, make_user, sign_in, email)
    _, other = await _invitee(db_session, make_user, sign_in)
    listed = (await client.get(P_MINE, headers=mine)).json()
    assert [i["id"] for i in listed] == [invitation["id"]]
    entry = listed[0]
    assert entry["organization"]["id"] == str(world.org_a)
    assert entry["role"] == "viewer"
    assert "email" not in str(entry).lower().replace("invited_by_name", "")
    assert (await client.get(P_MINE, headers=other)).json() == []


async def test_my_invitations_hide_expired_answered_and_already_member(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    user, headers = await _invitee(db_session, make_user, sign_in, email)
    expired = (await _invite(client, world, email)).json()["id"]
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.id == uuid.UUID(expired))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    assert (await client.get(P_MINE, headers=headers)).json() == []
    # B invites; then the user joins B some other way: hidden, accept is 409.
    from_b = (
        await client.post(
            P_LIST.format(org=world.org_b),
            json={"email": email, "role": "member"},
            headers=_headers(world, "outsider"),
        )
    ).json()["id"]
    assert len((await client.get(P_MINE, headers=headers)).json()) == 1
    db_session.add(
        Memberships(
            user_id=user.id, organization_id=world.org_b, role=MembershipType.viewer
        )
    )
    await db_session.commit()
    assert (await client.get(P_MINE, headers=headers)).json() == []
    r = await client.post(f"{P_MINE}/{from_b}/accept", headers=headers)
    assert (r.status_code, r.json()["code"]) == (409, "already_member")


async def test_accept_creates_the_membership_once(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    invitation = (await _invite(client, world, email, role="viewer")).json()["id"]
    user, headers = await _invitee(db_session, make_user, sign_in, email)
    user_id = user.id
    before = await _members(db_session, world.org_a)
    r = await client.post(f"{P_MINE}/{invitation}/accept", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"organization_id": str(world.org_a), "role": "viewer"}
    assert r.headers["Cache-Control"] == "no-store"
    assert await _members(db_session, world.org_a) == before + 1
    again = await client.post(f"{P_MINE}/{invitation}/accept", headers=headers)
    assert (again.status_code, again.json()["code"]) == (404, "invitation_not_found")
    [event] = await _audit(db_session, world.org_a, "invitation.accepted")
    assert (event.actor_user_id, event.target_user_id) == (user_id, user_id)
    assert event.event_metadata == {"invitation_id": invitation, "role": "viewer"}
    row = await db_session.get(OrganizationInvitations, uuid.UUID(invitation))
    await db_session.refresh(row)
    assert (row.status, row.accepted_user_id) == ("accepted", user_id)
    assert row.responded_at is not None
    # The new member can now read the organization with the same token.
    org = await client.get(f"/v1/organizations/{world.org_a}", headers=headers)
    assert org.json()["role"] == "viewer"


async def test_every_mismatch_is_the_same_404(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    target = (await _invite(client, world, email)).json()["id"]
    _, stranger = await _invitee(db_session, make_user, sign_in)
    revoked = (await _invite(client, world)).json()["id"]
    await client.delete(
        P_ONE.format(org=world.org_a, invitation=revoked),
        headers=_headers(world, "owner"),
    )
    _, revoked_holder = await _invitee(db_session, make_user, sign_in)
    cases = [
        (stranger, target),  # someone else's invitation
        (stranger, str(uuid.uuid4())),  # unknown id
        (revoked_holder, revoked),  # revoked (and not theirs)
    ]
    bodies = set()
    for headers, inv in cases:
        for action in ("accept", "decline"):
            r = await client.post(f"{P_MINE}/{inv}/{action}", headers=headers)
            assert r.status_code == 404
            body = r.json()
            bodies.add((body["code"], body["message"], body["details"]))
    assert bodies == {("invitation_not_found", "invitation not found", None)}
    assert len(await _audit(db_session, world.org_a, "invitation.accepted")) == 0


async def test_unverified_or_changed_email_sees_nothing(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    invitation = (await _invite(client, world, email)).json()["id"]
    user, headers = await _invitee(db_session, make_user, sign_in, email)
    # The stored email changes (D23 makes the account unverified and ends its
    # sessions); even a still-held token cannot reach the invitation.
    await db_session.execute(
        update(Users).where(Users.id == user.id).values(email=_email())
    )
    await db_session.commit()
    assert (await client.get(P_MINE, headers=headers)).json() == []
    r = await client.post(f"{P_MINE}/{invitation}/accept", headers=headers)
    assert r.status_code == 404


async def test_expired_cannot_be_accepted(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    invitation = (await _invite(client, world, email)).json()["id"]
    _, headers = await _invitee(db_session, make_user, sign_in, email)
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.id == uuid.UUID(invitation))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    r = await client.post(f"{P_MINE}/{invitation}/accept", headers=headers)
    assert (r.status_code, r.json()["code"]) == (404, "invitation_not_found")


async def test_decline_marks_declined_and_audits(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    invitation = (await _invite(client, world, email)).json()["id"]
    user, headers = await _invitee(db_session, make_user, sign_in, email)
    before = await _members(db_session, world.org_a)
    r = await client.post(f"{P_MINE}/{invitation}/decline", headers=headers)
    assert r.status_code == 204
    assert await _members(db_session, world.org_a) == before
    [event] = await _audit(db_session, world.org_a, "invitation.declined")
    assert event.actor_user_id == user.id
    # The owner may invite the address again.
    assert (await _invite(client, world, email)).status_code == 201


async def test_invitee_routes_need_authentication(client):
    for method, path in (
        ("GET", P_MINE),
        ("POST", f"{P_MINE}/{uuid.uuid4()}/accept"),
        ("POST", f"{P_MINE}/{uuid.uuid4()}/decline"),
    ):
        r = await client.request(method, path)
        assert r.status_code == 401


async def test_no_audit_metadata_contains_an_email(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    email = _email()
    a = (await _invite(client, world, email)).json()["id"]
    _, headers = await _invitee(db_session, make_user, sign_in, email)
    await client.post(f"{P_MINE}/{a}/accept", headers=headers)
    b = (await _invite(client, world)).json()["id"]
    await client.delete(
        P_ONE.format(org=world.org_a, invitation=b), headers=_headers(world, "owner")
    )
    events = await _audit(db_session, world.org_a)
    assert {e.action for e in events} == {
        "invitation.created",
        "invitation.accepted",
        "invitation.revoked",
    }
    assert all("@" not in str(e.event_metadata) for e in events)


async def test_sessions_are_untouched_by_accepting(
    client,
    db_session,
    world,
    make_user,
    sign_in,
):
    """Joining changes no token: the next request simply sees the membership."""
    email = _email()
    invitation = (await _invite(client, world, email)).json()["id"]
    user, headers = await _invitee(db_session, make_user, sign_in, email)
    me_before = (await client.get("/v1/me", headers=headers)).json()
    await client.post(f"{P_MINE}/{invitation}/accept", headers=headers)
    me_after = (await client.get("/v1/me", headers=headers)).json()
    assert len(me_after["memberships"]) == len(me_before["memberships"]) + 1
    assert me_after["user"]["id"] == str(user.id) == me_before["user"]["id"]
