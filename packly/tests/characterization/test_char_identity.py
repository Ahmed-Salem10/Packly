"""Characterization of identity authorization behavior as of Phase 2 start.

These tests record CURRENT behavior on unchanged production code, including
behavior Phase 2 will deliberately change. Every such test is named
``test_characterization_*`` and its docstring names the Phase 2 step that must
invert or replace it in the same diff (register, including affected tests in
other files: tests/characterization/README.md). Tests without that prefix
describe lasting guarantees. Nothing here asserts that current weaknesses are
correct.

Already covered elsewhere and not repeated: owner-only member management by
an outsider of the same organization, last-owner protection and staff-type
refusal (tests/identity/test_service.py). Step 2.1 removed token-role trust
(``require_role``) and organization selection at sign-in; their replacements
are in tests/identity/test_access_layers.py and test_sessions.py.

ORM objects are never read after a refused service call: the service rolls
back the shared test session, which expires loaded objects. Ids are copied
into plain values first.
"""

import types
import uuid

import jwt
import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from packly.core.config import get_settings
from packly.core.errors import Forbidden
from packly.modules.identity import schemas as identity_schemas
from packly.modules.identity.deps import StaffAccess
from packly.modules.identity.invitation_service import InvitationService
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    Sessions,
)
from packly.modules.identity.repository import (
    MembershipRepository,
    OrganizationRepository,
    UserRepository,
)
from packly.modules.identity.schemas import (
    InvitationCreate,
    MemberRoleUpdate,
    OrganizationCreate,
    OrganizationUpdate,
)
from packly.modules.identity.service import (
    IdentityService,
    MembershipNotFoundError,
    PermissionDeniedError,
)
from packly.modules.identity.sessions import SessionService


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _claims(token: str) -> dict:
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
        audience="packly-api",
    )


def _org_data(name: str | None = None, org_type: OrgType = OrgType.buyer):
    return OrganizationCreate(
        name=name or f"Char Org {uuid.uuid4().hex[:8]}",
        type=org_type,
        address="Cairo",
    )


async def _members(db_session, org_id: uuid.UUID) -> set[tuple[uuid.UUID, str]]:
    """Snapshot of an organization's memberships, read from the database."""
    rows = await db_session.execute(
        select(Memberships.user_id, Memberships.role).where(
            Memberships.organization_id == org_id
        )
    )
    return {(user_id, MembershipType(role).value) for user_id, role in rows.all()}


async def _new_org(db_session, owner_id: uuid.UUID) -> uuid.UUID:
    return (
        await IdentityService(db_session).create_organization(owner_id, _org_data())
    ).id


async def _login(db_session, user_id: uuid.UUID):
    return await SessionService(db_session).login(user_id)


@pytest.fixture
async def owner_with_org(db_session, make_user) -> tuple[uuid.UUID, uuid.UUID]:
    """(owner_id, org_id) of a fresh buyer organization."""
    owner_id = (await make_user()).id
    return owner_id, await _new_org(db_session, owner_id)


# ───────────────────────── Access token contents (inverted in Step 2.1) ─────────────────────────
async def test_access_token_has_a_session_id_and_no_org_or_role(db_session, make_user):
    """Lasting guarantee since Step 2.1 (inverts
    ``test_characterization_access_token_carries_oldest_org_and_role`` and
    folds in ``..._login_without_memberships_has_no_org_claim``): the token
    names the user and the session only. Authorization is read from the
    database (design 5.1, T1)."""
    with_orgs = (await make_user()).id
    await _new_org(db_session, with_orgs)
    await _new_org(db_session, with_orgs)
    without_orgs = (await make_user()).id

    for user_id in (with_orgs, without_orgs):
        issued = await _login(db_session, user_id)
        claims = _claims(issued.access_token)
        assert claims["sub"] == str(user_id)
        assert claims["sid"] == str(issued.session_id)
        assert claims["type"] == "access"
        assert "org" not in claims and "role" not in claims


# Deleted in Step 2.1 with organization selection at sign-in:
# ``test_characterization_login_into_a_foreign_organization_is_refused``. The
# guarantee moved to organization routes (OrgAccess: non-member gets 404),
# tests/identity/test_access_layers.py.


