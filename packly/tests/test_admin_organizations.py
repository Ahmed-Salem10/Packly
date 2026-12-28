"""Step 2.7: platform staff on tenant organizations (design 3, 4, 8).

Permission matrix (plan 4.1), the directory (not audited), audited
single-organization reads (O6: one event per read, none on 404, nothing
returned when the event cannot be written), verification (staff member and
above, one event per change, none on the same value), and the audit trail.
"""

import uuid
from dataclasses import dataclass

import pytest
import sqlalchemy as sa
from sqlalchemy import func, select, update

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.modules.identity.models import Memberships, MembershipType, Organizations
from packly.modules.identity.sessions import SessionService
from tests import test_organizations
from tests.identity.auth_helpers import bearer
from tests.test_organizations import World

world = test_organizations.world  # the shared 2.4 fixture

ORGS = "/v1/admin/organizations"
ORG = "/v1/admin/organizations/{org}"
MEMBERS = "/v1/admin/organizations/{org}/members"
VERIFY = "/v1/admin/organizations/{org}/verification"
EVENTS = "/v1/admin/audit-events"


@dataclass
class Staff:
    world: World
    tokens: dict[str, str]
    users: dict[str, uuid.UUID]


@pytest.fixture
async def staff(db_session, world, make_user) -> Staff:
    """The 2.4 world plus a staff viewer and a staff member (the world's
    ``staff`` actor is a staff owner)."""
    tokens = {
        "staff_owner": world.tokens["staff"],
        "tenant_owner": world.tokens["owner"],
    }
    users = {"staff_owner": world.users["staff"], "tenant_owner": world.users["owner"]}
    for name, role in (
        ("staff_viewer", MembershipType.viewer),
        ("staff_member", MembershipType.member),
    ):
        user = await make_user()
        db_session.add(
            Memberships(user_id=user.id, organization_id=world.staff_org, role=role)
        )
        users[name] = user.id
    await db_session.commit()
    for name in ("staff_viewer", "staff_member"):
        tokens[name] = (
            await SessionService(db_session).login(users[name])
        ).access_token
    return Staff(world, tokens, users)


def _h(staff: Staff, who: str) -> dict[str, str]:
    return {} if who == "anonymous" else bearer(staff.tokens[who])


async def _events(db, org_id, action) -> list[AuditEvents]:
    return list(
        (
            await db.scalars(
                select(AuditEvents).where(
                    AuditEvents.organization_id == org_id, AuditEvents.action == action
                )
            )
        ).all()
    )


async def _verified(db, org_id) -> bool:
    db.expire_all()
    return await db.scalar(
        select(Organizations.verified).where(Organizations.id == org_id)
    )


# ───────────── permission matrix (plan 4.1) ─────────────
READ = {
    "staff_viewer": 200,
    "staff_member": 200,
    "staff_owner": 200,
    "tenant_owner": 403,
    "anonymous": 401,
}
WRITE = {
    "staff_viewer": 403,
    "staff_member": 200,
    "staff_owner": 200,
    "tenant_owner": 403,
    "anonymous": 401,
}
ROUTES = [
    ("GET", ORGS, READ),
    ("GET", ORG, READ),
    ("GET", MEMBERS, READ),
    ("GET", EVENTS, READ),
    ("PUT", VERIFY, WRITE),
]


@pytest.mark.parametrize("who", list(READ))
@pytest.mark.parametrize(("method", "path", "row"), ROUTES)
async def test_admin_matrix(client, db_session, staff, method, path, row, who):
    org = staff.world.org_a
    before_verified = await _verified(db_session, org)
    r = await client.request(
        method,
        path.format(org=org),
        json={"verified": True} if method == "PUT" else None,
        headers=_h(staff, who),
    )
    assert r.status_code == row[who], r.text
    if r.status_code == 403:
        assert r.json()["code"] == "forbidden"
    if r.status_code >= 400:
        assert await _verified(db_session, org) == before_verified
        assert await _events(db_session, org, "admin.organization.viewed") == []
        assert await _events(db_session, org, "admin.organization.members_viewed") == []
    else:
        assert r.headers["Cache-Control"] == "no-store"


async def test_staff_rights_never_apply_to_tenant_routes(client, staff):
    """A staff owner gets 404 on a tenant's own routes (plan 4.1)."""
    for path in ("/v1/organizations/{org}", "/v1/organizations/{org}/members"):
        r = await client.get(
            path.format(org=staff.world.org_a), headers=_h(staff, "staff_owner")
        )
        assert (r.status_code, r.json()["code"]) == (404, "not_found")


