"""Step 2.5.1: member management service and repository (design 7, 8.2–8.6,
10, 11; tests in 15.1).

Memberships are seeded through the repository (not ``add_member``, which
Step 2.6 replaces). Every assertion reads columns from the database.
"""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.core.db_errors import is_db_unavailable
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
from packly.modules.identity.schemas import (
    MemberRead,
    MemberRoleUpdate,
    OrganizationCreate,
    OwnershipTransferCreate,
    OwnershipTransferResult,
)
from packly.modules.identity.service import (
    ActorNotMemberError,
    AlreadyOwnerError,
    IdentityService,
    LastOwnerError,
    MembershipNotFoundError,
    OrganizationNotFoundError,
    PermissionDeniedError,
    SelfTransferError,
)
from tests import GUARD

OWNER, MEMBER, VIEWER = (
    MembershipType.owner,
    MembershipType.member,
    MembershipType.viewer,
)


# ───────────────────────── helpers ─────────────────────────
async def _org(db_session, owner_id: uuid.UUID) -> uuid.UUID:
    org = await IdentityService(db_session).create_organization(
        owner_id,
        OrganizationCreate(name=f"Members {uuid.uuid4().hex[:6]}", type=OrgType.buyer),
    )
    return org.id


async def _join(db_session, org_id, user_id, role: MembershipType) -> None:
    await MembershipRepository(db_session).create_membership(user_id, org_id, role)
    await db_session.commit()


async def _members(db_session, org_id) -> set[tuple[uuid.UUID, str]]:
    rows = await db_session.execute(
        select(Memberships.user_id, Memberships.role).where(
            Memberships.organization_id == org_id
        )
    )
    return {(r.user_id, MembershipType(r.role).value) for r in rows}


async def _owners(db_session, org_id) -> set[uuid.UUID]:
    return {u for u, role in await _members(db_session, org_id) if role == "owner"}


async def _events(db_session, org_id) -> list:
    """Member-management events of one organization, oldest first."""
    rows = await db_session.execute(
        select(
            AuditEvents.action,
            AuditEvents.actor_type,
            AuditEvents.actor_user_id,
            AuditEvents.organization_id,
            AuditEvents.target_type,
            AuditEvents.target_id,
            AuditEvents.target_user_id,
            AuditEvents.event_metadata,
        )
        .where(
            AuditEvents.organization_id == org_id,
            AuditEvents.action != "organization.created",
        )
        .order_by(AuditEvents.occurred_at, AuditEvents.id)
    )
    return list(rows.all())


@pytest.fixture
async def team(db_session, make_user):
    """Organization with owner A, member M and viewer V (plain ids)."""
    a, m, v, outsider = (
        (await make_user()).id,
        (await make_user()).id,
        (await make_user()).id,
        (await make_user()).id,
    )
    org = await _org(db_session, a)
    await _join(db_session, org, m, MEMBER)
    await _join(db_session, org, v, VIEWER)
    return {"org": org, "a": a, "m": m, "v": v, "outsider": outsider}


async def _staff_org(db_session) -> uuid.UUID:
    existing = await db_session.scalar(
        select(Organizations.id).where(Organizations.type == OrgType.staff)
    )
    if existing is not None:
        return existing
    org = await OrganizationRepository(db_session).create_organization(
        f"Staff {uuid.uuid4().hex[:8]}", OrgType.staff, "x"
    )
    await db_session.commit()
    return org.id


# ───────────────────────── repository ─────────────────────────
async def test_list_members_page_is_org_scoped_with_user_columns(db_session, team):
    other = await _org(db_session, team["outsider"])
    repo = MembershipRepository(db_session)

    rows = await repo.list_members_page(team["org"], after=None, limit=10)

    assert {r.user_id for r in rows} == {team["a"], team["m"], team["v"]}
    assert all(r.email and r.name for r in rows)
    assert not any(hasattr(r, "phone") for r in rows)
    assert team["outsider"] not in {
        r.user_id
        for r in await repo.list_members_page(team["org"], after=None, limit=10)
    }
    assert {
        r.user_id for r in await repo.list_members_page(other, after=None, limit=10)
    } == {team["outsider"]}


