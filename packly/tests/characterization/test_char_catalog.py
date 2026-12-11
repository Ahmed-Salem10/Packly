"""Characterization of the staff catalog API (/v1/admin) as of Phase 2 start.

These tests record CURRENT behavior, on unchanged production code. They are
not a statement that the behavior is right: where Phase 2 will change it, the
test name starts with ``test_characterization_`` and its docstring names the
step that must invert it in the same diff (register:
tests/characterization/README.md).

Staff organizations are created through the repositories on purpose: no
service or HTTP path can create one today.

Conventions:
* ORM objects are never read after a refused request: it rolls back the
  shared test session, which expires loaded objects. Ids are copied into
  plain values first, and rows are re-read with ``_factory_row``.
* Row counts are always scoped (unique name, summary or id), never
  global, so leftover data from elsewhere cannot change a result.
"""

import uuid

import jwt
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import delete, func, select

from packly.core.config import get_settings
from packly.core.security import create_access_token
from packly.modules.catalog.models import Capability, Factory
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import (
    MembershipRepository,
    OrganizationRepository,
)
from packly.modules.identity.sessions import SessionService

ADMIN_ROUTES = [
    ("POST", "/v1/admin/factories"),
    ("GET", "/v1/admin/factories"),
    ("GET", "/v1/admin/factories/{id}"),
    ("PATCH", "/v1/admin/factories/{id}"),
    ("POST", "/v1/admin/factories/{id}/capabilities"),
    ("PATCH", "/v1/admin/capabilities/{id}"),
]