# ───────────── directory ─────────────
async def test_directory_lists_tenants_only_with_filters(client, db_session, staff):
    w = staff.world
    # Phase 4: a factory is verified only through a grant (the database
    # refuses a bare flag); a migrated grant stands in for the workflow.
    grant = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO verification_grants (id, organization_id, kind, granted_seq)"
            " VALUES (:g, :o, 'migrated', 1)"
        ),
        {"g": grant, "o": w.org_b},
    )
    await db_session.execute(
        update(Organizations)
        .where(Organizations.id == w.org_b)
        .values(verified=True, verification_grant_id=grant, verification_seq=1)
    )
    await db_session.commit()
    seen: list[dict] = []
    after = None
    while True:
        params = {"limit": 100, **({"after": after} if after else {})}
        page = (
            await client.get(ORGS, params=params, headers=_h(staff, "staff_viewer"))
        ).json()
        seen += page["items"]
        after = page["next_cursor"]
        if after is None:
            break
    ids = {item["id"] for item in seen}
    assert {str(w.org_a), str(w.org_b)} <= ids
    assert str(w.staff_org) not in ids
    a = next(item for item in seen if item["id"] == str(w.org_a))
    assert a["member_count"] == 3 and a["type"] == "buyer" and a["verified"] is False

    factories = (
        await client.get(
            ORGS,
            params={"type": "factory", "verified": "true", "limit": 100},
            headers=_h(staff, "staff_viewer"),
        )
    ).json()["items"]
    assert str(w.org_b) in {i["id"] for i in factories}
    assert all(i["type"] == "factory" and i["verified"] for i in factories)
    staff_type = await client.get(
        ORGS, params={"type": "staff"}, headers=_h(staff, "staff_viewer")
    )
    assert staff_type.json()["items"] == []
    # The directory is not audited (O6).
    assert await _events(db_session, w.org_a, "admin.organization.viewed") == []


async def test_directory_pages_newest_first_without_overlap(client, staff):
    first = (
        await client.get(ORGS, params={"limit": 1}, headers=_h(staff, "staff_viewer"))
    ).json()
    second = (
        await client.get(
            ORGS,
            params={"limit": 1, "after": first["next_cursor"]},
            headers=_h(staff, "staff_viewer"),
        )
    ).json()
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert first["items"][0]["created_at"] >= second["items"][0]["created_at"]
    bad = await client.get(
        ORGS, params={"after": "nope"}, headers=_h(staff, "staff_viewer")
    )
    assert (bad.status_code, bad.json()["code"]) == (400, "invalid_cursor")


# ───────────── audited reads (O6) ─────────────
async def test_detail_and_members_reads_write_one_event_each(client, db_session, staff):
    w = staff.world
    detail = await client.get(
        ORG.format(org=w.org_a), headers=_h(staff, "staff_viewer")
    )
    assert detail.status_code == 200
    assert detail.json()["member_count"] == 3 and detail.json()["owner_count"] == 1
    members = await client.get(
        MEMBERS.format(org=w.org_a), headers=_h(staff, "staff_viewer")
    )
    assert members.status_code == 200
    assert {m["role"] for m in members.json()["items"]} == {"owner", "member", "viewer"}
    assert all("phone" not in m["user"] for m in members.json()["items"])

    for action in ("admin.organization.viewed", "admin.organization.members_viewed"):
        [event] = await _events(db_session, w.org_a, action)
        assert (event.actor_type, event.actor_user_id) == (
            "user",
            staff.users["staff_viewer"],
        )
        assert (event.target_type, event.target_id) == ("organization", w.org_a)
        assert event.event_metadata == {}


@pytest.mark.parametrize("path", [ORG, MEMBERS])
async def test_unknown_or_staff_org_is_404_without_an_event(
    client, db_session, staff, path
):
    for org in (uuid.uuid4(), staff.world.staff_org):
        r = await client.get(path.format(org=org), headers=_h(staff, "staff_owner"))
        assert (r.status_code, r.json()["code"]) == (404, "not_found")
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(AuditEvents)
                .where(
                    AuditEvents.organization_id == org,
                    AuditEvents.action.like("admin.%"),
                )
            )
            == 0
        )


@pytest.mark.parametrize("path", [ORG, MEMBERS])
async def test_a_read_that_cannot_be_audited_returns_nothing(
    client, db_session, staff, path, monkeypatch
):
    def _boom(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record", _boom)
    with pytest.raises(RuntimeError):
        await client.get(
            path.format(org=staff.world.org_a), headers=_h(staff, "staff_viewer")
        )
    monkeypatch.undo()
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(AuditEvents)
            .where(
                AuditEvents.organization_id == staff.world.org_a,
                AuditEvents.action.like("admin.%"),
            )
        )
        == 0
    )


# ───────────── verification ─────────────
async def test_verification_change_is_recorded_once(client, db_session, staff):
    org = staff.world.org_a
    on = await client.put(
        VERIFY.format(org=org),
        json={"verified": True},
        headers=_h(staff, "staff_member"),
    )
    assert on.status_code == 200 and on.json()["verified"] is True
    assert await _verified(db_session, org) is True
    again = await client.put(
        VERIFY.format(org=org),
        json={"verified": True},
        headers=_h(staff, "staff_member"),
    )
    assert again.status_code == 200
    off = await client.put(
        VERIFY.format(org=org),
        json={"verified": False},
        headers=_h(staff, "staff_owner"),
    )
    assert off.json()["verified"] is False
    events = await _events(db_session, org, "organization.verification_changed")
    assert sorted(e.event_metadata["verified"] for e in events) == [False, True]
    assert {e.actor_user_id for e in events} == {
        staff.users["staff_member"],
        staff.users["staff_owner"],
    }