async def test_list_members_page_keyset_handles_equal_created_at(db_session, make_user):
    owner = (await make_user()).id
    org = await _org(db_session, owner)
    for _ in range(4):
        await _join(db_session, org, (await make_user()).id, MEMBER)
    # Force every membership to the same timestamp: the id breaks the tie.
    same = datetime(2026, 1, 1, tzinfo=UTC)
    await db_session.execute(
        update(Memberships)
        .where(Memberships.organization_id == org)
        .values(created_at=same)
        .execution_options(synchronize_session=False)
    )
    await db_session.commit()
    repo = MembershipRepository(db_session)

    seen: list[uuid.UUID] = []
    after = None
    while True:
        rows = await repo.list_members_page(org, after=after, limit=2 + 1)
        page = rows[:2]
        seen += [r.membership_id for r in page]
        if len(rows) <= 2:
            break
        after = (page[-1].created_at, page[-1].membership_id)

    assert len(seen) == 5 == len(set(seen))
    assert seen == sorted(seen)


async def test_membership_row_and_core_writes_are_org_scoped(db_session, team):
    other = await _org(db_session, team["outsider"])
    repo = MembershipRepository(db_session)

    row = await repo.membership_row(team["org"], team["m"])
    assert row is not None and row.role == MEMBER and row.user_id == team["m"]
    assert await repo.membership_row(other, team["m"]) is None

    assert await repo.set_role(other, team["m"], VIEWER) is False
    assert await repo.delete_member(other, team["m"]) is False
    assert await repo.set_role(team["org"], team["m"], VIEWER) is True
    assert (await repo.membership_row(team["org"], team["m"])).role == VIEWER
    assert await repo.delete_member(team["org"], team["m"]) is True
    assert await repo.membership_row(team["org"], team["m"]) is None


# ───────────────────────── list ─────────────────────────
async def test_service_list_members_page_returns_member_reads(db_session, team):
    rows = await IdentityService(db_session).list_members_page(
        team["org"], after=None, limit=50
    )
    reads = {r.member.user.id: r.member for r in rows}
    assert set(reads) == {team["a"], team["m"], team["v"]}
    assert isinstance(reads[team["a"]], MemberRead)
    assert reads[team["a"]].role == OWNER
    assert set(MemberRead.model_fields) == {"user", "role", "joined_at"}
    assert set(reads[team["m"]].user.model_dump()) == {"id", "name", "email"}


# ───────────────────────── role change ─────────────────────────
@pytest.mark.parametrize(
    ("start", "to"),
    [
        (MEMBER, VIEWER),
        (MEMBER, OWNER),
        (VIEWER, MEMBER),
        (VIEWER, OWNER),
        (OWNER, MEMBER),
        (OWNER, VIEWER),
    ],
)
async def test_role_change_every_pair_is_audited(
    db_session, team, make_user, start, to
):
    target = (await make_user()).id
    await _join(db_session, team["org"], target, start)

    result = await IdentityService(db_session).change_member_role(
        team["a"], team["org"], target, MemberRoleUpdate(role=to)
    )

    assert isinstance(result, MemberRead)
    assert result.role == to and result.user.id == target
    assert (target, to.value) in await _members(db_session, team["org"])
    [ev] = await _events(db_session, team["org"])
    assert ev.action == "membership.role_changed"
    assert ev.actor_type == "user" and ev.actor_user_id == team["a"]
    assert ev.target_type == "user"
    assert ev.target_id == target and ev.target_user_id == target
    assert ev.event_metadata == {"from_role": start.value, "to_role": to.value}


async def test_role_change_to_the_current_role_is_a_no_op(db_session, team):
    before = await _members(db_session, team["org"])

    result = await IdentityService(db_session).change_member_role(
        team["a"], team["org"], team["m"], MemberRoleUpdate(role=MEMBER)
    )

    assert result.role == MEMBER
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


