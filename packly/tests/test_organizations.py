"""Organization endpoints (Phase 2 Step 2.4; plan 1.3, 4.1, 4.3 items 1, 3, 7, 9).

The permission matrix is data (``MATRIX``). Every route is called as owner,
member and viewer of organization A, as the owner of another organization B,
as a staff owner, anonymously, and for an organization that does not exist.
For every refused write the database is unchanged (row snapshot and audit
count). Per-user limit keys created in the test Redis are deleted afterwards.
"""

import uuid
from dataclasses import dataclass

import jwt
import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import func, select, update

from packly.core import user_limits as ul
from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.redis import redis_client
from packly.core.security import create_access_token
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer

ACTORS = ("owner", "member", "viewer", "outsider", "staff", "anonymous")


@dataclass
class World:
    org_a: uuid.UUID
    org_b: uuid.UUID
    staff_org: uuid.UUID
    users: dict[str, uuid.UUID]
    tokens: dict[str, str]


@pytest.fixture
async def limit_users():
    """User ids whose organization-creation limit keys are removed afterwards."""
    users: list[uuid.UUID] = []
    yield users
    keys = [
        k
        for u in users
        for k in ul.keys_for(ul.ORGANIZATION_CREATE_ACTION, u, ul.ORGANIZATION_CREATE)
    ]
    if keys:
        await redis_client.delete(*keys)
    for u in users:
        assert [k async for k in redis_client.scan_iter(match=f"*{u}*")] == []


async def _org(db, name: str, org_type: OrgType = OrgType.buyer) -> uuid.UUID:
    if org_type is OrgType.staff:
        existing = await db.scalar(
            select(Organizations.id).where(Organizations.type == OrgType.staff)
        )
        if existing is not None:
            return existing
    org = Organizations(name=name, type=org_type, address="Cairo")
    db.add(org)
    await db.flush()
    return org.id


@pytest.fixture
async def world(db_session, make_user) -> World:
    org_a = await _org(db_session, f"A {uuid.uuid4().hex[:6]}")
    org_b = await _org(db_session, f"B {uuid.uuid4().hex[:6]}", OrgType.factory)
    staff_org = await _org(db_session, "Packly staff", OrgType.staff)
    users: dict[str, uuid.UUID] = {}
    tokens: dict[str, str] = {}
    placement = {
        "owner": (org_a, MembershipType.owner),
        "member": (org_a, MembershipType.member),
        "viewer": (org_a, MembershipType.viewer),
        "outsider": (org_b, MembershipType.owner),
        "staff": (staff_org, MembershipType.owner),
    }
    for actor, (org_id, role) in placement.items():
        user = await make_user()
        db_session.add(Memberships(user_id=user.id, organization_id=org_id, role=role))
        users[actor] = user.id
    await db_session.commit()
    for actor, user_id in users.items():
        tokens[actor] = (await SessionService(db_session).login(user_id)).access_token
    return World(org_a, org_b, staff_org, users, tokens)


def _headers(world: World, actor: str) -> dict[str, str]:
    return {} if actor == "anonymous" else bearer(world.tokens[actor])


async def _snapshot(db, org_id: uuid.UUID):
    row = (
        await db.execute(
            select(
                Organizations.name,
                Organizations.address,
                Organizations.type,
                Organizations.verified,
                Organizations.updated_at,
            ).where(Organizations.id == org_id)
        )
    ).one_or_none()
    events = await db.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.organization_id == org_id)
    )
    return row, events


# ───────────── permission matrix (plan 4.1, 4.3 item 1) ─────────────
# (method, path, body) -> expected status per actor, on organization A.
MATRIX: dict[tuple[str, str], dict[str, int]] = {
    ("GET", "/v1/organizations/{org}"): {
        "owner": 200,
        "member": 200,
        "viewer": 200,
        "outsider": 404,
        "staff": 404,
        "anonymous": 401,
    },
    ("PATCH", "/v1/organizations/{org}"): {
        "owner": 200,
        "member": 403,
        "viewer": 403,
        "outsider": 404,
        "staff": 404,
        "anonymous": 401,
    },
}
BODIES = {"PATCH": {"name": "Renamed by matrix", "address": None}}
CASES = [
    (method, path, actor, expected)
    for (method, path), row in MATRIX.items()
    for actor, expected in row.items()
]


def test_matrix_covers_every_actor_and_org_route():
    assert all(set(row) == set(ACTORS) for row in MATRIX.values())
    from tests.characterization.test_char_routes import ROUTES
    from tests.test_invitations import INVITATION_ROUTES
    from tests.test_members import MEMBER_ROUTES

    org_routes = {
        (
            m,
            p.replace("{org_id}", "{org}")
            .replace("{user_id}", "{user}")
            .replace("{invitation_id}", "{invitation}"),
        )
        for (m, p), access in ROUTES.items()
        if access.startswith("org_")
    }
    # Steps 2.5 and 2.6: the member and invitation routes have their own
    # matrices (tests/test_members.py, tests/test_invitations.py).
    assert org_routes == set(MATRIX) | MEMBER_ROUTES | INVITATION_ROUTES