# ───────────────────────── /me reads the database (inverted in Step 2.1) ─────────────────────────
async def test_me_reads_memberships_from_the_database(
    client, db_session, owner_with_org
):
    """Lasting guarantee since Step 2.1 (inverts
    ``test_characterization_me_reports_the_token_role_not_the_database``): a
    role change or removal is visible on the very next /me with the same
    access token (T15)."""
    user_id, org_id = owner_with_org
    tokens = await _login(db_session, user_id)
    memberships = MembershipRepository(db_session)
    await memberships.update_membership(user_id, org_id, role=MembershipType.viewer)
    await db_session.commit()

    after_demotion = await client.get("/v1/me", headers=_auth(tokens.access_token))
    await memberships.delete_membership(user_id, org_id)
    await db_session.commit()
    after_removal = await client.get("/v1/me", headers=_auth(tokens.access_token))

    assert after_demotion.status_code == after_removal.status_code == 200
    assert [
        (m["organization"]["id"], m["role"])
        for m in after_demotion.json()["memberships"]
    ] == [(str(org_id), "viewer")]
    assert after_removal.json()["memberships"] == []


# Replaced in Step 2.1 (tokens carry no organization authority; role changes
# and removals apply on the next organization request, OrgAccess tests in
# tests/identity/test_access_layers.py):
# ``test_characterization_refresh_reissues_the_role_claim_from_the_database``
# and ``test_characterization_refresh_after_removal_silently_drops_the_org``.


# ───────────────────────── Token lifetime vs. account state (inverted in Step 2.1) ─────────────────────────
async def test_access_token_dies_with_logout(client, db_session, make_user):
    """Lasting guarantee since Step 2.1 (inverts
    ``test_characterization_access_token_survives_logout``): the ``sid`` claim
    and the per-request session check end the access token at logout (T5)."""
    user_id = (await make_user()).id
    tokens = await _login(db_session, user_id)
    cookie = {"Cookie": f"__Host-packly_rt={tokens.refresh_token}"}

    client.cookies.clear()
    out = await client.post("/v1/auth/logout", headers=cookie)
    me = await client.get("/v1/me", headers=_auth(tokens.access_token))
    client.cookies.clear()
    refresh = await client.post("/v1/auth/refresh", headers=cookie)

    assert out.status_code == 204
    assert me.status_code == 401
    assert refresh.status_code == 401


async def _staff_org_id(db_session) -> uuid.UUID:
    """THE staff organization (Step 2.3 allows only one), created on first use."""
    existing = await db_session.scalar(
        select(Organizations.id).where(Organizations.type == OrgType.staff)
    )
    if existing is not None:
        return existing
    org = await OrganizationRepository(db_session).create_organization(
        f"Char Staff {uuid.uuid4().hex[:8]}", OrgType.staff, "x"
    )
    await db_session.commit()
    return org.id


async def _staff_member(db_session, user_id: uuid.UUID) -> None:
    await MembershipRepository(db_session).create_membership(
        user_id, await _staff_org_id(db_session), MembershipType.member
    )
    await db_session.commit()


async def test_email_change_ends_every_session(client, db_session, make_user):
    """Lasting guarantee since Step 2.1 (inverts
    ``test_characterization_access_token_survives_loss_of_email_verification``):
    an email change goes only through ``IdentityService.change_email``, which
    unverifies the account and revokes every session in one transaction (D23).
    The access token gets 401 on /me and /v1/admin; the refresh refusal of
    Phase 1 is preserved (T2, T9)."""
    user_id = (await make_user()).id
    await _staff_member(db_session, user_id)
    tokens = await _login(db_session, user_id)
    await IdentityService(db_session).change_email(
        user_id, f"changed-{uuid.uuid4().hex[:8]}@example.com"
    )

    me = await client.get("/v1/me", headers=_auth(tokens.access_token))
    admin = await client.get("/v1/admin/factories", headers=_auth(tokens.access_token))
    client.cookies.clear()
    refresh = await client.post(
        "/v1/auth/refresh",
        headers={"Cookie": f"__Host-packly_rt={tokens.refresh_token}"},
    )

    db_session.expire_all()
    user = await UserRepository(db_session).get_user_by_id(user_id)
    assert user is not None and user.email_verified_at is None
    assert me.status_code == 401
    assert admin.status_code == 401
    assert refresh.status_code == 401
    reason = await db_session.scalar(
        select(Sessions.revoke_reason).where(Sessions.id == tokens.session_id)
    )
    assert reason == "email_changed"


