"""Phase 3, Step 3.5: in-app notifications and email preferences."""

import uuid

import pytest
from sqlalchemy import delete, func, select

from packly.core import user_limits as ul
from packly.core.redis import redis_client
from packly.modules.identity.models import Memberships, Users
from packly.modules.notifications import service
from packly.modules.notifications.models import Notifications
from packly.runtime.email.models import EmailMessages
from packly.runtime.jobs.models import Jobs
from tests import test_organizations
from tests.identity.auth_helpers import bearer
from tests.test_organizations import World, _headers

world = test_organizations.world

LIST = "/v1/me/notifications"
COUNT = "/v1/me/notifications/unread-count"
READ = "/v1/me/notifications/{id}/read"
READ_ALL = "/v1/me/notifications/read-all"
PREFS = "/v1/me/notification-preferences"


@pytest.fixture(autouse=True)
async def _clean_limits(world):
    yield
    keys = [
        k
        for org in (world.org_a, world.org_b)
        for k in ul.keys_for(ul.INVITATION_CREATE_ACTION, org, ul.INVITATION_CREATE)
    ]
    await redis_client.delete(*keys)


async def _invitee(db_session, make_user, sign_in):
    user = await make_user()
    return user, bearer((await sign_in(user)).access_token)


async def _invite(client, w: World, email: str):
    return await client.post(
        f"/v1/organizations/{w.org_a}/invitations",
        json={"email": email, "role": "member"},
        headers=_headers(w, "owner"),
    )


# ───────────────────────── producers ─────────────────────────
async def test_invitation_to_an_account_notifies_and_queues_email(
    client, db_session, world, make_user, sign_in
):
    invitee, headers = await _invitee(db_session, make_user, sign_in)
    response = await _invite(client, world, invitee.email)
    assert response.status_code == 201
    invitation_id = response.json()["id"]

    page = (await client.get(LIST, headers=headers)).json()
    assert page["unread_count"] == 1
    [item] = page["items"]
    assert item["kind"] == "invitation.received"
    assert item["invitation_id"] == invitation_id
    assert item["organization"] is None  # not a member: no organization shown
    assert item["read_at"] is None

    message = await db_session.scalar(
        select(EmailMessages).where(EmailMessages.to_user_id == invitee.id)
    )
    assert message is not None and message.kind == "invitation.received"
    assert message.context["role"] == "member"
    job_payload = await db_session.scalar(
        select(Jobs.payload).where(Jobs.dedupe_key == f"email:{message.id}")
    )
    assert job_payload == {"message_id": str(message.id)}


async def test_invitation_to_an_unknown_address_notifies_nobody(
    client, db_session, world
):
    before = await db_session.scalar(select(func.count()).select_from(Notifications))
    response = await _invite(client, world, f"nobody{uuid.uuid4().hex[:8]}@example.com")
    assert response.status_code == 201
    assert (
        await db_session.scalar(select(func.count()).select_from(Notifications))
        == before
    )


async def test_refused_invitation_creates_no_notification(
    client, db_session, world, make_user
):
    invitee = await make_user()
    email, invitee_id = invitee.email, invitee.id  # the refusal rolls back
    assert (await _invite(client, world, email)).status_code == 201
    again = await _invite(client, world, email)  # already pending
    assert again.status_code == 409
    count = await db_session.scalar(
        select(func.count())
        .select_from(Notifications)
        .where(Notifications.user_id == invitee_id)
    )
    assert count == 1


async def test_ownership_transfer_notifies_the_new_owner(client, db_session, world):
    response = await client.post(
        f"/v1/organizations/{world.org_a}/ownership-transfers",
        json={
            "target_user_id": str(world.users["member"]),
            "previous_owner": "keep_owner",
        },
        headers=_headers(world, "owner"),
    )
    assert response.status_code == 200, response.text
    page = (await client.get(LIST, headers=_headers(world, "member"))).json()
    [item] = page["items"]
    assert item["kind"] == "ownership.received"
    assert item["organization"]["id"] == str(world.org_a)


# ───────────────────────── reading, isolation ─────────────────────────
async def _note(db_session, user_id, org_id=None, kind="ownership.received"):
    note_id = await service.notify(
        db_session, user_id=user_id, kind=kind, organization_id=org_id
    )
    await db_session.commit()
    return note_id


async def test_anonymous_is_refused(client):
    for method, path in (
        ("GET", LIST),
        ("GET", COUNT),
        ("POST", READ_ALL),
        ("GET", PREFS),
    ):
        response = await client.request(method, path)
        assert response.status_code == 401


async def test_another_users_notification_is_invisible_and_unmarkable(
    client, db_session, world
):
    mine = await _note(db_session, world.users["owner"], world.org_a)
    response = await client.post(
        READ.format(id=mine), headers=_headers(world, "member")
    )
    assert response.status_code == 404
    assert response.json()["code"] == "notification_not_found"
    unknown = await client.post(
        READ.format(id=uuid.uuid4()), headers=_headers(world, "member")
    )
    same = {k: v for k, v in unknown.json().items() if k != "request_id"}
    assert unknown.status_code == 404
    assert same == {k: v for k, v in response.json().items() if k != "request_id"}
    page = (await client.get(LIST, headers=_headers(world, "member"))).json()
    assert page["items"] == [] and page["unread_count"] == 0
    note = await db_session.get(Notifications, mine)
    assert note is not None and note.read_at is None


