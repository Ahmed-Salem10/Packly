"""Staff account controls and factory subscriptions (``modules/accounts``)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update

from packly.core.audit import AuditEvents
from packly.modules.accounts import reminders, service
from packly.modules.files.models import Files
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    Users,
)
from packly.modules.identity.sessions import SessionService
from packly.modules.notifications.models import Notifications
from packly.runtime.email.models import EmailMessages
from tests.identity.auth_helpers import bearer
from tests.phase5.conftest import (
    accept,
    award,
    base,
    close_rfq,
    draft_body,
    fac,
    inv_base,
    invite,
    make_factory,
    published_rfq,
    quoted,
)
from tests.phase5.test_designs import DOCUMENT
from tests.phase5.test_rfq_constraints import MIGRATION, _load, _run


@pytest.fixture
async def staff(db_session, actors, make_user) -> dict[str, dict[str, str]]:
    headers = {}
    for role in MembershipType:
        user = await make_user()
        db_session.add(
            Memberships(
                user_id=user.id, organization_id=actors.orgs["staff"], role=role
            )
        )
        await db_session.commit()
        headers[role.value] = bearer(
            (await SessionService(db_session).login(user.id)).access_token
        )
    return headers


def admin(actors, org="f", tail="/controls") -> str:
    return f"/v1/admin/organizations/{actors.orgs[org]}{tail}"


async def suspend(client, actors, staff, org="f", reason="Fake company"):
    r = await client.put(
        admin(actors, org, "/suspension"),
        json={"suspended": reason is not None, "reason": reason},
        headers=staff["member"],
    )
    assert r.status_code == 200, r.text
    return r.json()


async def subscribe(client, actors, staff, *, period="month", amount=750, current=None):
    return await client.post(
        admin(actors, "f", "/subscriptions"),
        json={
            "period": period,
            "amount_egp": amount,
            "note": "InstaPay 123",
            "current_ends_at": current,
        },
        headers=staff["member"],
    )


async def actions(db, org_id) -> list[str]:
    return list(
        await db.scalars(
            select(AuditEvents.action)
            .where(AuditEvents.organization_id == org_id)
            .order_by(AuditEvents.occurred_at, AuditEvents.id)
        )
    )


async def kinds(db, org_id) -> set[str]:
    return set(
        await db.scalars(
            select(Notifications.kind).where(Notifications.organization_id == org_id)
        )
    )


async def set_end(db, org_id, ends_at) -> None:
    await db.execute(
        update(Organizations)
        .where(Organizations.id == org_id)
        .values(subscription_ends_at=ends_at)
    )
    await db.commit()


async def refused(client, actors, rfq) -> str:
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409, r.text
    return r.json()["details"]["factories"][str(actors.orgs["f"])]


# ───────────────────────── permissions ─────────────────────────


async def test_permissions(client, actors, staff):
    calls = [
        ("GET", "/controls", None, {"viewer": 200, "member": 200, "owner": 200}),
        (
            "PUT",
            "/suspension",
            {"suspended": False},
            {"viewer": 403, "member": 200, "owner": 200},
        ),
        (
            "PUT",
            "/rfq-block",
            {"blocked": False},
            {"viewer": 403, "member": 200, "owner": 200},
        ),
        (
            "POST",
            "/subscriptions",
            {"period": "week"},
            {"viewer": 403, "member": 422, "owner": 422},
        ),
        ("DELETE", "", None, {"viewer": 403, "member": 403}),
    ]
    for method, tail, body, expected in calls:
        url = admin(actors, "f", tail)
        for who, status in expected.items():
            r = await client.request(method, url, json=body, headers=staff[who])
            assert r.status_code == status, (method, tail, who, r.text)
        r = await client.request(method, url, json=body, headers=actors.h("f_owner"))
        assert r.status_code == 403, (method, tail)
        assert (await client.request(method, url, json=body)).status_code == 401
    # The staff organization is not a tenant: it can never be suspended.
    r = await client.put(
        admin(actors, "staff", "/suspension"),
        json={"suspended": True, "reason": "x"},
        headers=staff["owner"],
    )
    assert r.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"suspended": True},
        {"suspended": True, "reason": "   "},
        {"suspended": True, "reason": "x" * 501},
        {"suspended": False, "reason": "x"},
        {"suspended": "yes", "reason": "x"},
    ],
)
async def test_a_suspension_needs_a_reason(client, actors, staff, body):
    r = await client.put(
        admin(actors, "f", "/suspension"), json=body, headers=staff["member"]
    )
    assert r.status_code == 422


# ───────────────────────── suspension ─────────────────────────


async def test_suspension_closes_every_organization_route_and_is_reversible(
    client, db_session, actors, staff, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    f = f"/v1/organizations/{actors.orgs['f']}"
    paths = [
        f,  # OrgAccess
        f"{f}/members",
        f"{f}/factory",  # FactoryOrgAccess
        f"{f}/rfq-invitations",  # SideAccess
        f"{f}/orders",  # party_access
        f"{f}/subscription",
    ]
    before = [
        (await client.get(p, headers=actors.h("f_owner"))).status_code for p in paths
    ]
    assert before == [200] * len(paths)

    data = await suspend(client, actors, staff)
    assert data["suspension_reason"] == "Fake company"
    for path in paths:
        r = await client.get(path, headers=actors.h("f_owner"))
        assert r.status_code == 403, path
        assert r.json()["code"] == "organization_suspended"
        assert r.json()["details"] == {"reason": "Fake company"}
        # Outsiders learn nothing.
        r = await client.get(path, headers=actors.h("b_owner"))
        assert r.status_code == 404, path

    # The same state again changes the reason only: no second event.
    data = await suspend(client, actors, staff, reason="Wrong documents")
    assert data["suspension_reason"] == "Wrong documents"
    data = await suspend(client, actors, staff, reason=None)
    assert data["suspended_at"] is None and data["suspension_reason"] is None
    for path in paths:
        assert (await client.get(path, headers=actors.h("f_owner"))).status_code == 200
    assert await actions(db_session, actors.orgs["f"]) == [
        "organization.suspended",
        "organization.reactivated",
    ]
    assert await kinds(db_session, actors.orgs["f"]) == {
        "account.suspended",
        "account.reactivated",
    }


async def test_a_suspended_factory_is_not_invited_or_awarded(
    client, db_session, actors, staff, vocab
):
    rfq, _, quote = await quoted(client, actors, vocab, db_session)
    await suspend(client, actors, staff)
    other = await published_rfq(client, actors, vocab)
    assert await refused(client, actors, other) == "suspended"
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], quote)
    assert r.status_code == 409 and r.json()["code"] == "factory_suspended"
    r = await client.get(
        f"{base(actors)}/{rfq['id']}/quotations", headers=actors.h("b_owner")
    )
    assert r.status_code == 200 and "false" in r.text
    # The buyer keeps reading the offer, and can award once it is lifted.
    await suspend(client, actors, staff, reason=None)
    r = await award(client, actors, rfq["id"], quote)
    assert r.status_code == 201, r.text


async def test_no_offer_to_a_suspended_buyer(client, db_session, actors, staff, vocab):
    rfq, inv, quote = await quoted(client, actors, vocab, db_session, submit=False)
    await suspend(client, actors, staff, org="b")
    url = f"{fac(actors)}/{inv}/quotation"
    r = await client.put(
        f"{url}/draft",
        json=draft_body(rfq, version=quote["version"]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "buyer_suspended"
    r = await client.post(
        f"{url}/submit",
        json={"version": quote["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "buyer_suspended"


# ───────────────────────── RFQ block ─────────────────────────


async def test_rfq_block_stops_new_work_only(client, db_session, actors, staff, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    r = await client.put(
        admin(actors, "f", "/rfq-block"),
        json={"blocked": True, "reason": "Late twice"},
        headers=staff["member"],
    )
    assert r.status_code == 200 and r.json()["rfq_block_reason"] == "Late twice"
    # The invitation it already has goes on.
    await accept(client, actors, inv["id"])
    other = await published_rfq(client, actors, vocab)
    assert await refused(client, actors, other) == "rfq_blocked"
    r = await client.get(
        f"/v1/organizations/{actors.orgs['f']}/subscription",
        headers=actors.h("f_viewer"),
    )
    body = r.json()
    assert body["rfq_blocked"] and body["rfq_block_reason"] == "Late twice"
    assert body["receives_rfqs"] is False

    r = await client.put(
        admin(actors, "f", "/rfq-block"),
        json={"blocked": False},
        headers=staff["member"],
    )
    assert r.json()["rfq_blocked_at"] is None
    await invite(client, actors, other)
    assert {"organization.rfq_blocked", "organization.rfq_unblocked"} <= set(
        await actions(db_session, actors.orgs["f"])
    )


async def test_factory_controls_refuse_a_buyer(client, actors, staff):
    r = await client.put(
        admin(actors, "b", "/rfq-block"),
        json={"blocked": True, "reason": "x"},
        headers=staff["member"],
    )
    assert r.status_code == 409 and r.json()["code"] == "factory_required"
    r = await client.post(
        admin(actors, "b", "/subscriptions"),
        json={"period": "month", "amount_egp": 0, "current_ends_at": None},
        headers=staff["member"],
    )
    assert r.status_code == 409 and r.json()["code"] == "factory_required"
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/subscription",
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 404


# ───────────────────────── subscriptions ─────────────────────────


async def test_periods_follow_each_other_and_the_last_can_be_undone(
    client, db_session, actors, staff
):
    r = await subscribe(client, actors, staff)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["subscription_state"] == "active"
    # The same request again: the end it saw has changed.
    r = await subscribe(client, actors, staff)
    assert r.status_code == 409 and r.json()["code"] == "subscription_changed"

    r = await subscribe(
        client,
        actors,
        staff,
        period="year",
        amount=7500,
        current=first["subscription_ends_at"],
    )
    second = r.json()
    year, month = second["subscriptions"]
    assert year["starts_at"] == month["ends_at"]
    assert (year["period"], year["amount_egp"]) == ("year", 7500)

    url = admin(actors, "f", "/subscriptions/{}/cancel")
    r = await client.post(url.format(month["id"]), headers=staff["member"])
    assert r.status_code == 409 and r.json()["code"] == "subscription_not_last"
    r = await client.post(url.format(year["id"]), headers=staff["member"])
    assert r.status_code == 200
    assert r.json()["subscription_ends_at"] == month["ends_at"]
    r = await client.post(url.format(year["id"]), headers=staff["member"])
    assert r.status_code == 404  # already cancelled
    r = await client.post(url.format(month["id"]), headers=staff["member"])
    assert r.json()["subscription_state"] == "none"
    assert await actions(db_session, actors.orgs["f"]) == [
        "subscription.activated",
        "subscription.activated",
        "subscription.cancelled",
        "subscription.cancelled",
    ]
    event = await db_session.scalar(
        select(AuditEvents)
        .where(AuditEvents.organization_id == actors.orgs["f"])
        .order_by(AuditEvents.occurred_at)
        .limit(1)
    )
    assert event.event_metadata == {"period": "month", "amount_egp": "750"}


async def test_calendar_months_in_cairo(client, db_session, actors, staff):
    """31 January plus a month is the end of February; the hour in Cairo
    stays the same across the change to summer time."""
    start = datetime(2027, 1, 31, 10, 0, tzinfo=UTC)
    await set_end(db_session, actors.orgs["f"], start)
    r = await subscribe(client, actors, staff, current=start.isoformat())
    assert r.json()["subscription_ends_at"].startswith("2027-02-28T10:00")
    start = datetime(2027, 3, 31, 10, 0, tzinfo=UTC)
    await set_end(db_session, actors.orgs["f"], start)
    r = await subscribe(
        client, actors, staff, period="quarter", current=start.isoformat()
    )
    assert r.json()["subscription_ends_at"].startswith("2027-06-30T09:00")


async def test_an_ended_subscription_stops_new_rfqs_until_renewal(
    client, db_session, actors, staff, vocab
):
    org = actors.orgs["f"]
    _, inv, quote = await quoted(client, actors, vocab, db_session, submit=False)
    other = await published_rfq(client, actors, vocab)
    ended = datetime.now(UTC) - timedelta(hours=1)
    await set_end(db_session, org, ended)
    assert await refused(client, actors, other) == "subscription_ended"
    r = await client.get(
        f"/v1/organizations/{org}/subscription", headers=actors.h("f_viewer")
    )
    assert r.json()["state"] == "ended" and r.json()["receives_rfqs"] is False
    assert "note" not in r.text
    # What it already had goes on: the draft is submitted.
    r = await client.post(
        f"{fac(actors)}/{inv}/quotation/submit",
        json={"version": quote["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 200, r.text
    # A renewal starts now, not at the old end.
    r = await subscribe(client, actors, staff, current=ended.isoformat())
    assert r.status_code == 201, r.text
    starts = datetime.fromisoformat(r.json()["subscriptions"][0]["starts_at"])
    assert starts > ended + timedelta(minutes=50)
    await invite(client, actors, other)


async def test_a_buyers_directory_hides_closed_factories(
    client, db_session, actors, staff, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    name = await db_session.scalar(
        select(Organizations.name).where(Organizations.id == actors.orgs["f"])
    )
    url = f"/v1/organizations/{actors.orgs['b']}/factory-directory"

    async def listed() -> bool:
        r = await client.get(url, params={"q": name}, headers=actors.h("b_member"))
        assert r.status_code == 200, r.text
        return str(actors.orgs["f"]) in r.text

    assert await listed()
    await set_end(
        db_session, actors.orgs["f"], datetime.now(UTC) - timedelta(minutes=1)
    )
    assert not await listed()
    await set_end(db_session, actors.orgs["f"], None)
    assert await listed()
    await suspend(client, actors, staff)
    assert not await listed()


# ───────────────────────── reminders ─────────────────────────


async def test_each_reminder_is_sent_once(db_session, actors):
    org = actors.orgs["f"]
    now = datetime.now(UTC)

    async def count() -> int:
        return await db_session.scalar(
            select(func.count())
            .select_from(Notifications)
            .where(Notifications.organization_id == org)
        )

    async def due() -> bool:
        return org in list(await db_session.scalars(reminders._unsent(now)))

    per_send = 2  # owner and member; the viewer gets none
    for ends_at, kind in (
        (now + timedelta(days=5), "account.subscription_ending"),
        (now + timedelta(hours=5), "account.subscription_ending"),
        (now - timedelta(hours=5), "account.subscription_ended"),
    ):
        await set_end(db_session, org, ends_at)
        before = await count()
        assert await due()
        assert await reminders.send_one(db_session, org) is True
        assert not await due()
        assert await reminders.send_one(db_session, org) is False
        assert await count() == before + per_send
        assert kind in await kinds(db_session, org)
    message = await db_session.scalar(
        select(EmailMessages)
        .where(EmailMessages.organization_id == org)
        .order_by(EmailMessages.created_at.desc())
        .limit(1)
    )
    assert message.kind == "account.updated"

    for quiet in (now + timedelta(days=20), now - timedelta(days=20), None):
        await set_end(db_session, org, quiet)
        assert not await due()
        assert await reminders.send_one(db_session, org) is False


def test_states_and_stages():
    now = datetime(2027, 1, 1, tzinfo=UTC)
    day = timedelta(days=1)
    for ends_at, state, stage in (
        (now, "ended", "ended"),
        (now + day, "ending", "day"),
        (now + 7 * day, "ending", "week"),
        (now + 8 * day, "active", None),
        (now - 7 * day, "ended", None),
    ):
        assert service.subscription_state(ends_at, now) == state
        assert reminders.stage(ends_at, now) == stage
    assert service.subscription_state(None, now) == "none"


# ───────────────────────── delete ─────────────────────────


async def test_delete_an_empty_organization(client, db_session, actors, staff, vocab):
    org = actors.orgs["f"]
    await make_factory(db_session, org, vocab, verified=False)
    r = await subscribe(client, actors, staff, amount=0)  # a free period is no payment
    assert r.json()["delete_blockers"] == []
    r = await client.delete(admin(actors, "f", ""), headers=staff["owner"])
    assert r.status_code == 204, r.text
    assert await db_session.get(Organizations, org, populate_existing=True) is None
    # The people keep their accounts; the audit trail keeps the deletion.
    assert await db_session.get(Users, actors.users["f_owner"]) is not None
    assert (await actions(db_session, org))[-1] == "organization.deleted"
    r = await client.get(f"/v1/organizations/{org}", headers=actors.h("f_owner"))
    assert r.status_code == 404
    r = await client.delete(admin(actors, "f", ""), headers=staff["owner"])
    assert r.status_code == 404


async def test_delete_is_refused_when_there_is_anything_to_keep(
    client, db_session, actors, staff, vocab
):
    await quoted(client, actors, vocab, db_session)
    await subscribe(client, actors, staff)
    r = await client.delete(admin(actors, "f", ""), headers=staff["owner"])
    assert r.status_code == 409 and r.json()["code"] == "organization_in_use"
    assert r.json()["details"]["blockers"] == [
        "invitations",
        "verification",
        "payments",
    ]
    r = await client.delete(admin(actors, "b", ""), headers=staff["owner"])
    assert r.json()["details"]["blockers"] == ["rfqs"]
    assert await db_session.get(Organizations, actors.orgs["f"]) is not None


async def add_file(db, org, *, status="active") -> uuid.UUID:
    row = Files(
        organization_id=org,
        filename="a.png",
        content_type="image/png",
        size_bytes=10,
        sha256="0" * 64,
        status=status,
        deleted_at=datetime.now(UTC) if status == "deleted" else None,
    )
    db.add(row)
    await db.commit()
    return row.id


async def people(db, org) -> set[uuid.UUID]:
    return set(
        await db.scalars(
            select(Memberships.user_id).where(Memberships.organization_id == org)
        )
    )


async def left(db, ids) -> set[uuid.UUID]:
    return set(await db.scalars(select(Users.id).where(Users.id.in_(ids))))


async def test_delete_a_test_account(client, db_session, actors, staff):
    org, other = actors.orgs["b"], actors.orgs["c"]
    r = await client.post(
        f"/v1/organizations/{org}/designs",
        json={"name": "تجربة", "document": DOCUMENT},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 201, r.text
    mine = [await add_file(db_session, org)]
    mine.append(await add_file(db_session, org, status="deleted"))
    kept = await add_file(db_session, other)
    # This member also belongs to another organization: their account stays.
    shared = actors.users["b_member"]
    db_session.add(
        Memberships(user_id=shared, organization_id=other, role=MembershipType.viewer)
    )
    await db_session.commit()
    members, others = await people(db_session, org), await people(db_session, other)
    assert len(members) > 1

    # Without saying it is a test account, the files are still kept.
    r = await client.delete(admin(actors, "b", ""), headers=staff["owner"])
    assert r.json()["details"]["blockers"] == ["files"]
    url = admin(actors, "b", "?test_account=true")
    r = await client.delete(url, headers=staff["member"])
    assert r.status_code == 403
    r = await client.delete(url, headers=staff["owner"])
    assert r.status_code == 204, r.text

    assert await db_session.get(Organizations, org, populate_existing=True) is None
    files = await db_session.scalars(
        select(Files.id).where(Files.id.in_([*mine, kept]))
    )
    assert list(files) == [kept]
    assert await left(db_session, members | others) == others
    assert shared in others
    assert (await actions(db_session, org))[-1] == "organization.deleted"
    r = await client.get("/v1/me", headers=actors.h("b_owner"))
    assert r.status_code == 401
    r = await client.get("/v1/me", headers=actors.h("b_member"))
    assert r.status_code == 200


async def test_a_test_account_with_real_records_is_refused(
    client, db_session, actors, staff, vocab
):
    await quoted(client, actors, vocab, db_session)
    await subscribe(client, actors, staff)
    for org, blockers in (
        ("f", ["invitations", "verification", "payments"]),
        ("b", ["rfqs"]),
    ):
        await add_file(db_session, actors.orgs[org])
        members = await people(db_session, actors.orgs[org])
        r = await client.delete(
            admin(actors, org, "?test_account=true"), headers=staff["owner"]
        )
        assert r.status_code == 409, r.text
        assert r.json()["details"]["blockers"] == blockers
        assert await left(db_session, members) == members


async def test_a_staff_member_survives_their_test_account(
    client, db_session, actors, staff, vocab
):
    org = actors.orgs["f"]
    await make_factory(db_session, org, vocab, verified=False)
    helper = actors.users["f_owner"]
    db_session.add(
        Memberships(
            user_id=helper,
            organization_id=actors.orgs["staff"],
            role=MembershipType.viewer,
        )
    )
    await db_session.commit()
    r = await client.delete(
        admin(actors, "f", "?test_account=true"), headers=staff["owner"]
    )
    assert r.status_code == 204, r.text
    assert await left(db_session, {helper}) == {helper}


# ───────────────────────── staff directory ─────────────────────────


async def test_directory_filter(client, db_session, actors, staff):
    f, g = str(actors.orgs["f"]), str(actors.orgs["g"])
    now = datetime.now(UTC)

    async def ids(control: str) -> set[str]:
        out: set[str] = set()
        after = None
        while True:
            params = {"control": control, "limit": 100} | (
                {"after": after} if after else {}
            )
            r = await client.get(
                "/v1/admin/organizations", params=params, headers=staff["viewer"]
            )
            assert r.status_code == 200, r.text
            out |= {i["id"] for i in r.json()["items"]}
            after = r.json()["next_cursor"]
            if after is None:
                return out

    none = await ids("subscription_none")
    assert {f, g} <= none and str(actors.orgs["b"]) not in none
    await set_end(db_session, actors.orgs["f"], now + timedelta(days=3))
    assert f in await ids("subscription_ending")
    await set_end(db_session, actors.orgs["f"], now - timedelta(days=3))
    assert f in await ids("subscription_ended")
    await suspend(client, actors, staff, org="g")
    assert g in await ids("suspended") and f not in await ids("suspended")
    r = await client.get(
        "/v1/admin/organizations", params={"control": "x"}, headers=staff["viewer"]
    )
    assert r.status_code == 422


async def test_database_refuses_impossible_states(db_session, actors):
    from sqlalchemy.exc import IntegrityError

    ids = {k: v for k, v in actors.orgs.items()}
    for values, org in (
        ("suspended_at = now()", "f"),
        ("suspended_at = now(), suspension_reason = 'x'", "staff"),
        ("subscription_ends_at = now()", "b"),
        ("rfq_blocked_at = now(), rfq_block_reason = 'x'", "b"),
    ):
        with pytest.raises(IntegrityError):
            await db_session.execute(
                text(f"UPDATE organizations SET {values} WHERE id = :i"),
                {"i": uuid.UUID(str(ids[org]))},
            )
        await db_session.rollback()


# ───────────────────────── the migration ─────────────────────────

migration = _load(
    MIGRATION.with_name("d2f6a8c1e5b3_account_controls_subscriptions.py"),
    "accounts_migration_for_test",
)


async def _columns(db) -> int:
    return await db.scalar(
        text(
            "SELECT count(*) FROM information_schema.columns WHERE table_name ="
            " 'organizations' AND column_name IN ('suspended_at',"
            " 'suspension_reason', 'rfq_blocked_at', 'rfq_block_reason',"
            " 'subscription_ends_at')"
        )
    )


async def test_downgrade_refuses_to_lose_a_control(client, db_session, actors, staff):
    await suspend(client, actors, staff)
    with pytest.raises(migration.MigrationBlockedError):
        await _run(db_session, migration.downgrade)
    assert await _columns(db_session) == 5
    for action in migration.NEW_ACTIONS:
        assert f"'{action}'" in migration.DOWNGRADE_GUARD_SQL


async def test_downgrade_then_upgrade(db_session):
    await _run(db_session, migration.downgrade)
    assert await _columns(db_session) == 0
    await _run(db_session, migration.upgrade)
    assert await _columns(db_session) == 5