async def test_update_user_cannot_change_the_email(db_session, make_user):
    """No path changes an email without revoking sessions (D23)."""
    user_id = (await make_user()).id
    with pytest.raises(ValueError, match="email"):
        await UserRepository(db_session).update_user(
            user_id, email=f"x-{uuid.uuid4().hex[:8]}@example.com"
        )


async def test_deleted_users_token_gets_401_everywhere(client, db_session, make_user):
    """Lasting guarantee since Step 2.1 (inverts
    ``test_characterization_deleted_users_token``): after the user row is
    deleted (sessions removed by ON DELETE CASCADE) the still-unexpired access
    token gets 401 on /v1/me (preserved) and now also on /v1/admin, because
    the session check runs before any authorization."""
    user_id = (await make_user()).id
    await _staff_member(db_session, user_id)
    tokens = await _login(db_session, user_id)
    await UserRepository(db_session).delete_user(user_id)
    await db_session.commit()

    me = await client.get("/v1/me", headers=_auth(tokens.access_token))
    admin = await client.get("/v1/admin/factories", headers=_auth(tokens.access_token))

    remaining_sessions = await db_session.scalar(
        select(sa.func.count()).select_from(Sessions).where(Sessions.user_id == user_id)
    )
    assert remaining_sessions == 0
    assert me.status_code == 401
    assert admin.status_code == 401
    assert me.json()["message"] == admin.json()["message"] == "Not authenticated"


# ───────────────────────── Staff detection (Steps 2.3 and 2.7) ─────────────────────────
@pytest.mark.parametrize("role", list(MembershipType))
async def test_staff_permissions_are_graded_by_role(db_session, make_user, role):
    """INVERTED in Step 2.7 (plan 4.1): any role in the staff organization
    used to grant full staff rights. Every role is still staff (reads), but
    staff member is needed to write the catalog or change verification, and
    the HTTP side is checked in test_char_catalog.py and
    tests/test_admin_organizations.py."""
    user_id = (await make_user()).id
    staff_org = await _staff_org_id(db_session)
    await MembershipRepository(db_session).create_membership(user_id, staff_org, role)
    await db_session.commit()
    principal = types.SimpleNamespace(user_id=user_id)

    assert await MembershipRepository(db_session).user_is_platform_staff(user_id)
    reader = await StaffAccess(MembershipType.viewer)(principal, db_session)
    assert reader.role == role
    writer = StaffAccess(MembershipType.member)
    if role == MembershipType.viewer:
        with pytest.raises(Forbidden, match="Insufficient staff role"):
            await writer(principal, db_session)
    else:
        assert (await writer(principal, db_session)).role == role


async def test_only_one_staff_organization_can_exist(db_session):
    """Lasting guarantee since Step 2.3 (index uq_organizations_one_staff)."""
    await _staff_org_id(db_session)
    with pytest.raises(IntegrityError, match="uq_organizations_one_staff"):
        async with db_session.begin_nested():
            await OrganizationRepository(db_session).create_organization(
                f"Second Staff {uuid.uuid4().hex[:6]}", OrgType.staff, "x"
            )


@pytest.mark.parametrize("org_type", [OrgType.buyer, OrgType.factory])
async def test_owners_of_tenant_organizations_are_not_staff(
    db_session, make_user, org_type
):
    """Lasting guarantee: only membership of a ``staff`` organization counts."""
    user_id = (await make_user()).id
    await IdentityService(db_session).create_organization(
        user_id, _org_data(org_type=org_type)
    )
    assert not await MembershipRepository(db_session).user_is_platform_staff(user_id)


# ───────────────────────── Organizations (Steps 2.3 to 2.6) ─────────────────────────
async def test_organization_names_are_not_unique(db_session, make_user):
    """Lasting since Step 2.3 (Q2; inverts
    ``test_characterization_names_are_unique_but_case_sensitive``): names are
    display attributes, ids are the identity. Same name, any case: accepted.
    """
    user_id = (await make_user()).id
    service = IdentityService(db_session)
    name = f"Acme {uuid.uuid4().hex[:8]}"

    first = await service.create_organization(user_id, _org_data(name))
    second = await service.create_organization(user_id, _org_data(name))
    upper = await service.create_organization(user_id, _org_data(name.upper()))
    direct = await OrganizationRepository(db_session).create_organization(
        name, OrgType.buyer, "Cairo"
    )
    assert len({first.id, second.id, upper.id, direct.id}) == 4


