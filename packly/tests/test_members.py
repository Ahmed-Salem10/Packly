"""Step 2.5.2: member endpoints (design 8, 9, 11, 13; tests in 15.2).

The permission matrix is data (``MEMBER_MATRIX``), called as every actor of
the 2.4 ``world`` (owner, member and viewer of A, owner of B, staff owner,
anonymous). A fourth user ``m2`` (member of A) is the "other" target. For
every refusal A's membership snapshot and audit count are unchanged.
"""

import re
import uuid

import jwt
import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import func, select

from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.security import create_access_token
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
)
from packly.modules.identity.schemas import OwnershipTransferCreate
from packly.modules.identity.service import IdentityService
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer
from tests.test_organizations import ACTORS, World, _headers, world  # noqa: F401

ORG = "/v1/organizations/{org}"
MEMBERS = ORG + "/members"
MEMBER = ORG + "/members/{user}"
TRANSFER = ORG + "/ownership-transfers"


@pytest.fixture
async def team(db_session, world: World, make_user) -> World:  # noqa: F811
    """The 2.4 world plus ``m2``, a second member of A (the "other" target)."""
    m2 = await make_user()
    db_session.add(
        Memberships(
            user_id=m2.id, organization_id=world.org_a, role=MembershipType.member
        )
    )
    await db_session.commit()
    world.users["m2"] = m2.id
    world.tokens["m2"] = (await SessionService(db_session).login(m2.id)).access_token
    return world


async def _snapshot(db, org_id):
    rows = await db.execute(
        select(Memberships.user_id, Memberships.role).where(
            Memberships.organization_id == org_id
        )
    )
    members = {(r.user_id, MembershipType(r.role).value) for r in rows}
    events = await db.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.organization_id == org_id)
    )
    return members, events


async def _events(db, org_id) -> list:
    rows = await db.execute(
        select(
            AuditEvents.action,
            AuditEvents.actor_user_id,
            AuditEvents.organization_id,
            AuditEvents.target_type,
            AuditEvents.target_id,
            AuditEvents.target_user_id,
            AuditEvents.request_id,
            AuditEvents.event_metadata,
        )
        .where(
            AuditEvents.organization_id == org_id,
            AuditEvents.action != "organization.created",
        )
        .order_by(AuditEvents.occurred_at, AuditEvents.id)
    )
    return list(rows.all())


def _owners(members) -> set[uuid.UUID]:
    return {u for u, role in members if role == "owner"}


def _code(r) -> str | None:
    return r.json().get("code") if r.status_code >= 400 else None


