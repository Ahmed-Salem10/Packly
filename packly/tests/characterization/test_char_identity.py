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
refusal (tests/identity/test_service.py), token-role trust by
``require_role`` (tests/identity/test_auth.py), and organization selection at
OTP verification (tests/identity/test_router.py).

ORM objects are never read after a refused service call: the service rolls
back the shared test session, which expires loaded objects. Ids are copied
into plain values first.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from packly.core.config import get_settings
from packly.core.security import decode_token
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    OrgType,
    Sessions,
)
from packly.modules.identity.repository import (
    MembershipRepository,
    OrganizationRepository,
    UserRepository,
)
from packly.modules.identity.schemas import (
    MemberAdd,
    MemberRoleUpdate,
    OrganizationCreate,
)
from packly.modules.identity.service import (
    IdentityService,
    MembershipNotFoundError,
    PermissionDeniedError,
)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _claims(token: str) -> dict:
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
    )


def _org_data(name: str | None = None, org_type: OrgType = OrgType.buyer):
    return OrganizationCreate(
        name=name or f"Char Org {uuid.uuid4().hex[:8]}",
        org_type=org_type,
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


async def _login(db_session, user_id: uuid.UUID, org_id: uuid.UUID | None = None):
    service = IdentityService(db_session)
    return await service.login(await service.get_user(user_id), org_id)


@pytest.fixture
async def owner_with_org(db_session, make_user) -> tuple[uuid.UUID, uuid.UUID]:
    """(owner_id, org_id) of a fresh buyer organization."""
    owner_id = (await make_user()).id
    return owner_id, await _new_org(db_session, owner_id)


# ───────────────────────── Access token contents (Step 2.1) ─────────────────────────
async def test_characterization_access_token_carries_oldest_org_and_role(
    db_session, make_user
):
    """CURRENT: the access token carries ``org`` and ``role`` claims, taken from
    the user's OLDEST membership at sign-in, and has no ``sid`` claim.

    Step 2.1 removes ``org`` and ``role`` (authorization moves to the URL path
    plus a database check) and adds ``sid``.
    """
    user_id = (await make_user()).id
    first_org = await _new_org(db_session, user_id)
    older_org = await _new_org(db_session, user_id)
    # Every row in one test shares the transaction timestamp: make the second
    # membership explicitly older so the choice is deterministic.
    await db_session.execute(
        update(Memberships)
        .where(Memberships.user_id == user_id, Memberships.organization_id == older_org)
        .values(created_at=datetime.now(UTC) - timedelta(days=1))
    )
    await db_session.commit()
    await MembershipRepository(db_session).update_membership(
        user_id, older_org, role=MembershipType.viewer
    )
    await db_session.commit()

    claims = _claims((await _login(db_session, user_id)).access_token)

    assert claims["sub"] == str(user_id)
    assert claims["org"] == str(older_org) != str(first_org)
    assert claims["role"] == "viewer"
    assert claims["type"] == "access"
    assert "sid" not in claims


async def test_characterization_login_without_memberships_has_no_org_claim(
    db_session, make_user
):
    """CURRENT: a user without memberships gets ``org`` and ``role`` claims set
    to null. Step 2.1 removes both claims from every token."""
    user_id = (await make_user()).id
    claims = _claims((await _login(db_session, user_id)).access_token)
    assert claims["org"] is None and claims["role"] is None


async def test_characterization_login_into_a_foreign_organization_is_refused(
    db_session, make_user, owner_with_org
):
    """CURRENT contract: ``login(user, organization_id)`` binds the session to
    an organization and refuses one the user does not belong to, creating no
    session.

    Step 2.1 removes organization selection at sign-in (and
    ``organization_id`` from OTP verify); this test is then deleted, and the
    lasting guarantee moves to organization routes: a non-member gets 404.
    """
    _, foreign_org = owner_with_org
    outsider_id = (await make_user()).id
    service = IdentityService(db_session)
    outsider = await service.get_user(outsider_id)

    with pytest.raises(PermissionDeniedError):
        await service.login(outsider, foreign_org)

    sessions = await db_session.scalar(
        select(sa.func.count())
        .select_from(Sessions)
        .where(Sessions.user_id == outsider_id)
    )
    assert sessions == 0


# ───────────────────────── /me trusts the token (Step 2.1) ─────────────────────────
async def test_characterization_me_reports_the_token_role_not_the_database(
    client, db_session, owner_with_org
):
    """CURRENT: /me returns organization and role from the token, so a role
    change or a removal is not visible until the token is replaced.

    Step 2.1 makes /me list memberships read from the database.
    """
    user_id, org_id = owner_with_org
    tokens = await _login(db_session, user_id)
    memberships = MembershipRepository(db_session)
    await memberships.update_membership(user_id, org_id, role=MembershipType.viewer)
    await db_session.commit()

    after_demotion = await client.get("/v1/me", headers=_auth(tokens.access_token))
    await memberships.delete_membership(user_id, org_id)
    await db_session.commit()
    after_removal = await client.get("/v1/me", headers=_auth(tokens.access_token))

    assert await _members(db_session, org_id) == set()
    assert after_demotion.status_code == after_removal.status_code == 200
    assert after_demotion.json()["role"] == "owner"
    assert after_removal.json()["organization_id"] == str(org_id)
    assert after_removal.json()["role"] == "owner"


# ───────────────────────── Refresh and membership changes (Step 2.1) ─────────────────────────
async def test_characterization_refresh_reissues_the_role_claim_from_the_database(
    client, db_session, owner_with_org
):
    """CURRENT: refresh re-reads the membership, so the new token's ``role``
    claim reflects a role change, and the session keeps its organization.

    Step 2.1 removes the ``role`` and ``org`` claims; the lasting guarantee
    becomes "a role change applies on the next request", tested on
    organization routes.
    """
    user_id, org_id = owner_with_org
    tokens = await _login(db_session, user_id)
    await MembershipRepository(db_session).update_membership(
        user_id, org_id, role=MembershipType.viewer
    )
    await db_session.commit()

    r = await client.post(
        "/v1/auth/refresh", json={"refresh_token": tokens.refresh_token}
    )

    assert r.status_code == 200
    payload = decode_token(r.json()["access_token"])
    assert payload.role == "viewer" and payload.org_id == org_id


async def test_characterization_refresh_after_removal_silently_drops_the_org(
    client, db_session, owner_with_org, make_user
):
    """CURRENT: after removal from the organization bound to the session,
    refresh still succeeds and issues a token without organization or role.

    Step 2.1 replaces organization-bound sessions: tokens carry no
    organization authority and every organization request re-checks the
    membership in the database.
    """
    owner_id, org_id = owner_with_org
    member = await make_user()
    member_id, member_email = member.id, member.email
    service = IdentityService(db_session)
    await service.add_member(owner_id, org_id, MemberAdd(email=member_email))
    tokens = await _login(db_session, member_id, org_id)
    await service.remove_member(owner_id, org_id, member_id)

    r = await client.post(
        "/v1/auth/refresh", json={"refresh_token": tokens.refresh_token}
    )

    assert r.status_code == 200
    payload = decode_token(r.json()["access_token"])
    assert payload.org_id is None and payload.role is None
    assert (member_id, "member") not in await _members(db_session, org_id)


# ───────────────────────── Token lifetime vs. account state (Step 2.1) ─────────────────────────
async def test_characterization_access_token_survives_logout(
    client, db_session, make_user
):
    """CURRENT: logout revokes the refresh token only; the access token keeps
    working until it expires (up to ACCESS_TOKEN_EXPIRE_SECONDS).

    Step 2.1 MUST CHANGE this: the ``sid`` claim and a per-request session
    check make this request return 401.
    """
    user_id = (await make_user()).id
    tokens = await _login(db_session, user_id)

    out = await client.post(
        "/v1/auth/logout", json={"refresh_token": tokens.refresh_token}
    )
    me = await client.get("/v1/me", headers=_auth(tokens.access_token))
    refresh = await client.post(
        "/v1/auth/refresh", json={"refresh_token": tokens.refresh_token}
    )

    assert out.status_code == 204
    assert me.status_code == 200 and me.json()["id"] == str(user_id)
    assert refresh.status_code == 401


async def _staff_member(db_session, user_id: uuid.UUID) -> None:
    org = await OrganizationRepository(db_session).create_organization(
        f"Char Staff {uuid.uuid4().hex[:8]}", OrgType.staff, "x"
    )
    await MembershipRepository(db_session).create_membership(
        user_id, org.id, MembershipType.member
    )
    await db_session.commit()


async def test_characterization_access_token_survives_loss_of_email_verification(
    client, db_session, make_user
):
    """CURRENT: changing a user's email clears ``email_verified_at``
    (repository.update_user). The refresh token is then refused (Phase 1
    fail-closed rule, PRESERVED), but the existing access token keeps working
    on /me and, for staff, on /v1/admin until it expires.

    Step 2.1 MUST CHANGE the access-token part to 401, so an unverified
    account can never use a session (consistent with refresh). The exact rule
    is to be confirmed in the Step 2.1 authentication design document.
    """
    user_id = (await make_user()).id
    await _staff_member(db_session, user_id)
    tokens = await _login(db_session, user_id)
    await UserRepository(db_session).update_user(
        user_id, email=f"changed-{uuid.uuid4().hex[:8]}@example.com"
    )
    await db_session.commit()

    me = await client.get("/v1/me", headers=_auth(tokens.access_token))
    admin = await client.get("/v1/admin/factories", headers=_auth(tokens.access_token))
    refresh = await client.post(
        "/v1/auth/refresh", json={"refresh_token": tokens.refresh_token}
    )

    db_session.expire_all()
    user = await UserRepository(db_session).get_user_by_id(user_id)
    assert user is not None and user.email_verified_at is None
    assert me.status_code == 200
    assert admin.status_code == 200
    assert refresh.status_code == 401


async def test_characterization_deleted_users_token(client, db_session, make_user):
    """CURRENT: after the user row is deleted (memberships and sessions are
    removed by ON DELETE CASCADE), the still-unexpired access token gets:
    * /v1/me: 401 ``User no longer exists`` (PRESERVED by Step 2.1);
    * /v1/admin: 403 ``Staff access required``, because the staff check only
      finds no membership.

    Step 2.1 MUST CHANGE the /v1/admin result to 401: the per-request session
    check finds no session (deleted with the user) before any authorization.
    """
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
    assert me.status_code == 401 and me.json()["message"] == "User no longer exists"
    assert admin.status_code == 403
    assert admin.json()["message"] == "Staff access required"


# ───────────────────────── Staff detection (Steps 2.3 and 2.7) ─────────────────────────
@pytest.mark.parametrize("role", list(MembershipType))
async def test_characterization_any_role_in_a_staff_org_is_staff(
    db_session, make_user, role
):
    """CURRENT: platform staff = a membership with ANY role in ANY ``staff``
    organization. Several staff organizations can exist.

    Step 2.3 allows only one staff organization (database index); step 2.7
    grades staff permissions by role.
    """
    user_id = (await make_user()).id
    orgs = OrganizationRepository(db_session)
    first = await orgs.create_organization(
        f"Staff A {uuid.uuid4().hex[:6]}", OrgType.staff, "x"
    )
    await orgs.create_organization(
        f"Staff B {uuid.uuid4().hex[:6]}", OrgType.staff, "x"
    )
    await MembershipRepository(db_session).create_membership(user_id, first.id, role)
    await db_session.commit()

    assert await MembershipRepository(db_session).user_is_platform_staff(user_id)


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
async def test_characterization_names_are_unique_but_case_sensitive(
    db_session, make_user
):
    """CURRENT: organization names are globally unique (uq_organizations_name),
    compared case-sensitively.

    Step 2.3 removes the uniqueness entirely (decision Q2): names are display
    attributes, ids are the identity.
    """
    user_id = (await make_user()).id
    service = IdentityService(db_session)
    name = f"Acme {uuid.uuid4().hex[:8]}"

    lower = await service.create_organization(user_id, _org_data(name))
    upper = await service.create_organization(user_id, _org_data(name.upper()))
    assert lower.id != upper.id

    with pytest.raises(IntegrityError, match="uq_organizations_name"):
        async with db_session.begin_nested():
            await OrganizationRepository(db_session).create_organization(
                name, OrgType.buyer, "Cairo"
            )


def test_characterization_address_is_required():
    """CURRENT: address is mandatory (schema and NOT NULL column).
    Steps 2.3 (column) and 2.4 (schema) make it optional (Q12)."""
    with pytest.raises(ValidationError):
        OrganizationCreate(name="No Address", org_type=OrgType.buyer)  # type: ignore[call-arg]


def test_characterization_identity_schemas_ignore_unknown_fields():
    """CURRENT: identity request schemas silently drop unknown fields
    (no ``extra="forbid"``), e.g. a client-sent ``verified``.

    Steps 2.4 (OrganizationCreate), 2.5 (MemberRoleUpdate) and 2.6 (MemberAdd
    replaced by invitations) reject unknown fields with 422.
    """
    org = OrganizationCreate(
        name="Extra",
        org_type=OrgType.factory,
        address="x",
        verified=True,  # type: ignore[call-arg]
    )
    member = MemberAdd(email="a@example.com", organization_id=str(uuid.uuid4()))  # type: ignore[call-arg]
    role = MemberRoleUpdate(role=MembershipType.member, user_id=str(uuid.uuid4()))  # type: ignore[call-arg]

    assert "verified" not in org.model_dump()
    assert "organization_id" not in member.model_dump()
    assert "user_id" not in role.model_dump()


async def test_characterization_database_accepts_any_type_and_role_text(
    db_session, make_user
):
    """CURRENT: ``organizations.type`` and ``memberships.role`` are plain
    varchar(20) columns without CHECK constraints: arbitrary text is stored.

    Step 2.3 adds CHECK constraints; these inserts must then fail.
    """
    user_id = (await make_user()).id
    async with db_session.begin_nested() as nested:
        org_id = (
            await db_session.execute(
                sa.text(
                    "INSERT INTO organizations (id, name, type, verified, address,"
                    " created_at, updated_at) VALUES (gen_random_uuid(), :n,"
                    " 'bogus', false, 'x', now(), now()) RETURNING id"
                ),
                {"n": f"Bogus {uuid.uuid4().hex[:8]}"},
            )
        ).scalar_one()
        await db_session.execute(
            sa.text(
                "INSERT INTO memberships (id, user_id, organization_id, role,"
                " created_at, updated_at) VALUES (gen_random_uuid(), :u, :o,"
                " 'superuser', now(), now())"
            ),
            {"u": user_id, "o": org_id},
        )
        stored = (
            await db_session.execute(
                sa.text(
                    "SELECT o.type, m.role FROM organizations o JOIN memberships m"
                    " ON m.organization_id = o.id WHERE o.id = :o"
                ),
                {"o": org_id},
            )
        ).one()
        await nested.rollback()

    assert tuple(stored) == ("bogus", "superuser")


# ───────────────────────── Members ─────────────────────────
async def test_characterization_owner_can_add_a_member_directly_as_owner(
    db_session, owner_with_org, make_user
):
    """CURRENT: an owner adds any registered user by email, with any role
    including ``owner``, without the user's consent.

    Step 2.6 replaces direct adds with invitations limited to member/viewer.
    """
    owner_id, org_id = owner_with_org
    target = await make_user()
    target_id, target_email = target.id, target.email

    await IdentityService(db_session).add_member(
        owner_id, org_id, MemberAdd(email=target_email, role=MembershipType.owner)
    )

    assert await _members(db_session, org_id) == {
        (owner_id, "owner"),
        (target_id, "owner"),
    }


async def test_owner_can_demote_another_owner_while_one_remains(
    db_session, owner_with_org, make_user
):
    """Lasting behavior (decision O5: owners are peers)."""
    owner_id, org_id = owner_with_org
    co_owner = await make_user()
    co_owner_id, co_owner_email = co_owner.id, co_owner.email
    service = IdentityService(db_session)
    await service.add_member(
        owner_id, org_id, MemberAdd(email=co_owner_email, role=MembershipType.owner)
    )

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
    emails = (member_b.email, member_b2.email)
    ids["org_a"] = await _new_org(db_session, owner_a)
    ids["org_b"] = await _new_org(db_session, owner_b)
    service = IdentityService(db_session)
    for email in emails:
        await service.add_member(owner_b, ids["org_b"], MemberAdd(email=email))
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
        await service.add_member(
            ids["owner_a"], ids["org_b"], MemberAdd(email=ids["stranger_email"])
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
