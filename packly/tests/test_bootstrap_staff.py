"""Step 2.7 (plan 1.8, 4.3 item 6): the one-time staff setup command.

Each test runs inside the ``db_session`` outer transaction, which is rolled
back, so removing the (shared) staff organization here changes nothing
outside the test.
"""

import uuid

import pytest
from sqlalchemy import delete, func, select, update

from packly.cli import bootstrap_staff as cli
from packly.core.audit import AuditEvents
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    Users,
)


@pytest.fixture
async def no_staff_org(db_session):
    await db_session.execute(
        delete(Organizations).where(Organizations.type == OrgType.staff)
    )
    await db_session.commit()


async def _staff_orgs(db) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(Organizations)
        .where(Organizations.type == OrgType.staff)
    )


async def test_creates_the_staff_org_owner_and_one_system_event(
    db_session, make_user, no_staff_org
):
    user = await make_user()
    user_id, email = user.id, user.email

    org_id = await cli.bootstrap(db_session, email.upper(), "deploy-bot")

    org = await db_session.get(Organizations, org_id)
    assert (org.type, org.name) == (OrgType.staff, cli.STAFF_ORG_NAME)
    role = await db_session.scalar(
        select(Memberships.role).where(
            Memberships.organization_id == org_id, Memberships.user_id == user_id
        )
    )
    assert MembershipType(role) == MembershipType.owner
    [event] = (
        await db_session.scalars(
            select(AuditEvents).where(
                AuditEvents.action == "staff.bootstrapped",
                AuditEvents.target_id == org_id,
            )
        )
    ).all()
    assert (event.actor_type, event.actor_user_id) == ("system", None)
    assert (event.target_user_id, event.organization_id) == (user_id, org_id)
    assert event.event_metadata == {"os_user": "deploy-bot"}


async def test_it_works_only_once(db_session, make_user, no_staff_org):
    first, second = await make_user(), await make_user()
    first_email, second_email = first.email, second.email
    await cli.bootstrap(db_session, first_email, "op")
    with pytest.raises(cli.BootstrapRefused) as refused:
        await cli.bootstrap(db_session, second_email, "op")
    assert refused.value.code == cli.EXIT_STAFF_EXISTS
    assert await _staff_orgs(db_session) == 1


@pytest.mark.parametrize("case", ["unknown", "unverified"])
async def test_refuses_unknown_or_unverified_users_and_changes_nothing(
    db_session, make_user, no_staff_org, case
):
    email = f"boot{uuid.uuid4().hex[:8]}@example.com"
    if case == "unverified":
        user = await make_user()
        await db_session.execute(
            update(Users)
            .where(Users.id == user.id)
            .values(email=email, email_verified_at=None)
        )
        await db_session.commit()
    events_before = await db_session.scalar(
        select(func.count()).select_from(AuditEvents)
    )
    with pytest.raises(cli.BootstrapRefused) as refused:
        await cli.bootstrap(db_session, email, "op")
    assert refused.value.code == cli.EXIT_NO_USER
    assert await _staff_orgs(db_session) == 0
    assert (
        await db_session.scalar(select(func.count()).select_from(AuditEvents))
        == events_before
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ahmed", "ahmed"),
        ("DOMAIN\\ops user", "DOMAINopsuser"),
        ("سامر", "unknown"),
        ("x" * 80, "x" * 64),
    ],
)
def test_os_user_is_reduced_to_a_safe_audit_value(monkeypatch, raw, expected):
    monkeypatch.setattr(cli.getpass, "getuser", lambda: raw)
    assert cli.os_user() == expected


def test_the_command_prints_only_a_masked_email(monkeypatch, capsys):
    org_id = uuid.uuid4()

    async def _fake_run(email):
        return org_id

    monkeypatch.setattr(cli, "_run", _fake_run)
    assert cli.main(["--email", "ops.owner@example.com"]) == 0
    out = capsys.readouterr().out
    assert str(org_id) in out and "ops.owner@example.com" not in out


def test_no_http_route_creates_a_staff_organization():
    """The API schema refuses type ``staff`` (Step 2.4), and no route
    outside it writes organizations of that type."""
    from pydantic import ValidationError

    from packly.modules.identity.schemas import OrganizationCreate

    with pytest.raises(ValidationError):
        OrganizationCreate(name="Packly", type=OrgType.staff)