@pytest.mark.parametrize(("method", "path", "actor", "expected"), CASES)
async def test_permission_matrix(
    client, db_session, world, method, path, actor, expected
):
    before = await _snapshot(db_session, world.org_a)
    r = await client.request(
        method,
        path.format(org=world.org_a),
        json=BODIES.get(method),
        headers=_headers(world, actor),
    )
    assert r.status_code == expected, r.text
    if expected >= 400:
        assert (
            r.json()["code"]
            == {
                401: "unauthorized",
                403: "forbidden",
                404: "not_found",
            }[expected]
        )
        assert await _snapshot(db_session, world.org_a) == before
    elif method == "GET":
        body = r.json()
        assert body["organization"]["id"] == str(world.org_a)
        assert body["role"] == actor
        assert body["member_count"] == 3


@pytest.mark.parametrize("method", ["GET", "PATCH"])
async def test_unknown_and_foreign_ids_answer_the_same(
    client, db_session, world, method
):
    """A non-member cannot tell an existing organization from a missing one.
    The staff organization: a non-member gets the same 404; its own members
    may READ it since Step 2.7 (S4, the staff team screens) but never edit
    it (PATCH stays 404)."""
    body = BODIES.get(method)
    foreign = await client.request(
        method,
        f"/v1/organizations/{world.org_b}",
        json=body,
        headers=_headers(world, "owner"),
    )
    missing = await client.request(
        method,
        f"/v1/organizations/{uuid.uuid4()}",
        json=body,
        headers=_headers(world, "owner"),
    )
    staff_by_tenant_owner = await client.request(
        method,
        f"/v1/organizations/{world.staff_org}",
        json=body,
        headers=_headers(world, "owner"),
    )
    staff_by_staff_owner = await client.request(
        method,
        f"/v1/organizations/{world.staff_org}",
        json=body,
        headers=_headers(world, "staff"),
    )
    refused = [foreign, missing, staff_by_tenant_owner]
    if method == "PATCH":
        refused.append(staff_by_staff_owner)
    else:
        assert staff_by_staff_owner.status_code == 200
        assert staff_by_staff_owner.json()["organization"]["type"] == "staff"
    for r in refused:
        assert r.status_code == 404
        assert {k: v for k, v in r.json().items() if k != "request_id"} == {
            "code": "not_found",
            "message": "organization not found",
            "details": None,
        }


async def test_forged_owner_claim_is_ignored(client, db_session, world):
    """4.2: a correctly signed, live token whose claims say ``owner`` of A
    gives a viewer nothing more."""
    session = await SessionService(db_session).login(world.users["viewer"])
    claims = jwt.decode(
        create_access_token(world.users["viewer"], session.session_id),
        options={"verify_signature": False},
    )
    claims.update(org=str(world.org_a), role="owner")
    forged = jwt.encode(
        claims, get_settings().jwt_secret_key.get_secret_value(), algorithm="HS256"
    )
    before = await _snapshot(db_session, world.org_a)
    r = await client.patch(
        f"/v1/organizations/{world.org_a}",
        json={"name": "Hijacked"},
        headers=bearer(forged),
    )
    assert r.status_code == 403
    assert await _snapshot(db_session, world.org_a) == before


async def test_role_change_applies_to_the_next_request(client, db_session, world):
    """Fix E: the same token, after demotion, gets 403; after removal, 404."""
    url = f"/v1/organizations/{world.org_a}"
    headers = _headers(world, "owner")
    assert (await client.get(url, headers=headers)).json()["role"] == "owner"
    await db_session.execute(
        update(Memberships)
        .where(
            Memberships.user_id == world.users["owner"],
            Memberships.organization_id == world.org_a,
        )
        .values(role=MembershipType.viewer)
    )
    await db_session.commit()
    assert (
        await client.patch(url, json={"name": "x"}, headers=headers)
    ).status_code == 403
    await db_session.execute(
        Memberships.__table__.delete().where(
            Memberships.user_id == world.users["owner"],
            Memberships.organization_id == world.org_a,
        )
    )
    await db_session.commit()
    assert (await client.get(url, headers=headers)).status_code == 404


# ───────────── update ─────────────
async def _events(db, org_id, action):
    return list(
        (
            await db.execute(
                select(AuditEvents).where(
                    AuditEvents.organization_id == org_id, AuditEvents.action == action
                )
            )
        ).scalars()
    )