async def test_sole_owner_cannot_demote_themselves(db_session, team):
    before = await _members(db_session, team["org"])
    with pytest.raises(LastOwnerError):
        await IdentityService(db_session).change_member_role(
            team["a"], team["org"], team["a"], MemberRoleUpdate(role=MEMBER)
        )
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


async def test_owner_can_demote_themselves_when_a_co_owner_exists(
    db_session, team, make_user
):
    b = (await make_user()).id
    await _join(db_session, team["org"], b, OWNER)

    await IdentityService(db_session).change_member_role(
        team["a"], team["org"], team["a"], MemberRoleUpdate(role=MEMBER)
    )

    assert await _owners(db_session, team["org"]) == {b}


async def test_role_change_refusals(db_session, team, make_user):
    service = IdentityService(db_session)
    before = await _members(db_session, team["org"])
    other = await _org(db_session, team["outsider"])
    unknown = uuid.uuid4()

    with pytest.raises(ActorNotMemberError):
        await service.change_member_role(
            team["outsider"], team["org"], team["m"], MemberRoleUpdate(role=VIEWER)
        )
    for actor in (team["m"], team["v"]):
        with pytest.raises(PermissionDeniedError) as info:
            await service.change_member_role(
                actor, team["org"], team["m"], MemberRoleUpdate(role=VIEWER)
            )
        assert not isinstance(info.value, ActorNotMemberError)
    for target in (unknown, team["outsider"]):
        with pytest.raises(MembershipNotFoundError):
            await service.change_member_role(
                team["a"], team["org"], target, MemberRoleUpdate(role=VIEWER)
            )
    with pytest.raises(OrganizationNotFoundError):
        await service.change_member_role(
            team["a"], uuid.uuid4(), team["m"], MemberRoleUpdate(role=VIEWER)
        )

    assert await _members(db_session, team["org"]) == before
    assert await _members(db_session, other) == {(team["outsider"], "owner")}
    assert await _events(db_session, team["org"]) == []


def test_actor_not_member_is_a_permission_denied_error():
    """The lasting characterization test expects PermissionDeniedError for an
    owner of A acting on B (design 10.4)."""
    assert issubclass(ActorNotMemberError, PermissionDeniedError)


# ───────────────────────── remove / leave ─────────────────────────
@pytest.mark.parametrize("role", [MEMBER, VIEWER, OWNER])
async def test_owner_removes_a_member_viewer_or_co_owner(
    db_session, team, make_user, role
):
    target = (await make_user()).id
    await _join(db_session, team["org"], target, role)

    assert (
        await IdentityService(db_session).remove_member(team["a"], team["org"], target)
        is None
    )

    assert target not in {u for u, _ in await _members(db_session, team["org"])}
    [ev] = await _events(db_session, team["org"])
    assert ev.action == "membership.removed"
    assert ev.actor_user_id == team["a"]
    assert ev.target_type == "user"
    assert ev.target_id == target and ev.target_user_id == target
    assert ev.event_metadata == {"role": role.value}


@pytest.mark.parametrize("who", ["m", "v"])
async def test_member_and_viewer_can_leave(db_session, team, who):
    actor = team[who]
    role = "member" if who == "m" else "viewer"

    await IdentityService(db_session).remove_member(actor, team["org"], actor)

    assert actor not in {u for u, _ in await _members(db_session, team["org"])}
    [ev] = await _events(db_session, team["org"])
    assert ev.action == "membership.left"
    assert ev.actor_user_id == actor and ev.target_user_id == actor
    assert ev.event_metadata == {"role": role}


async def test_co_owner_can_leave_while_another_owner_remains(
    db_session, team, make_user
):
    b = (await make_user()).id
    await _join(db_session, team["org"], b, OWNER)

    await IdentityService(db_session).remove_member(b, team["org"], b)

    assert await _owners(db_session, team["org"]) == {team["a"]}


async def test_sole_owner_cannot_be_removed_or_leave(db_session, team, make_user):
    service = IdentityService(db_session)
    before = await _members(db_session, team["org"])
    with pytest.raises(LastOwnerError):
        await service.remove_member(team["a"], team["org"], team["a"])
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