def test_address_is_optional():
    """Lasting since Step 2.4 (Q12; inverts
    ``test_characterization_address_is_required``): no address is accepted
    and stored as NULL (column optional since Step 2.3)."""
    org = OrganizationCreate(name="No Address", type=OrgType.buyer)
    assert org.address is None


def test_invitation_create_rejects_unknown_fields():
    """INVERTED in Step 2.6: ``MemberAdd`` silently dropped unknown fields;
    it is removed, and its replacement ``InvitationCreate`` rejects them
    (the HTTP side: ``tests/test_invitations.py``, 422)."""
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        InvitationCreate(
            email="a@example.com",
            role="member",
            organization_id=str(uuid.uuid4()),  # type: ignore[call-arg]
        )


def test_member_role_update_rejects_unknown_fields():
    """Lasting since Step 2.5 (inverts the ``MemberRoleUpdate`` half of the
    former ``test_characterization_member_schemas_ignore_unknown_fields``)."""
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        MemberRoleUpdate(role=MembershipType.member, user_id=str(uuid.uuid4()))  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "extra", [{"verified": True}, {"id": str(uuid.uuid4())}, {"org_type": "buyer"}]
)
def test_organization_schemas_reject_unknown_fields(extra):
    """Lasting since Step 2.4 (inverts the OrganizationCreate part of
    ``test_characterization_identity_schemas_ignore_unknown_fields``)."""
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OrganizationCreate(name="Extra", type=OrgType.factory, **extra)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OrganizationUpdate(name="Extra", **extra)


@pytest.mark.parametrize("org_type", ["staff", "unknown"])
def test_organization_create_refuses_other_types(org_type):
    """Only buyer and factory can be created through the API (plan 1.8)."""
    with pytest.raises(ValidationError):
        OrganizationCreate(name="x", type=org_type)  # type: ignore[arg-type]


async def test_database_rejects_unknown_type_and_role_text(db_session, make_user):
    """Lasting since Step 2.3 (inverts
    ``test_characterization_database_accepts_any_type_and_role_text``): CHECK
    constraints refuse values outside the allowed lists, even in raw SQL.
    """
    user_id = (await make_user()).id
    with pytest.raises(IntegrityError, match="ck_organizations_type_known"):
        async with db_session.begin_nested():
            await db_session.execute(
                sa.text(
                    "INSERT INTO organizations (id, name, type, verified, address,"
                    " created_at, updated_at) VALUES (gen_random_uuid(), :n,"
                    " 'bogus', false, 'x', now(), now())"
                ),
                {"n": f"Bogus {uuid.uuid4().hex[:8]}"},
            )
    org = await OrganizationRepository(db_session).create_organization(
        f"Real {uuid.uuid4().hex[:8]}", OrgType.buyer, "x"
    )
    with pytest.raises(IntegrityError, match="ck_memberships_role_known"):
        async with db_session.begin_nested():
            await db_session.execute(
                sa.text(
                    "INSERT INTO memberships (id, user_id, organization_id, role,"
                    " created_at, updated_at) VALUES (gen_random_uuid(), :u, :o,"
                    " 'superuser', now(), now())"
                ),
                {"u": user_id, "o": org.id},
            )


# ───────────────────────── Members ─────────────────────────
def test_there_is_no_direct_add_and_invitations_never_grant_owner():
    """INVERTED in Step 2.6: an owner could add any registered user directly,
    with any role including ``owner``, without consent. The direct add is
    removed; joining needs the invitee to accept, and an invitation grants
    only ``member`` or ``viewer``."""
    assert not hasattr(IdentityService, "add_member")
    assert not hasattr(identity_schemas, "MemberAdd")
    with pytest.raises(ValidationError):
        InvitationCreate(email="a@example.com", role="owner")  # type: ignore[arg-type]