async def test_owner_update_writes_one_audit_event_with_field_names_only(
    client, db_session, world
):
    r = await client.patch(
        f"/v1/organizations/{world.org_a}",
        json={"name": "  New Name  ", "address": None},
        headers=_headers(world, "owner"),
    )
    assert r.status_code == 200
    org = r.json()["organization"]
    assert (org["name"], org["address"]) == ("New Name", None)
    assert r.headers["Cache-Control"] == "no-store"
    [event] = await _events(db_session, world.org_a, "organization.updated")
    assert event.actor_user_id == world.users["owner"]
    assert event.target_id == world.org_a
    assert event.event_metadata == {"fields": ["address", "name"]}
    assert "New Name" not in str(event.event_metadata)


async def test_update_without_a_real_change_writes_nothing(client, db_session, world):
    name = (
        await client.get(
            f"/v1/organizations/{world.org_a}", headers=_headers(world, "owner")
        )
    ).json()["organization"]["name"]
    before = await _snapshot(db_session, world.org_a)
    r = await client.patch(
        f"/v1/organizations/{world.org_a}",
        json={"name": name, "address": "Cairo"},
        headers=_headers(world, "owner"),
    )
    assert r.status_code == 200
    assert await _snapshot(db_session, world.org_a) == before


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": None},
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {"address": "x" * 201},
        {"type": "factory"},
        {"verified": True},
        {"name": "ok", "id": str(uuid.uuid4())},
    ],
)
async def test_invalid_updates_are_422_and_change_nothing(
    client, db_session, world, body
):
    before = await _snapshot(db_session, world.org_a)
    r = await client.patch(
        f"/v1/organizations/{world.org_a}", json=body, headers=_headers(world, "owner")
    )
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert await _snapshot(db_session, world.org_a) == before


# ───────────── create ─────────────
async def test_create_makes_the_caller_owner_and_audits(
    client, db_session, make_user, sign_in, limit_users
):
    user = await make_user()
    limit_users.append(user.id)
    token = (await sign_in(user)).access_token
    r = await client.post(
        "/v1/organizations",
        json={"name": " مصنع النور ", "type": "factory"},
        headers=bearer(token),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    org = body["organization"]
    assert (org["name"], org["type"], org["address"], org["verified"]) == (
        "مصنع النور",
        "factory",
        None,
        False,
    )
    assert (body["role"], body["member_count"]) == ("owner", 1)
    org_id = uuid.UUID(org["id"])
    [event] = await _events(db_session, org_id, "organization.created")
    assert (event.actor_user_id, event.target_id) == (user.id, org_id)
    assert event.event_metadata == {"type": "factory"}
    me = (await client.get("/v1/me", headers=bearer(token))).json()
    assert [m["organization"]["id"] for m in me["memberships"]] == [str(org_id)]
    assert me["memberships"][0]["role"] == "owner"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "type": "staff"},
        {"name": "x", "type": "buyer", "verified": True},
        {"name": "x", "type": "buyer", "owner_id": str(uuid.uuid4())},
        {"name": "x"},
        {"type": "buyer"},
        {"name": "", "type": "buyer"},
        {"name": "x", "type": "buyer", "address": ""},
    ],
)
async def test_invalid_creations_are_422_and_create_nothing(
    client, db_session, make_user, sign_in, body
):
    user = await make_user()
    token = (await sign_in(user)).access_token
    before = await db_session.scalar(select(func.count()).select_from(Organizations))
    r = await client.post("/v1/organizations", json=body, headers=bearer(token))
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert (
        await db_session.scalar(select(func.count()).select_from(Organizations))
        == before
    )
    # Validation happens before the limit: nothing was counted.
    keys = ul.keys_for(ul.ORGANIZATION_CREATE_ACTION, user.id, ul.ORGANIZATION_CREATE)
    assert await redis_client.exists(*keys) == 0


async def _owned(db, user_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(Memberships)
        .where(Memberships.user_id == user_id)
    )


async def test_sixth_creation_in_an_hour_is_429_with_retry_after(
    client, db_session, make_user, sign_in, limit_users
):
    user = await make_user()
    limit_users.append(user.id)
    token = (await sign_in(user)).access_token
    for i in range(5):
        r = await client.post(
            "/v1/organizations",
            json={"name": f"Org {i}", "type": "factory"},
            headers=bearer(token),
        )
        assert r.status_code == 201
    r = await client.post(
        "/v1/organizations",
        json={"name": "Org 6", "type": "factory"},
        headers=bearer(token),
    )
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert 1 <= int(r.headers["Retry-After"]) <= 3600
    assert await _owned(db_session, user.id) == 5
    events = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(
            AuditEvents.actor_user_id == user.id,
            AuditEvents.action == "organization.created",
        )
    )
    assert events == 5