async def test_non_owner_cannot_remove_another_even_unknown(db_session, team):
    service = IdentityService(db_session)
    before = await _members(db_session, team["org"])
    for actor in (team["m"], team["v"]):
        for target in (team["a"], team["v"], team["m"], uuid.uuid4()):
            if target == actor:
                continue
            with pytest.raises(PermissionDeniedError) as info:
                await service.remove_member(actor, team["org"], target)
            assert not isinstance(info.value, ActorNotMemberError)
    with pytest.raises(ActorNotMemberError):
        await service.remove_member(team["outsider"], team["org"], team["m"])
    with pytest.raises(ActorNotMemberError):
        await service.remove_member(team["outsider"], team["org"], team["outsider"])
    with pytest.raises(MembershipNotFoundError):
        await service.remove_member(team["a"], team["org"], uuid.uuid4())
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


# ───────────────────────── transfer (design 8.4 table) ─────────────────────────
@pytest.mark.parametrize("target_role", [MEMBER, VIEWER])
@pytest.mark.parametrize("previous", ["keep_owner", "member", "viewer"])
async def test_transfer_to_a_member_or_viewer(
    db_session, team, make_user, target_role, previous
):
    target = (await make_user()).id
    await _join(db_session, team["org"], target, target_role)

    result = await IdentityService(db_session).transfer_ownership(
        team["a"],
        team["org"],
        OwnershipTransferCreate(target_user_id=target, previous_owner=previous),
    )

    caller_role = "owner" if previous == "keep_owner" else previous
    assert isinstance(result, OwnershipTransferResult)
    assert result.target.user.id == target and result.target.role == OWNER
    assert result.previous_owner.user.id == team["a"]
    assert result.previous_owner.role.value == caller_role
    members = await _members(db_session, team["org"])
    assert (target, "owner") in members and (team["a"], caller_role) in members
    [ev] = await _events(db_session, team["org"])
    assert ev.action == "ownership.transferred"
    assert ev.actor_user_id == team["a"]
    assert ev.target_type == "user"
    assert ev.target_id == target and ev.target_user_id == target
    assert ev.event_metadata == {"previous_owner_role": caller_role}


async def test_transfer_to_a_co_owner_with_keep_owner_is_already_owner(
    db_session, team, make_user
):
    b = (await make_user()).id
    await _join(db_session, team["org"], b, OWNER)
    before = await _members(db_session, team["org"])

    with pytest.raises(AlreadyOwnerError):
        await IdentityService(db_session).transfer_ownership(
            team["a"],
            team["org"],
            OwnershipTransferCreate(target_user_id=b, previous_owner="keep_owner"),
        )

    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


@pytest.mark.parametrize("previous", ["member", "viewer"])
async def test_transfer_to_a_co_owner_steps_the_caller_down(
    db_session, team, make_user, previous
):
    b = (await make_user()).id
    await _join(db_session, team["org"], b, OWNER)

    result = await IdentityService(db_session).transfer_ownership(
        team["a"],
        team["org"],
        OwnershipTransferCreate(target_user_id=b, previous_owner=previous),
    )

    assert result.target.role == OWNER and result.previous_owner.role.value == previous
    assert await _owners(db_session, team["org"]) == {b}
    assert (team["a"], previous) in await _members(db_session, team["org"])
    events = await _events(db_session, team["org"])
    assert [e.action for e in events] == ["ownership.transferred"]
    assert events[0].event_metadata == {"previous_owner_role": previous}


@pytest.mark.parametrize("previous", ["keep_owner", "member", "viewer"])
async def test_transfer_to_self_is_refused(db_session, team, previous):
    before = await _members(db_session, team["org"])
    with pytest.raises(SelfTransferError):
        await IdentityService(db_session).transfer_ownership(
            team["a"],
            team["org"],
            OwnershipTransferCreate(target_user_id=team["a"], previous_owner=previous),
        )
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