# ───────────────────────── Helpers ─────────────────────────
def _auth(token: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    return headers


def _wa_phone() -> str:
    return f"010{uuid.uuid4().int % 10**8:08d}"


def _factory_body(**overrides) -> dict:
    body = {
        # Phase 4, Step 4.1 (PD-16): governorate became a vocabulary code, so
        # the per-body unique value that isolates queries moved to the name
        # (stored verbatim, unlike the normalized phone).
        "name": f"Nile Pack {uuid.uuid4().hex[:10]}",  # isolates queries
        "governorate": "cairo",
        "wa_phone": _wa_phone(),
        "kind": "factory",
    }
    body.update(overrides)
    return body


def _capability_body(**overrides) -> dict:
    body = {
        "product_type": "box",
        "summary": f"cap-{uuid.uuid4().hex[:10]}",  # isolates queries
        "moq": 100,
        "lead_days": 7,
    }
    body.update(overrides)
    return body


def _valid_body(method: str, template: str) -> dict | None:
    """A body that passes validation, so only authorization can refuse it."""
    if method == "GET":
        return None
    if template == "/v1/admin/factories":
        return _factory_body()
    if template.endswith("/capabilities"):
        return _capability_body()
    if template.startswith("/v1/admin/capabilities"):
        return {"moq": 99}
    return {"name": "Hijacked"}


async def _org_id(db_session, org_type: OrgType) -> uuid.UUID:
    if org_type is OrgType.staff:
        # Step 2.3: at most one staff organization (uq_organizations_one_staff).
        existing = await db_session.scalar(
            select(Organizations.id).where(Organizations.type == OrgType.staff)
        )
        if existing is not None:
            return existing
    org = await OrganizationRepository(db_session).create_organization(
        name=f"Char {org_type.value} {uuid.uuid4().hex[:8]}",
        org_type=org_type,
        address="Cairo",
    )
    await db_session.commit()
    return org.id


async def _add_membership(
    db_session, user_id: uuid.UUID, org_id: uuid.UUID, role: MembershipType
) -> None:
    await MembershipRepository(db_session).create_membership(
        user_id=user_id, organization_id=org_id, role=role
    )
    await db_session.commit()


async def _login(db_session, user_id: uuid.UUID) -> str:
    return (await SessionService(db_session).login(user_id)).access_token


def _forge(user_id: uuid.UUID, session_id: uuid.UUID, org_id: uuid.UUID) -> str:
    """A correctly signed, live-session token with extra ``org``/``role`` claims."""
    raw = jwt.decode(
        create_access_token(user_id, session_id), options={"verify_signature": False}
    )
    raw.update(org=str(org_id), role="owner")
    return jwt.encode(
        raw, get_settings().jwt_secret_key.get_secret_value(), algorithm="HS256"
    )


async def _count(db_session, model, *where) -> int:
    return await db_session.scalar(
        select(func.count()).select_from(model).where(*where)
    )


async def _factory_row(db_session, factory_id: str) -> Factory:
    db_session.expire_all()
    row = await db_session.get(Factory, uuid.UUID(factory_id))
    assert row is not None
    return row


async def _capability_row(db_session, capability_id: str) -> Capability:
    db_session.expire_all()
    row = await db_session.get(Capability, uuid.UUID(capability_id))
    assert row is not None
    return row


async def _create_factory(
    client: AsyncClient, token: str, body: dict | None = None
) -> dict:
    r = await client.post(
        "/v1/admin/factories",
        json=body or _factory_body(),
        headers=_auth(token, uuid.uuid4().hex),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _add_capability(
    client: AsyncClient, token: str, factory_id: str, **overrides
) -> dict:
    r = await client.post(
        f"/v1/admin/factories/{factory_id}/capabilities",
        json=_capability_body(**overrides),
        headers=_auth(token, uuid.uuid4().hex),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _call_admin(
    client: AsyncClient,
    method: str,
    template: str,
    token: str | None,
    target_id: str | None = None,
) -> tuple[Response, dict | None]:
    """One admin request with a valid body (and a key for POST)."""
    path = template.replace("{id}", target_id or str(uuid.uuid4()))
    body = _valid_body(method, template)
    headers: dict[str, str] = {}
    if token is not None:
        headers = _auth(token, uuid.uuid4().hex if method == "POST" else None)
    return await client.request(method, path, json=body, headers=headers), body


async def _assert_nothing_written(db_session, template: str, body: dict | None):
    """A refused POST created no row (scoped by the body's unique value)."""
    if body is None:
        return
    if template == "/v1/admin/factories":
        name = body["name"]
        assert await _count(db_session, Factory, Factory.name == name) == 0
    elif template.endswith("/capabilities"):
        summary = body["summary"]
        assert await _count(db_session, Capability, Capability.summary == summary) == 0


def _assert_unauthorized(r: Response) -> None:
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"
    assert r.headers.get("WWW-Authenticate") == "Bearer"


def _assert_forbidden(r: Response) -> None:
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"
    assert r.json()["message"] == "Staff access required"


# ───────────────────────── Fixtures ─────────────────────────
@pytest.fixture
def staff_user(db_session, make_user):
    """A verified user who is a member, with ``role``, of THE staff
    organization (created on first use; Step 2.3 allows only one).
    Returns (user_id, staff_org_id, access_token).
    """

    async def _make(
        role: MembershipType = MembershipType.owner,
    ) -> tuple[uuid.UUID, uuid.UUID, str]:
        user_id = (await make_user()).id
        org_id = await _org_id(db_session, OrgType.staff)
        await _add_membership(db_session, user_id, org_id, role)
        return user_id, org_id, await _login(db_session, user_id)

    return _make


@pytest.fixture
def staff_token(staff_user):
    async def _make(role: MembershipType = MembershipType.owner) -> str:
        return (await staff_user(role))[2]

    return _make


@pytest.fixture
def non_staff_token(db_session, make_user):
    """Validly signed token of a verified user who is NOT platform staff:
    ``buyer_owner``, ``factory_owner`` or ``no_membership``."""

    async def _make(kind: str) -> str:
        user_id = (await make_user()).id
        if kind == "buyer_owner":
            org_id = await _org_id(db_session, OrgType.buyer)
            await _add_membership(db_session, user_id, org_id, MembershipType.owner)
        elif kind == "factory_owner":
            org_id = await _org_id(db_session, OrgType.factory)
            await _add_membership(db_session, user_id, org_id, MembershipType.owner)
        else:
            assert kind == "no_membership"
        return await _login(db_session, user_id)

    return _make


# ───────────────────────── Authentication and staff gate ─────────────────────────
@pytest.mark.parametrize(("method", "template"), ADMIN_ROUTES)
async def test_admin_routes_require_a_token(client, db_session, method, template):
    r, body = await _call_admin(client, method, template, None)
    _assert_unauthorized(r)
    await _assert_nothing_written(db_session, template, body)


@pytest.mark.parametrize("kind", ["buyer_owner", "factory_owner", "no_membership"])
@pytest.mark.parametrize(("method", "template"), ADMIN_ROUTES)
async def test_admin_routes_refuse_non_staff(
    client, db_session, staff_token, non_staff_token, kind, method, template
):
    """Owners of buyer or factory organizations, and users without any
    membership, are not staff: 403 on every admin route, although the target
    exists and the body is valid, and nothing is written or changed."""
    owner = await staff_token()
    factory = await _create_factory(client, owner)
    capability = await _add_capability(client, owner, factory["id"])
    target = capability["id"] if "capabilities/{id}" in template else factory["id"]
    token = await non_staff_token(kind)

    r, body = await _call_admin(client, method, template, token, target)

    _assert_forbidden(r)
    await _assert_nothing_written(db_session, template, body)
    assert (await _factory_row(db_session, factory["id"])).name == factory["name"]
    cap_row = await _capability_row(db_session, capability["id"])
    assert cap_row.moq == capability["moq"]
    assert (
        await _count(
            db_session, Capability, Capability.factory_id == uuid.UUID(factory["id"])
        )
        == 1
    )


async def test_staff_check_happens_before_key_and_body_validation(
    client, non_staff_token
):
    """No Idempotency-Key and an invalid body: a non-staff caller still gets
    403, not 400 (missing key) or 422 (invalid body)."""
    token = await non_staff_token("buyer_owner")
    r = await client.post("/v1/admin/factories", json={}, headers=_auth(token))
    _assert_forbidden(r)


@pytest.mark.parametrize(("method", "template"), ADMIN_ROUTES)
async def test_forged_staff_claims_in_a_signed_token_grant_nothing(
    client, db_session, make_user, staff_token, method, template
):
    """A token signed with the real key, for a real verified non-staff user,
    whose ``org`` claim names an existing staff organization and whose
    ``role`` claim says ``owner``: refused, because staff status is read from
    the database, never from the token.

    Lasting guarantee: it must hold through Step 2.1 (token claims change)
    and Step 2.7 (graded staff permissions).
    """
    owner = await staff_token()
    factory = await _create_factory(client, owner)
    capability = await _add_capability(client, owner, factory["id"])
    target = capability["id"] if "capabilities/{id}" in template else factory["id"]
    user_id = (await make_user()).id
    staff_org_id = await _org_id(db_session, OrgType.staff)
    session_id = (await SessionService(db_session).login(user_id)).session_id
    forged = _forge(user_id, session_id, staff_org_id)

    r, body = await _call_admin(client, method, template, forged, target)

    _assert_forbidden(r)
    await _assert_nothing_written(db_session, template, body)
    assert (await _factory_row(db_session, factory["id"])).name == factory["name"]
    assert (await _capability_row(db_session, capability["id"])).moq == 100
    assert await _count(db_session, Memberships, Memberships.user_id == user_id) == 0


async def test_removed_staff_member_is_refused_with_the_same_token(
    client, db_session, staff_user
):
    """Staff status is checked on every request: deleting the staff membership
    takes effect on the very next request, although the token itself is still
    valid (unexpired, correctly signed). Lasting guarantee."""
    user_id, staff_org_id, token = await staff_user(MembershipType.member)
    before = await client.get("/v1/admin/factories", headers=_auth(token))
    assert before.status_code == 200

    await db_session.execute(
        delete(Memberships).where(
            Memberships.user_id == user_id,
            Memberships.organization_id == staff_org_id,
        )
    )
    await db_session.commit()
    body = _factory_body()

    _assert_forbidden(await client.get("/v1/admin/factories", headers=_auth(token)))
    _assert_forbidden(
        await client.post(
            "/v1/admin/factories", json=body, headers=_auth(token, uuid.uuid4().hex)
        )
    )
    await _assert_nothing_written(db_session, "/v1/admin/factories", body)


@pytest.mark.parametrize("role", list(MembershipType))
async def test_any_staff_role_can_read_the_catalog(client, staff_token, role):
    """Lasting behavior: every staff role, including viewer, may read."""
    owner = await staff_token()
    factory = await _create_factory(client, owner)
    await _add_capability(client, owner, factory["id"])
    token = await staff_token(role)

    listed = await client.get(
        "/v1/admin/factories",
        params={"governorate": factory["governorate"]},
        headers=_auth(token),
    )
    detail = await client.get(
        f"/v1/admin/factories/{factory['id']}", headers=_auth(token)
    )

    assert listed.status_code == 200
    assert [f["id"] for f in listed.json()["items"]] == [factory["id"]]
    assert detail.status_code == 200 and detail.json()["id"] == factory["id"]
    assert len(detail.json()["capabilities"]) == 1


@pytest.mark.parametrize("role", [MembershipType.member, MembershipType.owner])
async def test_staff_member_and_owner_can_write_catalog(
    client, db_session, staff_token, role
):
    """Step 2.7 (plan 4.1): writing the catalog needs staff member or owner,
    and every write is persisted."""
    token = await staff_token(role)

    factory = await _create_factory(client, token)
    patched = await client.patch(
        f"/v1/admin/factories/{factory['id']}",
        json={"name": "Renamed"},
        headers=_auth(token),
    )
    capability = await client.post(
        f"/v1/admin/factories/{factory['id']}/capabilities",
        json=_capability_body(),
        headers=_auth(token, uuid.uuid4().hex),
    )
    cap_patch = await client.patch(
        f"/v1/admin/capabilities/{capability.json()['id']}",
        json={"moq": 250},
        headers=_auth(token),
    )

    assert patched.status_code == 200 and patched.json()["name"] == "Renamed"
    assert capability.status_code == 201
    assert cap_patch.status_code == 200 and cap_patch.json()["moq"] == 250
    assert (await _factory_row(db_session, factory["id"])).name == "Renamed"
    cap_row = await _capability_row(db_session, capability.json()["id"])
    assert cap_row.factory_id == uuid.UUID(factory["id"]) and cap_row.moq == 250


WRITE_ROUTES = [(m, t) for m, t in ADMIN_ROUTES if m != "GET"]


@pytest.mark.parametrize(("method", "template"), WRITE_ROUTES)
async def test_staff_viewer_gets_403_on_every_catalog_write(
    client, db_session, staff_token, method, template
):
    """INVERTED in Step 2.7 (plan 4.3 fix A): the Step 2.0 characterization
    recorded that a staff viewer could write the catalog (201). A staff
    viewer now gets 403 on every write, checked before the idempotency key
    and the body, and nothing is written or changed."""
    owner = await staff_token()
    factory = await _create_factory(client, owner)
    capability = await _add_capability(client, owner, factory["id"])
    target = capability["id"] if "capabilities/{id}" in template else factory["id"]
    viewer = await staff_token(MembershipType.viewer)

    r, body = await _call_admin(client, method, template, viewer, target)

    assert r.status_code == 403
    assert (r.json()["code"], r.json()["message"]) == (
        "forbidden",
        "Insufficient staff role",
    )
    await _assert_nothing_written(db_session, template, body)
    assert (await _factory_row(db_session, factory["id"])).name == factory["name"]
    cap_row = await _capability_row(db_session, capability["id"])
    assert cap_row.moq == capability["moq"]


# ───────────────────────── Factories ─────────────────────────
async def test_create_factory_normalizes_and_persists(client, db_session, staff_token):
    token = await staff_token()
    body = _factory_body(wa_phone="0101 234 5678", name="  Delta Print  ")

    created = await _create_factory(client, token, body)

    assert created["wa_phone"] == "+201012345678"
    assert created["name"] == "Delta Print"
    assert created["governorate"] == body["governorate"]
    assert created["kind"] == "factory"
    assert created["org_id"] is None
    assert created["active"] is True
    assert created["response_rate"] is None and created["avg_reply_min"] is None
    assert "embedding" not in created
    row = await _factory_row(db_session, created["id"])
    assert (row.name, row.wa_phone, row.active, row.org_id) == (
        "Delta Print",
        "+201012345678",
        True,
        None,
    )


async def test_create_factory_requires_an_idempotency_key(
    client, db_session, staff_token
):
    token = await staff_token()
    body = _factory_body()
    r = await client.post("/v1/admin/factories", json=body, headers=_auth(token))
    assert r.status_code == 400
    assert r.json()["code"] == "idempotency_key_required"
    await _assert_nothing_written(db_session, "/v1/admin/factories", body)


async def test_idempotent_replay_returns_the_same_factory_once(
    client, db_session, staff_token
):
    token = await staff_token()
    body = _factory_body()
    key = uuid.uuid4().hex

    first = await client.post(
        "/v1/admin/factories", json=body, headers=_auth(token, key)
    )
    replay = await client.post(
        "/v1/admin/factories", json=body, headers=_auth(token, key)
    )

    assert first.status_code == replay.status_code == 201
    assert "Idempotent-Replayed" not in first.headers
    assert replay.headers.get("Idempotent-Replayed") == "true"
    assert replay.json() == first.json()
    name = body["name"]
    assert await _count(db_session, Factory, Factory.name == name) == 1


async def test_reusing_a_key_with_another_body_is_422(client, db_session, staff_token):
    token = await staff_token()
    key = uuid.uuid4().hex
    first_body, second_body = _factory_body(), _factory_body()

    first = await client.post(
        "/v1/admin/factories", json=first_body, headers=_auth(token, key)
    )
    r = await client.post(
        "/v1/admin/factories", json=second_body, headers=_auth(token, key)
    )

    assert first.status_code == 201
    assert r.status_code == 422
    assert r.json()["code"] == "idempotency_key_reuse"
    first_name = first_body["name"]
    assert await _count(db_session, Factory, Factory.name == first_name) == 1
    await _assert_nothing_written(db_session, "/v1/admin/factories", second_body)


async def test_idempotency_keys_are_scoped_per_user(client, db_session, staff_token):
    """The same key from another staff user is a NEW request: it is neither
    replayed (no Idempotent-Replayed header, not the other user's body) nor
    refused as a reused key. Lasting guarantee."""
    alice, bob = await staff_token(), await staff_token()
    key = uuid.uuid4().hex
    alice_body, bob_body = _factory_body(), _factory_body()

    a = await client.post(
        "/v1/admin/factories", json=alice_body, headers=_auth(alice, key)
    )
    b = await client.post("/v1/admin/factories", json=bob_body, headers=_auth(bob, key))
    a_replay = await client.post(
        "/v1/admin/factories", json=alice_body, headers=_auth(alice, key)
    )

    assert a.status_code == b.status_code == 201
    assert "Idempotent-Replayed" not in b.headers
    assert b.json()["id"] != a.json()["id"]
    assert b.json()["governorate"] == bob_body["governorate"]
    assert a_replay.headers.get("Idempotent-Replayed") == "true"
    assert a_replay.json() == a.json()  # alice still gets her own response
    for body in (alice_body, bob_body):
        name = body["name"]
        assert await _count(db_session, Factory, Factory.name == name) == 1


async def test_duplicate_whatsapp_number_is_409(client, db_session, staff_token):
    token = await staff_token()
    first = await _create_factory(client, token)
    second_body = _factory_body(wa_phone=first["wa_phone"])

    r = await client.post(
        "/v1/admin/factories",
        json=second_body,
        headers=_auth(token, uuid.uuid4().hex),
    )

    assert r.status_code == 409
    assert r.json()["code"] == "conflict"
    phone = first["wa_phone"]
    assert await _count(db_session, Factory, Factory.wa_phone == phone) == 1
    await _assert_nothing_written(db_session, "/v1/admin/factories", second_body)


async def test_unknown_fields_and_explicit_nulls_are_422(
    client, db_session, staff_token
):
    token = await staff_token()
    factory = await _create_factory(client, token)
    extra_body = _factory_body(embedding=[0.1])

    extra = await client.post(
        "/v1/admin/factories", json=extra_body, headers=_auth(token, uuid.uuid4().hex)
    )
    null_name = await client.patch(
        f"/v1/admin/factories/{factory['id']}",
        json={"name": None},
        headers=_auth(token),
    )
    unknown_patch = await client.patch(
        f"/v1/admin/factories/{factory['id']}",
        json={"verified": True},
        headers=_auth(token),
    )

    for r in (extra, null_name, unknown_patch):
        assert r.status_code == 422
        assert r.json()["code"] == "validation_error"
    assert (await _factory_row(db_session, factory["id"])).name == factory["name"]
    await _assert_nothing_written(db_session, "/v1/admin/factories", extra_body)


async def test_list_filters_and_paginates(client, staff_token):
    """Filters are proven with decoys that differ in exactly one attribute.

    Timestamp note: inside one test every row is created in the same outer
    database transaction, so ``created_at`` (server ``now()``, the
    transaction start time) is identical for all of them. Page order and the
    cursor here therefore rely entirely on the ``id`` tie-breaker of the
    (created_at, id) cursor; ordering by distinct timestamps is not exercised.
    """
    token = await staff_token()
    # Phase 4, Step 4.1 (PD-16): governorate is now a shared vocabulary code,
    # not a random text. Isolation is kept by a precondition instead: no other
    # factory uses this governorate, so the original exact assertions below
    # are unchanged.
    gov = "new_valley"
    listed = await client.get(
        "/v1/admin/factories", params={"governorate": gov}, headers=_auth(token)
    )
    assert listed.status_code == 200
    assert listed.json()["items"] == [], "isolation precondition: governorate in use"
    a = await _create_factory(client, token, _factory_body(governorate=gov))
    b = await _create_factory(client, token, _factory_body(governorate=gov))
    distributor = await _create_factory(
        client, token, _factory_body(governorate=gov, kind="distributor")
    )
    inactive = await _create_factory(client, token, _factory_body(governorate=gov))
    deactivated = await client.patch(
        f"/v1/admin/factories/{inactive['id']}",
        json={"active": False},
        headers=_auth(token),
    )
    assert deactivated.status_code == 200
    other_gov = await _create_factory(client, token)

    async def ids(**params) -> set[str]:
        r = await client.get("/v1/admin/factories", params=params, headers=_auth(token))
        assert r.status_code == 200
        return {f["id"] for f in r.json()["items"]}

    in_gov = await ids(governorate=gov)
    assert in_gov == {a["id"], b["id"], distributor["id"], inactive["id"]}
    assert other_gov["id"] in await ids(governorate=other_gov["governorate"])
    assert await ids(governorate=gov, active="true") == {
        a["id"],
        b["id"],
        distributor["id"],
    }
    assert await ids(governorate=gov, active="false") == {inactive["id"]}
    assert await ids(governorate=gov, kind="distributor") == {distributor["id"]}
    assert await ids(governorate=gov, kind="factory", active="true") == {
        a["id"],
        b["id"],
    }

    page1 = await client.get(
        "/v1/admin/factories",
        params={"governorate": gov, "limit": 3},
        headers=_auth(token),
    )
    page2 = await client.get(
        "/v1/admin/factories",
        params={"governorate": gov, "limit": 3, "after": page1.json()["next_cursor"]},
        headers=_auth(token),
    )
    first_ids = [f["id"] for f in page1.json()["items"]]
    second_ids = [f["id"] for f in page2.json()["items"]]
    assert len(first_ids) == 3 and page1.json()["next_cursor"]
    assert len(second_ids) == 1 and page2.json()["next_cursor"] is None
    assert set(first_ids) | set(second_ids) == in_gov
    assert not set(first_ids) & set(second_ids)

    bad = await client.get(
        "/v1/admin/factories", params={"after": "not-a-cursor"}, headers=_auth(token)
    )
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_cursor"


async def test_get_factory_includes_only_its_capabilities_and_404s(client, staff_token):
    token = await staff_token()
    factory = await _create_factory(client, token)
    other = await _create_factory(client, token)
    cup = await _add_capability(client, token, factory["id"], product_type="cup")
    box = await _add_capability(client, token, factory["id"], product_type="box")
    await _add_capability(client, token, other["id"], product_type="bag")

    found = await client.get(
        f"/v1/admin/factories/{factory['id']}", headers=_auth(token)
    )
    missing = await client.get(
        f"/v1/admin/factories/{uuid.uuid4()}", headers=_auth(token)
    )

    assert found.status_code == 200
    caps = {c["id"]: c for c in found.json()["capabilities"]}
    assert set(caps) == {cup["id"], box["id"]}  # not the other factory's bag
    assert caps[cup["id"]]["product_type"] == "cup"
    assert caps[box["id"]]["factory_id"] == factory["id"]
    assert all("embedding" not in c for c in caps.values())
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"


async def test_linking_an_organization_on_create_checks_type_and_uniqueness(
    client, db_session, staff_token
):
    token = await staff_token()
    buyer_id = str(await _org_id(db_session, OrgType.buyer))
    factory_org_id = str(await _org_id(db_session, OrgType.factory))
    wrong_body = _factory_body(org_id=buyer_id)
    unknown_body = _factory_body(org_id=str(uuid.uuid4()))
    second_body = _factory_body(org_id=factory_org_id)

    wrong_type = await client.post(
        "/v1/admin/factories", json=wrong_body, headers=_auth(token, uuid.uuid4().hex)
    )
    unknown = await client.post(
        "/v1/admin/factories",
        json=unknown_body,
        headers=_auth(token, uuid.uuid4().hex),
    )
    linked = await _create_factory(client, token, _factory_body(org_id=factory_org_id))
    second = await client.post(
        "/v1/admin/factories", json=second_body, headers=_auth(token, uuid.uuid4().hex)
    )

    assert wrong_type.status_code == 422
    assert wrong_type.json()["code"] == "invalid_org_type"
    assert unknown.status_code == 404 and unknown.json()["code"] == "not_found"
    assert linked["org_id"] == factory_org_id
    assert second.status_code == 409 and second.json()["code"] == "conflict"
    for body in (wrong_body, unknown_body, second_body):
        await _assert_nothing_written(db_session, "/v1/admin/factories", body)


async def test_linking_and_unlinking_an_organization_through_patch(
    client, db_session, staff_token
):
    token = await staff_token()
    factory = await _create_factory(client, token)
    other = await _create_factory(client, token)
    buyer_id = str(await _org_id(db_session, OrgType.buyer))
    factory_org_id = str(await _org_id(db_session, OrgType.factory))
    path = f"/v1/admin/factories/{factory['id']}"

    wrong_type = await client.patch(
        path, json={"org_id": buyer_id}, headers=_auth(token)
    )
    assert wrong_type.status_code == 422
    assert wrong_type.json()["code"] == "invalid_org_type"
    assert (await _factory_row(db_session, factory["id"])).org_id is None

    linked = await client.patch(
        path, json={"org_id": factory_org_id}, headers=_auth(token)
    )
    taken = await client.patch(
        f"/v1/admin/factories/{other['id']}",
        json={"org_id": factory_org_id},
        headers=_auth(token),
    )

    assert linked.status_code == 200 and linked.json()["org_id"] == factory_org_id
    assert taken.status_code == 409 and taken.json()["code"] == "conflict"
    assert (await _factory_row(db_session, other["id"])).org_id is None
    row = await _factory_row(db_session, factory["id"])
    assert str(row.org_id) == factory_org_id

    unlinked = await client.patch(path, json={"org_id": None}, headers=_auth(token))

    assert unlinked.status_code == 200 and unlinked.json()["org_id"] is None
    assert (await _factory_row(db_session, factory["id"])).org_id is None


# ───────────────────────── Capabilities ─────────────────────────
async def test_capability_tags_are_normalized_and_updates_persist(
    client, db_session, staff_token
):
    token = await staff_token()
    factory = await _create_factory(client, token)

    created = await _add_capability(
        client,
        token,
        factory["id"],
        product_type="cup",
        materials=["Kraft", "kraft", "PE"],
    )
    assert created["materials"] == ["kraft", "pe"]
    assert created["factory_id"] == factory["id"]
    assert "embedding" not in created

    updated = await client.patch(
        f"/v1/admin/capabilities/{created['id']}",
        json={"moq": 2000},
        headers=_auth(token),
    )

    assert updated.status_code == 200 and updated.json()["moq"] == 2000
    assert updated.json()["materials"] == ["kraft", "pe"]
    row = await _capability_row(db_session, created["id"])
    assert row.moq == 2000 and row.materials == ["kraft", "pe"]


async def test_capability_routes_404_for_unknown_ids(client, db_session, staff_token):
    token = await staff_token()
    body = _capability_body()
    add = await client.post(
        f"/v1/admin/factories/{uuid.uuid4()}/capabilities",
        json=body,
        headers=_auth(token, uuid.uuid4().hex),
    )
    update = await client.patch(
        f"/v1/admin/capabilities/{uuid.uuid4()}", json={"moq": 5}, headers=_auth(token)
    )
    assert add.status_code == 404 and add.json()["code"] == "not_found"
    assert update.status_code == 404 and update.json()["code"] == "not_found"
    await _assert_nothing_written(
        db_session, "/v1/admin/factories/{id}/capabilities", body
    )