# ───────────── permission matrix (design 9.1) ─────────────
# (method, path, target) -> {actor: (status, code)} on organization A.
# target: "other" = m2, "self" = the caller, None = no user in the path.
OK = None
MEMBER_MATRIX: dict[tuple[str, str, str | None], dict[str, tuple[int, str | None]]] = {
    ("GET", MEMBERS, None): {
        "owner": (200, OK),
        "member": (200, OK),
        "viewer": (200, OK),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
    ("PATCH", MEMBER, "other"): {
        "owner": (200, OK),
        "member": (403, "forbidden"),
        "viewer": (403, "forbidden"),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
    ("PATCH", MEMBER, "self"): {
        "owner": (409, "last_owner"),  # the world's owner is the sole owner
        "member": (403, "forbidden"),
        "viewer": (403, "forbidden"),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
    ("DELETE", MEMBER, "other"): {
        "owner": (204, OK),
        "member": (403, "forbidden"),
        "viewer": (403, "forbidden"),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
    ("DELETE", MEMBER, "self"): {
        "owner": (409, "last_owner"),
        "member": (204, OK),
        "viewer": (204, OK),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
    ("POST", TRANSFER, None): {
        "owner": (200, OK),
        "member": (403, "forbidden"),
        "viewer": (403, "forbidden"),
        "outsider": (404, "not_found"),
        "staff": (404, "not_found"),
        "anonymous": (401, "unauthorized"),
    },
}
# Route keys as in ROUTES (``{org_id}`` -> ``{org}``, ``{user_id}`` -> ``{user}``).
MEMBER_ROUTES = {(method, path) for method, path, _ in MEMBER_MATRIX}
MEMBER_CASES = [
    (method, path, target, actor, expected)
    for (method, path, target), row in MEMBER_MATRIX.items()
    for actor, expected in row.items()
]


def _url(w: World, path: str, target: str | None, actor: str) -> str:
    if target == "other":
        user = w.users["m2"]
    elif target == "self":
        user = w.users.get(actor, uuid.uuid4())
    else:
        user = uuid.uuid4()
    return path.format(org=w.org_a, user=user)


def _body(method: str, path: str, w: World) -> dict | None:
    if method == "PATCH":
        return {"role": "viewer"}
    if path == TRANSFER:
        return {"target_user_id": str(w.users["m2"]), "previous_owner": "member"}
    return None


def test_member_matrix_covers_every_actor():
    assert all(set(row) == set(ACTORS) for row in MEMBER_MATRIX.values())


@pytest.mark.parametrize(
    ("method", "path", "target", "actor", "expected"), MEMBER_CASES
)
async def test_member_permission_matrix(
    client, db_session, team, method, path, target, actor, expected
):
    before = await _snapshot(db_session, team.org_a)
    r = await client.request(
        method,
        _url(team, path, target, actor),
        json=_body(method, path, team),
        headers=_headers(team, actor),
    )
    status, code = expected
    assert r.status_code == status, r.text
    assert _code(r) == code
    if status >= 400:
        assert await _snapshot(db_session, team.org_a) == before
    else:
        assert r.headers["Cache-Control"] == "no-store"


# ───────────── transfer outcomes (design 8.4 table) ─────────────
async def _add(db, w: World, name: str, role: MembershipType, make_user):
    user = await make_user()
    db.add(Memberships(user_id=user.id, organization_id=w.org_a, role=role))
    await db.commit()
    w.users[name] = user.id
    return user.id


@pytest.mark.parametrize("target_role", [MembershipType.member, MembershipType.viewer])
@pytest.mark.parametrize("previous", ["keep_owner", "member", "viewer"])
async def test_transfer_to_member_or_viewer(
    client, db_session, team, make_user, target_role, previous
):
    target = await _add(db_session, team, "t", target_role, make_user)
    owner = team.users["owner"]
    r = await client.post(
        TRANSFER.format(org=team.org_a),
        json={"target_user_id": str(target), "previous_owner": previous},
        headers=_headers(team, "owner"),
    )
    assert r.status_code == 200, r.text
    caller_role = "owner" if previous == "keep_owner" else previous
    body = r.json()
    assert set(body) == {"target", "previous_owner"}
    assert body["target"]["user"]["id"] == str(target)
    assert body["target"]["role"] == "owner"
    assert body["previous_owner"]["user"]["id"] == str(owner)
    assert body["previous_owner"]["role"] == caller_role
    members, _ = await _snapshot(db_session, team.org_a)
    assert (target, "owner") in members and (owner, caller_role) in members
    [ev] = await _events(db_session, team.org_a)
    assert ev.action == "ownership.transferred"
    assert ev.event_metadata == {"previous_owner_role": caller_role}
    assert ev.target_user_id == target


async def test_transfer_to_co_owner_with_keep_owner_is_409(
    client, db_session, team, make_user
):
    b = await _add(db_session, team, "b", MembershipType.owner, make_user)
    before = await _snapshot(db_session, team.org_a)
    r = await client.post(
        TRANSFER.format(org=team.org_a),
        json={"target_user_id": str(b), "previous_owner": "keep_owner"},
        headers=_headers(team, "owner"),
    )
    assert (r.status_code, _code(r)) == (409, "already_owner")
    assert await _snapshot(db_session, team.org_a) == before


@pytest.mark.parametrize("how", ["transfer", "promote"])
async def test_a_brand_owner_cannot_be_given_a_second_organization(
    client, db_session, team, make_user, how
):
    b = await _add(db_session, team, "b", MembershipType.member, make_user)
    own = Organizations(name="Own brand", type="buyer")
    db_session.add(own)
    await db_session.flush()
    db_session.add(
        Memberships(user_id=b, organization_id=own.id, role=MembershipType.owner)
    )
    await db_session.commit()
    before = await _snapshot(db_session, team.org_a)
    if how == "transfer":
        r = await client.post(
            TRANSFER.format(org=team.org_a),
            json={"target_user_id": str(b), "previous_owner": "member"},
            headers=_headers(team, "owner"),
        )
    else:
        r = await client.patch(
            f"/v1/organizations/{team.org_a}/members/{b}",
            json={"role": "owner"},
            headers=_headers(team, "owner"),
        )
    assert (r.status_code, _code(r)) == (409, "member_owns_organization")
    assert await _snapshot(db_session, team.org_a) == before


@pytest.mark.parametrize("previous", ["member", "viewer"])
async def test_transfer_to_co_owner_steps_down(
    client, db_session, team, make_user, previous
):
    b = await _add(db_session, team, "b", MembershipType.owner, make_user)
    r = await client.post(
        TRANSFER.format(org=team.org_a),
        json={"target_user_id": str(b), "previous_owner": previous},
        headers=_headers(team, "owner"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["previous_owner"]["role"] == previous
    members, _ = await _snapshot(db_session, team.org_a)
    assert _owners(members) == {b}
    assert [e.action for e in await _events(db_session, team.org_a)] == [
        "ownership.transferred"
    ]


@pytest.mark.parametrize("previous", ["keep_owner", "member", "viewer"])
async def test_transfer_to_self_is_409(client, db_session, team, previous):
    before = await _snapshot(db_session, team.org_a)
    r = await client.post(
        TRANSFER.format(org=team.org_a),
        json={"target_user_id": str(team.users["owner"]), "previous_owner": previous},
        headers=_headers(team, "owner"),
    )
    assert (r.status_code, _code(r)) == (409, "self_transfer")
    assert await _snapshot(db_session, team.org_a) == before


# ───────────── guessed ids (plan 4.3 item 2) ─────────────
def _strip(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "request_id"}


async def test_foreign_and_unknown_targets_are_the_same_member_not_found(
    client, db_session, team
):
    """Under A's path, B's member and an unknown id answer identically, and
    neither organization changes."""
    before_a = await _snapshot(db_session, team.org_a)
    before_b = await _snapshot(db_session, team.org_b)
    headers = _headers(team, "owner")
    for target in (team.users["outsider"], uuid.uuid4()):
        responses = [
            await client.patch(
                MEMBER.format(org=team.org_a, user=target),
                json={"role": "viewer"},
                headers=headers,
            ),
            await client.delete(
                MEMBER.format(org=team.org_a, user=target), headers=headers
            ),
            await client.post(
                TRANSFER.format(org=team.org_a),
                json={"target_user_id": str(target), "previous_owner": "member"},
                headers=headers,
            ),
        ]
        for r in responses:
            assert r.status_code == 404
            assert _strip(r.json()) == {
                "code": "member_not_found",
                "message": "member not found",
                "details": None,
            }
    assert await _snapshot(db_session, team.org_a) == before_a
    assert await _snapshot(db_session, team.org_b) == before_b


async def test_outsider_unknown_and_staff_orgs_answer_the_same_not_found(
    client, db_session, team
):
    """A foreign, a missing, and (for a non-staff caller) the staff
    organization all answer the same 404 on every member route. Since Step
    2.7 (U8) the staff organization's own members reach these routes:
    ``tests/test_staff_team.py``."""
    cases = [
        (team.org_b, "owner"),
        (uuid.uuid4(), "owner"),
        (team.staff_org, "owner"),
    ]
    staff_before = await _snapshot(db_session, team.staff_org)
    for org, actor in cases:
        headers = _headers(team, actor)
        target = team.users["staff"] if org == team.staff_org else team.users["m2"]
        responses = [
            await client.get(MEMBERS.format(org=org), headers=headers),
            await client.patch(
                MEMBER.format(org=org, user=target),
                json={"role": "viewer"},
                headers=headers,
            ),
            await client.delete(MEMBER.format(org=org, user=target), headers=headers),
            await client.delete(
                MEMBER.format(org=org, user=team.users[actor]), headers=headers
            ),
            await client.post(
                TRANSFER.format(org=org),
                json={"target_user_id": str(target), "previous_owner": "member"},
                headers=headers,
            ),
        ]
        for r in responses:
            assert r.status_code == 404, r.text
            assert _strip(r.json()) == {
                "code": "not_found",
                "message": "organization not found",
                "details": None,
            }
    assert await _snapshot(db_session, team.staff_org) == staff_before


# ───────────── revocation (fix E) ─────────────
async def test_removed_member_gets_404_next_request_but_keeps_identity(
    client, db_session, team
):
    m2 = _headers(team, "m2")
    assert (
        await client.get(MEMBERS.format(org=team.org_a), headers=m2)
    ).status_code == 200
    # m2 also owns another organization.
    other = await client.post(
        "/v1/organizations", json={"name": "M2 Co", "type": "buyer"}, headers=m2
    )
    assert other.status_code == 201
    other_id = other.json()["organization"]["id"]

    r = await client.delete(
        MEMBER.format(org=team.org_a, user=team.users["m2"]),
        headers=_headers(team, "owner"),
    )
    assert r.status_code == 204

    after = await client.get(MEMBERS.format(org=team.org_a), headers=m2)
    assert (after.status_code, _code(after)) == (404, "not_found")
    assert (await client.get("/v1/me", headers=m2)).status_code == 200
    assert (
        await client.get(f"/v1/organizations/{other_id}", headers=m2)
    ).status_code == 200


async def test_demoted_owner_gets_403_on_the_next_owner_request(
    client, db_session, team, make_user
):
    b = await _add(db_session, team, "b", MembershipType.owner, make_user)
    b_token = (await SessionService(db_session).login(b)).access_token
    r = await client.patch(
        MEMBER.format(org=team.org_a, user=team.users["owner"]),
        json={"role": "member"},
        headers=bearer(b_token),
    )
    assert r.status_code == 200
    again = await client.patch(
        MEMBER.format(org=team.org_a, user=team.users["m2"]),
        json={"role": "viewer"},
        headers=_headers(team, "owner"),
    )
    assert (again.status_code, _code(again)) == (403, "forbidden")


async def test_forged_owner_claim_on_member_routes_is_ignored(client, db_session, team):
    session = await SessionService(db_session).login(team.users["viewer"])
    claims = jwt.decode(
        create_access_token(team.users["viewer"], session.session_id),
        options={"verify_signature": False},
    )
    claims.update(org=str(team.org_a), role="owner")
    forged = jwt.encode(
        claims, get_settings().jwt_secret_key.get_secret_value(), algorithm="HS256"
    )
    before = await _snapshot(db_session, team.org_a)
    r = await client.patch(
        MEMBER.format(org=team.org_a, user=team.users["m2"]),
        json={"role": "owner"},
        headers=bearer(forged),
    )
    assert r.status_code == 403
    assert await _snapshot(db_session, team.org_a) == before


# ───────────── validation (owner caller) ─────────────
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", MEMBER, {"role": "viewer", "user_id": "x"}),
        ("PATCH", MEMBER, {"role": "viewer", "organization_id": "x"}),
        ("PATCH", MEMBER, {"role": "admin"}),
        ("PATCH", MEMBER, {}),
        ("POST", TRANSFER, {"previous_owner": "member"}),
        ("POST", TRANSFER, {"target_user_id": "{m2}"}),
        ("POST", TRANSFER, {"target_user_id": "{m2}", "previous_owner": "owner"}),
        (
            "POST",
            TRANSFER,
            {"target_user_id": "{m2}", "previous_owner": "member", "role": "owner"},
        ),
    ],
)
async def test_invalid_bodies_are_422_and_change_nothing(
    client, db_session, team, method, path, body
):
    body = {k: (str(team.users["m2"]) if v == "{m2}" else v) for k, v in body.items()}
    before = await _snapshot(db_session, team.org_a)
    r = await client.request(
        method,
        path.format(org=team.org_a, user=team.users["m2"]),
        json=body,
        headers=_headers(team, "owner"),
    )
    assert (r.status_code, _code(r)) == (422, "validation_error")
    assert await _snapshot(db_session, team.org_a) == before


async def test_list_rejects_bad_limits_and_cursor(client, team):
    headers = _headers(team, "owner")
    url = MEMBERS.format(org=team.org_a)
    for limit in (0, 101):
        r = await client.get(url, params={"limit": limit}, headers=headers)
        assert (r.status_code, _code(r)) == (422, "validation_error")
    r = await client.get(url, params={"after": "not-a-cursor"}, headers=headers)
    assert (r.status_code, _code(r)) == (400, "invalid_cursor")


# ───────────── list shape and pagination ─────────────
async def test_list_pages_with_exact_fields_and_no_phone(client, db_session, team):
    headers = _headers(team, "viewer")
    url = MEMBERS.format(org=team.org_a)
    seen: list[str] = []
    after = None
    while True:
        params: dict = {"limit": 2}
        if after:
            params["after"] = after
        r = await client.get(url, params=params, headers=headers)
        assert r.status_code == 200
        assert r.headers["Cache-Control"] == "no-store"
        body = r.json()
        assert set(body) == {"items", "next_cursor"}
        for item in body["items"]:
            assert set(item) == {"user", "role", "joined_at"}
            assert set(item["user"]) == {"id", "name", "email"}
            seen.append(item["user"]["id"])
        after = body["next_cursor"]
        if after is None:
            break
    expected = {str(team.users[a]) for a in ("owner", "member", "viewer", "m2")}
    assert len(seen) == 4 and set(seen) == expected
    default = await client.get(url, headers=headers)
    assert len(default.json()["items"]) == 4
    assert default.json()["next_cursor"] is None


# ───────────── audit through the API ─────────────
JWT_LIKE = re.compile(r"^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$")


async def test_each_success_writes_exactly_one_event_and_no_refusal_does(
    client, db_session, team
):
    owner = _headers(team, "owner")
    org = team.org_a
    m2 = team.users["m2"]
    member = team.users["member"]

    steps = [
        ("PATCH", MEMBER.format(org=org, user=m2), {"role": "viewer"}, 200),
        ("PATCH", MEMBER.format(org=org, user=m2), {"role": "viewer"}, 200),  # no-op
        ("PATCH", MEMBER.format(org=org, user=m2), {"role": "x"}, 422),
        ("DELETE", MEMBER.format(org=org, user=uuid.uuid4()), None, 404),
        (
            "POST",
            TRANSFER.format(org=org),
            {"target_user_id": str(member), "previous_owner": "keep_owner"},
            200,
        ),
        ("DELETE", MEMBER.format(org=org, user=m2), None, 204),
    ]
    for method, url, body, status in steps:
        r = await client.request(method, url, json=body, headers=owner)
        assert r.status_code == status, r.text
    viewer = _headers(team, "viewer")
    r = await client.delete(
        MEMBER.format(org=org, user=team.users["viewer"]), headers=viewer
    )
    assert r.status_code == 204

    events = await _events(db_session, org)
    assert [e.action for e in events] == [
        "membership.role_changed",
        "ownership.transferred",
        "membership.removed",
        "membership.left",
    ]
    assert [e.event_metadata for e in events] == [
        {"from_role": "member", "to_role": "viewer"},
        {"previous_owner_role": "owner"},
        {"role": "viewer"},
        {"role": "viewer"},
    ]
    assert [e.actor_user_id for e in events] == [
        team.users["owner"],
        team.users["owner"],
        team.users["owner"],
        team.users["viewer"],
    ]
    assert [e.target_user_id for e in events] == [m2, member, m2, team.users["viewer"]]
    for e in events:
        assert e.organization_id == org
        assert e.target_type == "user" and e.target_id == e.target_user_id
        assert e.request_id
        for value in e.event_metadata.values():
            assert "@" not in value
            assert not value.isdigit()
            assert not JWT_LIKE.match(value)


# ───────────── database unavailable ─────────────
@pytest.mark.parametrize(
    ("method", "attr"),
    [
        ("GET", "list_members_page"),
        ("PATCH", "change_member_role"),
        ("DELETE", "remove_member"),
        ("POST", "transfer_ownership"),
    ],
)
async def test_database_unavailable_is_503(
    client, db_session, team, monkeypatch, method, attr
):
    async def down(*args, **kwargs):
        raise sa_exc.OperationalError("SELECT 1", {}, ConnectionError("down"))

    monkeypatch.setattr(IdentityService, attr, down)
    org = team.org_a
    url, body = {
        "GET": (MEMBERS.format(org=org), None),
        "PATCH": (MEMBER.format(org=org, user=team.users["m2"]), {"role": "viewer"}),
        "DELETE": (MEMBER.format(org=org, user=team.users["m2"]), None),
        "POST": (
            TRANSFER.format(org=org),
            {"target_user_id": str(team.users["m2"]), "previous_owner": "member"},
        ),
    }[method]
    r = await client.request(method, url, json=body, headers=_headers(team, "owner"))
    assert (r.status_code, _code(r)) == (503, "service_unavailable")


# ─────────── stale authorization (C5a class): OrgAccess passed, then the
# caller stepped down before the service took the organization lock ───────────
STALE_OWNER_REQUESTS = {
    "transfer": lambda w: (
        "POST",
        f"/v1/organizations/{w.org_a}/ownership-transfers",
        {"target_user_id": str(w.users["viewer"]), "previous_owner": "member"},
    ),
    "change_role": lambda w: (
        "PATCH",
        f"/v1/organizations/{w.org_a}/members/{w.users['viewer']}",
        {"role": "member"},
    ),
    "remove": lambda w: (
        "DELETE",
        f"/v1/organizations/{w.org_a}/members/{w.users['viewer']}",
        None,
    ),
}


@pytest.mark.parametrize("operation", sorted(STALE_OWNER_REQUESTS))
async def test_owner_who_stepped_down_after_the_route_check_is_refused(
    client, db_session, team, monkeypatch, operation
):
    """The route's OrgAccess(owner) read sees the owner; before the service's
    lock, a committed transfer makes them a member. The service must re-check
    under the lock and refuse with 403, changing nothing (design 10.2)."""
    original = IdentityService._lock_member_org
    stepped_down = False

    async def step_down_first(self, org_id):
        nonlocal stepped_down
        if not stepped_down:
            stepped_down = True
            # The concurrent request that committed first: same database, own
            # service; the request under test has passed OrgAccess already.
            await IdentityService(db_session).transfer_ownership(
                team.users["owner"],
                team.org_a,
                OwnershipTransferCreate(
                    target_user_id=team.users["member"], previous_owner="member"
                ),
            )
        await original(self, org_id)

    monkeypatch.setattr(IdentityService, "_lock_member_org", step_down_first)
    method, url, body = STALE_OWNER_REQUESTS[operation](team)
    r = await client.request(method, url, json=body, headers=_headers(team, "owner"))

    assert stepped_down, "the interleaving did not run"
    assert r.status_code == 403, r.text
    assert r.json()["code"] == "forbidden"
    roles = dict(
        (
            await db_session.execute(
                select(Memberships.user_id, Memberships.role).where(
                    Memberships.organization_id == team.org_a
                )
            )
        ).all()
    )
    assert roles == {
        team.users["owner"]: MembershipType.member,
        team.users["member"]: MembershipType.owner,
        team.users["viewer"]: MembershipType.viewer,
        team.users["m2"]: MembershipType.member,
    }
    actions = (
        await db_session.scalars(
            select(AuditEvents.action).where(
                AuditEvents.organization_id == team.org_a,
                AuditEvents.action != "organization.created",
            )
        )
    ).all()
    assert actions == ["ownership.transferred"]  # only the step-down