@pytest.mark.parametrize(
    "body", [{}, {"verified": "yes"}, {"verified": 1}, {"verified": True, "name": "x"}]
)
async def test_invalid_verification_bodies_are_422(client, db_session, staff, body):
    org = staff.world.org_a
    r = await client.put(
        VERIFY.format(org=org), json=body, headers=_h(staff, "staff_member")
    )
    assert r.status_code == 422
    assert await _events(db_session, org, "organization.verification_changed") == []


async def test_verification_of_unknown_or_staff_org_is_404(client, staff):
    for org in (uuid.uuid4(), staff.world.staff_org):
        r = await client.put(
            VERIFY.format(org=org),
            json={"verified": True},
            headers=_h(staff, "staff_owner"),
        )
        assert (r.status_code, r.json()["code"]) == (404, "not_found")


# ───────────── audit trail ─────────────
async def test_audit_events_filter_page_and_hide_request_ids(client, staff):
    org = staff.world.org_a
    for value in (True, False, True):
        await client.put(
            VERIFY.format(org=org),
            json={"verified": value},
            headers=_h(staff, "staff_member"),
        )
    first = (
        await client.get(
            EVENTS,
            params={"organization_id": str(org), "limit": 2},
            headers=_h(staff, "staff_viewer"),
        )
    ).json()
    second = (
        await client.get(
            EVENTS,
            params={
                "organization_id": str(org),
                "limit": 2,
                "after": first["next_cursor"],
            },
            headers=_h(staff, "staff_viewer"),
        )
    ).json()
    items = first["items"] + second["items"]
    assert all(i["organization_id"] == str(org) for i in items)
    assert len({i["id"] for i in items}) == len(items)
    stamps = [i["occurred_at"] for i in items]
    assert stamps == sorted(stamps, reverse=True)
    assert [
        i["metadata"]
        for i in items
        if i["action"] == "organization.verification_changed"
    ] == [
        {"verified": True},
        {"verified": False},
        {"verified": True},
    ]
    assert all("request_id" not in i for i in items)


# ───────────── every staff route, from the inventory (Step 2.8, B1) ─────────────
_ZERO = "00000000-0000-0000-0000-000000000000"


def _staff_inventory() -> list[tuple[str, str, str]]:
    from tests.characterization.test_char_routes import ROUTES as INVENTORY

    return sorted(
        (method, path, access)
        for (method, path), access in INVENTORY.items()
        if access.startswith("staff_")
    )


def test_every_staff_route_is_in_a_matrix():
    """The organization matrix above plus the generic one below cover exactly
    the staff routes of the inventory: a new staff route fails here until it
    is classified."""
    inventory = {(m, p) for m, p, _ in _staff_inventory()}
    assert inventory
    # Phase 5 adds the read-only support routes under their own prefix
    # (API contracts E44-E48, architecture 5.5); nothing else may.
    prefixes = ("/v1/admin/", "/v1/staff/sourcing/")
    assert all(p.startswith(prefixes) for _, p in inventory)
    assert {p for _, p in inventory if p.startswith("/v1/staff/")} == {
        "/v1/staff/sourcing/search",
        "/v1/staff/sourcing/rfqs/{rfq_id}",
        "/v1/staff/sourcing/rfqs/{rfq_id}/quotations/{quotation_id}",
        "/v1/staff/sourcing/orders/{order_id}",
        "/v1/staff/sourcing/rfqs/{rfq_id}/files/{file_id}/content",
    }


@pytest.mark.parametrize(("method", "path", "access"), _staff_inventory())
async def test_staff_route_refusals(client, staff, method, path, access):
    """Every staff route: anonymous 401, a tenant owner (not staff) 403, a
    staff viewer 403 on staff_member routes; the lowest allowed role gets past
    authorization (any status but 401/403: 404 for the zero id, or 422)."""
    concrete = path
    for name in (
        "{org_id}",
        "{factory_id}",
        "{capability_id}",
        "{archive_id}",
        "{value_id}",
        "{order_id}",
        "{file_id}",
    ):
        concrete = concrete.replace(name, _ZERO)
    concrete = concrete.replace("{list_name}", "packaging_type")
    body = {} if method in {"POST", "PATCH", "PUT"} else None

    async def status(who: str) -> int:
        r = await client.request(method, concrete, json=body, headers=_h(staff, who))
        if r.status_code in (401, 403):
            expected = "unauthorized" if r.status_code == 401 else "forbidden"
            assert r.json()["code"] == expected
        return r.status_code

    assert await status("anonymous") == 401
    assert await status("tenant_owner") == 403
    if access == "staff_owner":  # Phase 4 vocabulary writes (PD-14)
        assert await status("staff_viewer") == 403
        assert await status("staff_member") == 403
        assert await status("staff_owner") not in (401, 403)
    elif access == "staff_member":
        assert await status("staff_viewer") == 403
        assert await status("staff_member") not in (401, 403)
    else:
        assert access == "staff_viewer", access
        assert await status("staff_viewer") not in (401, 403)