async def test_transfer_refusals(db_session, team):
    service = IdentityService(db_session)
    other = await _org(db_session, team["outsider"])
    before = await _members(db_session, team["org"])

    for target in (uuid.uuid4(), team["outsider"]):
        with pytest.raises(MembershipNotFoundError):
            await service.transfer_ownership(
                team["a"],
                team["org"],
                OwnershipTransferCreate(target_user_id=target, previous_owner="member"),
            )
    for actor in (team["m"], team["v"]):
        with pytest.raises(PermissionDeniedError) as info:
            await service.transfer_ownership(
                actor,
                team["org"],
                OwnershipTransferCreate(
                    target_user_id=team["v"], previous_owner="member"
                ),
            )
        assert not isinstance(info.value, ActorNotMemberError)
    with pytest.raises(ActorNotMemberError):
        await service.transfer_ownership(
            team["outsider"],
            team["org"],
            OwnershipTransferCreate(target_user_id=team["m"], previous_owner="member"),
        )

    assert await _members(db_session, team["org"]) == before
    assert await _members(db_session, other) == {(team["outsider"], "owner")}
    assert await _events(db_session, team["org"]) == []


async def test_staff_organization_follows_the_same_member_rules(db_session, make_user):
    """INVERTED in Step 2.7 (U8): the staff organization was unreachable
    here; its team is now managed through the same rules, with "owner"
    meaning staff owner (plan 1.3). The router admits only its members."""
    staff_org = await _staff_org(db_session)
    owner, member = (await make_user()).id, (await make_user()).id
    await _join(db_session, staff_org, owner, OWNER)
    await _join(db_session, staff_org, member, MEMBER)
    service = IdentityService(db_session)

    with pytest.raises(PermissionDeniedError):
        await service.change_member_role(
            member, staff_org, owner, MemberRoleUpdate(role=VIEWER)
        )
    await service.change_member_role(
        owner, staff_org, member, MemberRoleUpdate(role=VIEWER)
    )
    assert (member, "viewer") in await _members(db_session, staff_org)
    await service.remove_member(member, staff_org, member)  # leaving
    assert member not in {u for u, _ in await _members(db_session, staff_org)}
    events = await _events(db_session, staff_org)
    [event] = [
        e for e in events if e.action == "membership.left" and e.actor_user_id == member
    ]
    assert event.actor_user_id == member


# ───────────────────────── atomicity and lock order ─────────────────────────
async def test_audit_failure_rolls_back_the_whole_transfer(
    db_session, team, monkeypatch
):
    def _boom(*args, **kwargs):
        raise RuntimeError("audit store failed")

    monkeypatch.setattr(audit, "record", _boom)
    before = await _members(db_session, team["org"])

    with pytest.raises(RuntimeError):
        await IdentityService(db_session).transfer_ownership(
            team["a"],
            team["org"],
            OwnershipTransferCreate(target_user_id=team["m"], previous_owner="viewer"),
        )
    with pytest.raises(RuntimeError):
        await IdentityService(db_session).change_member_role(
            team["a"], team["org"], team["m"], MemberRoleUpdate(role=OWNER)
        )
    with pytest.raises(RuntimeError):
        await IdentityService(db_session).remove_member(
            team["a"], team["org"], team["m"]
        )

    monkeypatch.undo()
    assert await _members(db_session, team["org"]) == before
    assert await _events(db_session, team["org"]) == []


def _first_index(statements: list[str], predicate) -> int:
    return next(i for i, s in enumerate(statements) if predicate(s))


@pytest.mark.parametrize("operation", ["patch", "delete", "leave", "transfer"])
async def test_every_mutation_locks_the_organization_first(db_session, team, operation):
    service = IdentityService(db_session)
    engine = db_session.bind.sync_engine
    statements: list[str] = []

    def _record(conn, cursor, statement, *args):
        statements.append(" ".join(statement.split()).lower())

    event.listen(engine, "before_cursor_execute", _record)
    try:
        if operation == "patch":
            await service.change_member_role(
                team["a"], team["org"], team["m"], MemberRoleUpdate(role=VIEWER)
            )
        elif operation == "delete":
            await service.remove_member(team["a"], team["org"], team["m"])
        elif operation == "leave":
            await service.remove_member(team["v"], team["org"], team["v"])
        else:
            await service.transfer_ownership(
                team["a"],
                team["org"],
                OwnershipTransferCreate(
                    target_user_id=team["m"], previous_owner="member"
                ),
            )
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    real = [s for s in statements if not s.startswith(("savepoint", "release"))]
    assert "from organizations" in real[0] and real[0].endswith("for update")
    first_membership = _first_index(real, lambda s: "memberships" in s)
    assert first_membership > 0