async def test_owner_can_demote_another_owner_while_one_remains(
    db_session, owner_with_org, make_user
):
    """Lasting behavior (decision O5: owners are peers)."""
    owner_id, org_id = owner_with_org
    co_owner = await make_user()
    co_owner_id = co_owner.id
    service = IdentityService(db_session)
    await MembershipRepository(db_session).create_membership(
        co_owner_id, org_id, MembershipType.owner
    )
    await db_session.commit()

    await service.change_member_role(
        co_owner_id, org_id, owner_id, MemberRoleUpdate(role=MembershipType.member)
    )

    assert await _members(db_session, org_id) == {
        (owner_id, "member"),
        (co_owner_id, "owner"),
    }


# ───────────────────────── Cross-organization isolation (lasting) ─────────────────────────
@pytest.fixture
async def two_orgs(db_session, make_user):
    """Organization A (one owner) and organization B (owner, two members).

    Returns plain ids: owner_a, org_a, owner_b, org_b, member_b, member_b2,
    and the email of a registered user who belongs to no organization.
    """
    owner_a, owner_b = (await make_user()).id, (await make_user()).id
    member_b, member_b2 = await make_user(), await make_user()
    stranger = await make_user()
    ids = {
        "owner_a": owner_a,
        "owner_b": owner_b,
        "member_b": member_b.id,
        "member_b2": member_b2.id,
        "stranger_email": stranger.email,
    }
    ids["org_a"] = await _new_org(db_session, owner_a)
    ids["org_b"] = await _new_org(db_session, owner_b)
    repo = MembershipRepository(db_session)
    for user_id in (ids["member_b"], ids["member_b2"]):
        await repo.create_membership(user_id, ids["org_b"], MembershipType.member)
    await db_session.commit()
    return ids


def _b_members(ids) -> set[tuple[uuid.UUID, str]]:
    return {
        (ids["owner_b"], "owner"),
        (ids["member_b"], "member"),
        (ids["member_b2"], "member"),
    }


async def test_owner_of_a_cannot_manage_or_list_members_of_b(db_session, two_orgs):
    ids = two_orgs
    service = IdentityService(db_session)

    with pytest.raises(PermissionDeniedError):
        await InvitationService(db_session).create(
            ids["owner_a"],
            ids["org_b"],
            email=ids["stranger_email"],
            role=MembershipType.member,
        )
    with pytest.raises(PermissionDeniedError):
        await service.change_member_role(
            ids["owner_a"],
            ids["org_b"],
            ids["member_b"],
            MemberRoleUpdate(role=MembershipType.owner),
        )
    with pytest.raises(PermissionDeniedError):
        await service.remove_member(ids["owner_a"], ids["org_b"], ids["member_b"])
    with pytest.raises(PermissionDeniedError):
        await service.list_members(ids["owner_a"], ids["org_b"])

    assert await _members(db_session, ids["org_b"]) == _b_members(ids)
    assert await _members(db_session, ids["org_a"]) == {(ids["owner_a"], "owner")}


async def test_owner_of_a_cannot_reach_a_member_of_b_through_org_a(
    db_session, two_orgs
):
    """IDOR: A's owner passes A's id (where they ARE owner) with B's member
    as the target. The target is looked up inside A only, so it is not found
    and nothing changes in either organization."""
    ids = two_orgs
    service = IdentityService(db_session)

    with pytest.raises(MembershipNotFoundError):
        await service.change_member_role(
            ids["owner_a"],
            ids["org_a"],
            ids["member_b"],
            MemberRoleUpdate(role=MembershipType.viewer),
        )
    with pytest.raises(MembershipNotFoundError):
        await service.remove_member(ids["owner_a"], ids["org_a"], ids["member_b"])

    assert await _members(db_session, ids["org_b"]) == _b_members(ids)
    assert await _members(db_session, ids["org_a"]) == {(ids["owner_a"], "owner")}


async def test_a_member_cannot_remove_other_members(db_session, two_orgs):
    ids = two_orgs
    service = IdentityService(db_session)

    with pytest.raises(PermissionDeniedError):
        await service.remove_member(ids["member_b"], ids["org_b"], ids["member_b2"])
    with pytest.raises(PermissionDeniedError):
        await service.remove_member(ids["member_b"], ids["org_b"], ids["owner_b"])

    assert await _members(db_session, ids["org_b"]) == _b_members(ids)
