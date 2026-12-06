"""Step 2.6: invitation service rules without HTTP (design 3, 5, 6; tests in 10).

Lock order (the organization row is the first lock of every mutation, the
invitation row second), state transitions consistent with the table's
CHECKs, the expired-row replacement, and atomicity of accept (an audit
failure leaves no membership). Every assertion reads the database.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select, update

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.modules.identity.invitation_service import (
    INVITATION_TTL,
    AlreadyMemberError,
    InvitationNotFoundError,
    InvitationService,
)
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    OrganizationInvitations,
    OrgType,
    Users,
)
from packly.modules.identity.repository import MembershipRepository
from packly.modules.identity.schemas import OrganizationCreate
from packly.modules.identity.service import IdentityService, PermissionDeniedError

OWNER, MEMBER, VIEWER = (
    MembershipType.owner,
    MembershipType.member,
    MembershipType.viewer,
)


async def _org(db, owner_id: uuid.UUID) -> uuid.UUID:
    org = await IdentityService(db).create_organization(
        owner_id,
        OrganizationCreate(name=f"Inv {uuid.uuid4().hex[:6]}", type=OrgType.buyer),
    )
    return org.id


async def _invitee(db, make_user) -> tuple[uuid.UUID, str]:
    user = await make_user()
    email = f"svc{uuid.uuid4().hex[:10]}@example.com"
    await db.execute(update(Users).where(Users.id == user.id).values(email=email))
    await db.commit()
    return user.id, email


async def _row(db, invitation_id):
    db.expire_all()
    return await db.get(OrganizationInvitations, invitation_id)


async def _count(db, model, **where) -> int:
    query = select(func.count()).select_from(model)
    for key, value in where.items():
        query = query.where(getattr(model, key) == value)
    return await db.scalar(query)


@pytest.fixture
async def setup(db_session, make_user):
    owner = (await make_user()).id
    org = await _org(db_session, owner)
    return {"owner": owner, "org": org}


def _recording(db):
    engine = db.bind.sync_engine
    statements: list[str] = []

    def _record(conn, cursor, statement, *args):
        statements.append(" ".join(statement.split()).lower())

    return engine, statements, _record


def _real(statements: list[str]) -> list[str]:
    return [s for s in statements if not s.startswith(("savepoint", "release"))]


@pytest.mark.parametrize("operation", ["create", "revoke", "accept", "decline"])
async def test_every_mutation_locks_the_organization_first(
    db_session, setup, make_user, operation
):
    service = InvitationService(db_session)
    user_id, email = await _invitee(db_session, make_user)
    pending = await service.create(
        setup["owner"], setup["org"], email=email, role=MEMBER
    )
    engine, statements, record = _recording(db_session)
    event.listen(engine, "before_cursor_execute", record)
    try:
        if operation == "create":
            await service.create(
                setup["owner"],
                setup["org"],
                email=f"other{uuid.uuid4().hex[:8]}@example.com",
                role=VIEWER,
            )
        elif operation == "revoke":
            await service.revoke(setup["owner"], setup["org"], pending.id)
        elif operation == "accept":
            await service.accept(user_id, pending.id)
        else:
            await service.decline(user_id, pending.id)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    locks = [s for s in _real(statements) if s.endswith("for update")]
    assert "from organizations" in locks[0], locks
    # The invitation row, when locked, is locked after the organization.
    for later in locks[1:]:
        assert "from organizations" not in later


async def test_states_satisfy_the_table_checks(db_session, setup, make_user):
    service = InvitationService(db_session)
    rows = {}
    expected = {}
    for status in ("accepted", "declined", "revoked"):
        user_id, email = await _invitee(db_session, make_user)
        inv = await service.create(
            setup["owner"], setup["org"], email=email, role=VIEWER
        )
        if status == "accepted":
            await service.accept(user_id, inv.id)
        elif status == "declined":
            await service.decline(user_id, inv.id)
        else:
            await service.revoke(setup["owner"], setup["org"], inv.id)
        row = await _row(db_session, inv.id)
        rows[status] = (row.status, row.responded_at is not None, row.accepted_user_id)
        expected[status] = user_id if status == "accepted" else None

    for status, (actual, responded, accepted_user) in rows.items():
        assert (actual, responded, accepted_user) == (status, True, expected[status])


async def test_new_invitation_expires_after_the_ttl(db_session, setup, make_user):
    _, email = await _invitee(db_session, make_user)
    before = datetime.now(UTC)
    inv = await InvitationService(db_session).create(
        setup["owner"], setup["org"], email=email, role=MEMBER
    )
    row = await _row(db_session, inv.id)
    assert (row.status, row.responded_at, row.invited_by_user_id) == (
        "pending",
        None,
        setup["owner"],
    )
    assert (
        before + INVITATION_TTL <= row.expires_at <= datetime.now(UTC) + INVITATION_TTL
    )


async def test_an_expired_pending_row_is_replaced(db_session, setup, make_user):
    service = InvitationService(db_session)
    _, email = await _invitee(db_session, make_user)
    old = await service.create(setup["owner"], setup["org"], email=email, role=MEMBER)
    await db_session.execute(
        update(OrganizationInvitations)
        .where(OrganizationInvitations.id == old.id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()
    new = await service.create(setup["owner"], setup["org"], email=email, role=VIEWER)
    assert new.id != old.id
    old_row = await _row(db_session, old.id)
    assert (old_row.status, old_row.responded_at is not None) == ("expired", True)
    assert (
        await _count(
            db_session,
            OrganizationInvitations,
            organization_id=setup["org"],
            status="pending",
        )
        == 1
    )


async def test_only_an_owner_creates_or_revokes(db_session, setup, make_user):
    service = InvitationService(db_session)
    member = (await make_user()).id
    await MembershipRepository(db_session).create_membership(
        member, setup["org"], MEMBER
    )
    await db_session.commit()
    with pytest.raises(PermissionDeniedError):
        await service.create(member, setup["org"], email="x@example.com", role=VIEWER)
    _, email = await _invitee(db_session, make_user)
    inv = await service.create(setup["owner"], setup["org"], email=email, role=VIEWER)
    with pytest.raises(PermissionDeniedError):
        await service.revoke(member, setup["org"], inv.id)
    assert (await _row(db_session, inv.id)).status == "pending"


async def test_accept_refuses_an_existing_member_and_changes_nothing(
    db_session, setup, make_user
):
    service = InvitationService(db_session)
    user_id, email = await _invitee(db_session, make_user)
    inv = await service.create(setup["owner"], setup["org"], email=email, role=VIEWER)
    await MembershipRepository(db_session).create_membership(
        user_id, setup["org"], MEMBER
    )
    await db_session.commit()
    with pytest.raises(AlreadyMemberError):
        await service.accept(user_id, inv.id)
    assert (await _row(db_session, inv.id)).status == "pending"


async def test_audit_failure_rolls_back_the_accept(
    db_session, setup, make_user, monkeypatch
):
    service = InvitationService(db_session)
    user_id, email = await _invitee(db_session, make_user)
    inv = await service.create(setup["owner"], setup["org"], email=email, role=VIEWER)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record", _boom)
    with pytest.raises(RuntimeError):
        await service.accept(user_id, inv.id)
    monkeypatch.undo()

    assert (await _row(db_session, inv.id)).status == "pending"
    assert (
        await _count(
            db_session, Memberships, organization_id=setup["org"], user_id=user_id
        )
        == 0
    )
    assert (
        await _count(
            db_session,
            AuditEvents,
            organization_id=setup["org"],
            action="invitation.accepted",
        )
        == 0
    )


async def test_another_users_invitation_is_not_found(db_session, setup, make_user):
    service = InvitationService(db_session)
    _, email = await _invitee(db_session, make_user)
    stranger, _ = await _invitee(db_session, make_user)
    inv = await service.create(setup["owner"], setup["org"], email=email, role=VIEWER)
    for call in (service.accept, service.decline):
        with pytest.raises(InvitationNotFoundError):
            await call(stranger, inv.id)
    assert (await _row(db_session, inv.id)).status == "pending"