@pytest.mark.parametrize(
    ("first", "second", "status"),
    [
        ("buyer", "buyer", 409),
        ("buyer", "factory", 409),
        ("factory", "buyer", 409),
        ("factory", "factory", 201),
    ],
)
async def test_a_brand_owner_has_one_organization(
    client, db_session, make_user, sign_in, limit_users, first, second, status
):
    user = await make_user()
    user_id = user.id  # the refusal rolls back and expires the object
    limit_users.append(user_id)
    token = (await sign_in(user)).access_token
    codes = []
    for org_type in (first, second):
        r = await client.post(
            "/v1/organizations",
            json={"name": "x", "type": org_type},
            headers=bearer(token),
        )
        codes.append(r.status_code)
    assert codes == [201, status]
    if status == 409:
        assert r.json()["code"] == "one_organization_only"
    assert await _owned(db_session, user_id) == (2 if status == 201 else 1)


@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_being_invited_elsewhere_does_not_block_creation(
    client, db_session, make_user, sign_in, limit_users, role
):
    user = await make_user()
    limit_users.append(user.id)
    org_id = await _org(db_session, "Another brand")
    db_session.add(Memberships(user_id=user.id, organization_id=org_id, role=role))
    await db_session.commit()
    token = (await sign_in(user)).access_token
    r = await client.post(
        "/v1/organizations",
        json={"name": "x", "type": "buyer"},
        headers=bearer(token),
    )
    assert r.status_code == 201, r.text


async def test_limit_store_unavailable_is_503_and_creates_nothing(
    client, db_session, make_user, sign_in, monkeypatch
):
    async def down(*args, **kwargs):
        raise RedisError("down")

    monkeypatch.setattr(ul, "consume", down)
    user = await make_user()
    token = (await sign_in(user)).access_token
    r = await client.post(
        "/v1/organizations", json={"name": "x", "type": "buyer"}, headers=bearer(token)
    )
    assert r.status_code == 503
    assert r.json()["code"] == "service_unavailable"
    assert await _owned(db_session, user.id) == 0


async def test_per_ip_limit_runs_before_any_work_on_create(
    client, db_session, make_user, sign_in, monkeypatch
):
    """POST /v1/organizations carries the shared per-IP limit (10/minute,
    plan O4) besides the per-user budget; a refusal there creates nothing and
    spends none of the user's budget. slowapi's storage check is replaced by a
    recorder, as for the auth endpoints, so no Redis key is written."""
    from packly.core.ratelimit import limiter
    from packly.modules.identity import organizations_router

    assert organizations_router.limiter is limiter
    [registered] = limiter._route_limits[
        f"{organizations_router.__name__}.create_organization"
    ]
    assert str(registered.limit) == "10 per 1 minute"

    calls = 0

    def refuse(request, endpoint_func, in_middleware):
        nonlocal calls
        calls += 1
        raise HTTPException(status_code=429, detail="recorded limiter check")

    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(limiter, "_check_request_limit", refuse)
    user = await make_user()
    token = (await sign_in(user)).access_token
    r = await client.post(
        "/v1/organizations", json={"name": "x", "type": "buyer"}, headers=bearer(token)
    )
    assert r.status_code == 429
    assert calls == 1
    assert await _owned(db_session, user.id) == 0
    keys = ul.keys_for(ul.ORGANIZATION_CREATE_ACTION, user.id, ul.ORGANIZATION_CREATE)
    assert await redis_client.exists(*keys) == 0


# ───────────── list mine ─────────────
async def test_list_returns_only_my_organizations_with_pagination(
    client, db_session, world
):
    """Scoped to the caller (plan 1.7 exception): never another user's, never
    the staff organization."""
    owner = world.users["owner"]
    extra = []
    for i in range(3):
        org_id = await _org(db_session, f"Mine {i}")
        db_session.add(
            Memberships(user_id=owner, organization_id=org_id, role="viewer")
        )
        await db_session.flush()
        extra.append(org_id)
    db_session.add(
        Memberships(user_id=owner, organization_id=world.staff_org, role="viewer")
    )
    await db_session.commit()

    seen: list[tuple[str, str]] = []
    after = None
    for _ in range(5):
        params = {"limit": 2, **({"after": after} if after else {})}
        r = await client.get(
            "/v1/organizations", params=params, headers=_headers(world, "owner")
        )
        assert r.status_code == 200
        page = r.json()
        seen += [(i["organization"]["id"], i["role"]) for i in page["items"]]
        after = page["next_cursor"]
        if after is None:
            break
    assert seen == [(str(world.org_a), "owner")] + [(str(o), "viewer") for o in extra]


async def test_list_rejects_a_bad_cursor_and_limits(client, world):
    headers = _headers(world, "owner")
    assert (
        await client.get("/v1/organizations?after=nope", headers=headers)
    ).status_code == 400
    for limit in (0, 101):
        r = await client.get(f"/v1/organizations?limit={limit}", headers=headers)
        assert r.status_code == 422