# ───────────────────────── deadlock classification (approved, isolated) ─────────
async def test_deadlock_is_a_dbapi_error_not_unavailable():
    """Design 10.3: the single, deliberate deadlock (approved 2026-12-06).

    Two independent connections to packly_test take two transaction-scoped
    advisory locks in opposite order. No row is read or written and both
    transactions roll back, so no data changes. The loser's error must be a
    plain DBAPIError with SQLSTATE 40P01, which ``is_db_unavailable`` does not
    classify as an outage (so the API answers 500, never 503, and never retries).
    """
    engine = create_async_engine(GUARD.database_url, poolclass=NullPool)
    k1, k2 = (uuid.uuid4().int % 2**62 for _ in range(2))
    try:
        async with engine.connect() as c1, engine.connect() as c2:
            db = (await c1.execute(text("SELECT current_database()"))).scalar()
            assert db is not None and db.endswith("_test")
            await c1.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": k1})
            await c2.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": k2})

            async def _take(conn, key):
                try:
                    await conn.execute(
                        text("SELECT pg_advisory_xact_lock(:k)"), {"k": key}
                    )
                except DBAPIError as exc:
                    await conn.rollback()
                    return exc
                return None

            first = asyncio.create_task(_take(c1, k2))
            await asyncio.sleep(0.2)
            second = asyncio.create_task(_take(c2, k1))
            results = await asyncio.wait_for(asyncio.gather(first, second), timeout=20)
            await c1.rollback()
            await c2.rollback()
    finally:
        await engine.dispose()

    errors = [r for r in results if r is not None]
    assert len(errors) == 1
    error = errors[0]
    # SQLAlchemy >= 2.1.10 wraps the deadlock as OperationalError (a
    # DBAPIError subclass); the guarantees below are what matter.
    assert isinstance(error, DBAPIError)
    assert getattr(error.orig, "sqlstate", None) == "40P01"
    assert type(error.orig.__cause__).__name__ == "DeadlockDetectedError"
    assert error.connection_invalidated is False
    assert is_db_unavailable(error) is False


@pytest.mark.parametrize("operation", ["transfer", "change_role", "remove"])
async def test_a_former_owner_cannot_act_on_a_stale_owner_role(
    db_session, team, operation
):
    """C5a class, sequential and deterministic: after A's committed step-down
    (transfer to M as ``member``), the service itself refuses every owner
    action by A. The authority comes from the row re-read under the lock,
    never from what A was earlier (design 10.2)."""
    service = IdentityService(db_session)
    await service.transfer_ownership(
        team["a"],
        team["org"],
        OwnershipTransferCreate(target_user_id=team["m"], previous_owner="member"),
    )
    members_after_step_down = await _members(db_session, team["org"])
    events_after_step_down = await _events(db_session, team["org"])
    assert (team["a"], "member") in members_after_step_down

    actions = {
        "transfer": lambda: service.transfer_ownership(
            team["a"],
            team["org"],
            OwnershipTransferCreate(target_user_id=team["v"], previous_owner="member"),
        ),
        "change_role": lambda: service.change_member_role(
            team["a"], team["org"], team["v"], MemberRoleUpdate(role=OWNER)
        ),
        "remove": lambda: service.remove_member(team["a"], team["org"], team["v"]),
    }
    with pytest.raises(PermissionDeniedError) as info:
        await actions[operation]()
    assert not isinstance(info.value, ActorNotMemberError)
    assert await _members(db_session, team["org"]) == members_after_step_down
    assert await _events(db_session, team["org"]) == events_after_step_down