async def test_notification_about_an_organization_left_is_hidden(
    client, db_session, world
):
    note_id = await _note(db_session, world.users["member"], world.org_a)
    assert (await client.get(COUNT, headers=_headers(world, "member"))).json() == {
        "unread_count": 1
    }
    await db_session.execute(
        delete(Memberships).where(
            Memberships.user_id == world.users["member"],
            Memberships.organization_id == world.org_a,
        )
    )
    await db_session.commit()
    headers = _headers(world, "member")
    assert (await client.get(COUNT, headers=headers)).json() == {"unread_count": 0}
    assert (await client.get(LIST, headers=headers)).json()["items"] == []
    assert (
        await client.post(READ.format(id=note_id), headers=headers)
    ).status_code == 404


async def test_read_is_idempotent_and_read_all_clears(client, db_session, world):
    user = world.users["member"]
    first = await _note(db_session, user, world.org_a)
    await _note(db_session, user, world.org_a)
    headers = _headers(world, "member")
    assert (
        await client.post(READ.format(id=first), headers=headers)
    ).status_code == 204
    read_at = (
        await db_session.get(Notifications, first, populate_existing=True)
    ).read_at  # type: ignore[union-attr]
    assert (
        await client.post(READ.format(id=first), headers=headers)
    ).status_code == 204
    again = (await db_session.get(Notifications, first, populate_existing=True)).read_at  # type: ignore[union-attr]
    assert read_at is not None and again == read_at  # first read time kept
    assert (await client.get(COUNT, headers=headers)).json() == {"unread_count": 1}
    assert (await client.post(READ_ALL, headers=headers)).status_code == 204
    assert (await client.get(COUNT, headers=headers)).json() == {"unread_count": 0}
    unread = (await client.get(LIST, params={"unread": "true"}, headers=headers)).json()
    assert unread["items"] == []


async def test_pagination_is_stable_and_complete(client, db_session, world):
    user = world.users["viewer"]
    ids = {str(await _note(db_session, user, world.org_a)) for _ in range(23)}
    headers = _headers(world, "viewer")
    seen: list[str] = []
    cursor = None
    for _ in range(5):
        params = {"limit": 10, **({"after": cursor} if cursor else {})}
        page = (await client.get(LIST, params=params, headers=headers)).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == 23 and set(seen) == ids
    bad = await client.get(LIST, params={"after": "not-a-cursor"}, headers=headers)
    assert bad.status_code == 400
    assert (
        await client.get(LIST, params={"limit": 51}, headers=headers)
    ).status_code == 422


async def test_unread_count_is_capped(client, db_session, world):
    user = world.users["viewer"]
    for _ in range(service.UNREAD_CAP + 5):
        db_session.add(Notifications(user_id=user, kind="ownership.received", data={}))
    await db_session.commit()
    count = (await client.get(COUNT, headers=_headers(world, "viewer"))).json()
    assert count == {"unread_count": service.UNREAD_CAP}


async def test_notify_accepts_ids_only():
    with pytest.raises(ValueError):
        await service.notify(
            None,
            user_id=uuid.uuid4(),
            kind="invitation.received",
            data={"invitation_id": "a@b.c"},
        )  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await service.notify(
            None, user_id=uuid.uuid4(), kind="invitation.received", data={}
        )  # type: ignore[arg-type]


# ───────────────────────── preferences ─────────────────────────
async def test_preferences_default_update_and_security_is_fixed(
    client, db_session, world
):
    headers = _headers(world, "member")
    prefs = (await client.get(PREFS, headers=headers)).json()
    assert prefs == [
        {"category": "invitations", "email_enabled": True, "editable": True},
        {"category": "security", "email_enabled": True, "editable": False},
        # Phase 4, Step 4.5: decision emails are transactional (PD-11).
        {"category": "verification", "email_enabled": True, "editable": False},
        # Phase 5, Step 5.2: sourcing emails may be turned off.
        {"category": "sourcing", "email_enabled": True, "editable": True},
        # Step 5.3: order emails are transactional.
        {"category": "orders", "email_enabled": True, "editable": False},
        # Account and subscription notices are transactional.
        {"category": "account", "email_enabled": True, "editable": False},
    ]
    updated = await client.put(
        PREFS, json={"category": "invitations", "email_enabled": False}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()[0]["email_enabled"] is False
    assert (
        await service.email_enabled(db_session, world.users["member"], "invitations")
        is False
    )
    assert (
        await service.email_enabled(db_session, world.users["member"], "security")
        is True
    )
    refused = await client.put(
        PREFS, json={"category": "security", "email_enabled": False}, headers=headers
    )
    assert refused.status_code == 422
    extra = await client.put(
        PREFS,
        json={
            "category": "invitations",
            "email_enabled": True,
            "user_id": str(uuid.uuid4()),
        },
        headers=headers,
    )
    assert extra.status_code == 422
    # Another user's preference is untouched.
    assert (
        await service.email_enabled(db_session, world.users["viewer"], "invitations")
        is True
    )


async def test_deleting_a_user_removes_their_notifications(db_session, make_user):
    user = await make_user()
    await _note(db_session, user.id)
    await db_session.execute(delete(Users).where(Users.id == user.id))
    await db_session.commit()
    remaining = await db_session.scalar(
        select(func.count())
        .select_from(Notifications)
        .where(Notifications.user_id == user.id)
    )
    assert remaining == 0
