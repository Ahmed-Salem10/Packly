"""Step 5.2: invitations (I1–I5, E13–E20; PD5-01, PD5-35, PD5-53, PD5-59)."""

import uuid

import pytest
from sqlalchemy import select

from packly.core.audit import AuditEvents as AuditLog
from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.notifications.models import Notifications as Notification
from tests.phase5.conftest import (
    accept,
    create_rfq,
    fac,
    inv_base,
    invite,
    make_due,
    make_factory,
    publish_rfq,
    published_rfq,
    upload,
)


async def test_invite_lists_and_notifies(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    created = await invite(client, actors, rfq, orgs=("f", "g"))
    assert {i["factory"]["organization_id"] for i in created} == {
        str(actors.orgs["f"]),
        str(actors.orgs["g"]),
    }
    assert all(i["status"] == "pending" and i["quotation"] is None for i in created)

    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_viewer"))
    assert r.status_code == 200 and len(r.json()) == 2

    actions = await db_session.scalars(
        select(AuditLog.action).where(AuditLog.target_type == "rfq_invitation")
    )
    assert list(actions).count("rfq.invitation_created") == 2
    kinds = await db_session.scalars(
        select(Notification.kind).where(
            Notification.user_id.in_(
                [actors.users["f_owner"], actors.users["f_member"]]
            )
        )
    )
    assert list(kinds).count("rfq.invited") == 2
    # Viewers get no sourcing notices (recipients are owners and members).
    viewer = await db_session.scalar(
        select(Notification.id).where(Notification.user_id == actors.users["f_viewer"])
    )
    assert viewer is None


async def test_invite_is_idempotent(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    headers = actors.key("b_member")
    body = {"factory_org_ids": [str(actors.orgs["f"])]}
    first = await client.post(inv_base(actors, rfq["id"]), json=body, headers=headers)
    again = await client.post(inv_base(actors, rfq["id"]), json=body, headers=headers)
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json()


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ({"verified": False}, "not_verified"),
        ({"listed": False}, "not_listed"),
        ({"active": False}, "not_listed"),
        (None, "unknown"),
    ],
)
async def test_invite_refuses_ineligible(
    client, db_session, actors, vocab, setup, reason
):
    if setup is not None:
        await make_factory(db_session, actors.orgs["f"], vocab, **setup)
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409
    assert r.json()["code"] == "factory_not_eligible"
    assert r.json()["details"]["factories"] == {str(actors.orgs["f"]): reason}


async def test_buyer_organization_is_not_a_factory(client, db_session, actors, vocab):
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["c"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409
    assert r.json()["details"]["factories"] == {str(actors.orgs["c"]): "unknown"}


async def test_conflict_of_interest(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    db_session.add(
        Memberships(
            user_id=actors.users["b_viewer"],
            organization_id=actors.orgs["f"],
            role=MembershipType.viewer,
        )
    )
    await db_session.commit()
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409
    assert r.json()["code"] == "conflict_of_interest"


async def test_duplicate_and_state_refusals(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    draft = await create_rfq(client, actors, vocab)
    r = await client.post(
        inv_base(actors, draft["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])]},
        headers=actors.key("b_member"),
    )
    assert r.json()["code"] == "rfq_not_published"
    rfq = await publish_rfq(client, actors, draft)
    await invite(client, actors, rfq)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "invitation_exists"
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"])] * 2},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 422


async def test_invite_access(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    body = {"factory_org_ids": [str(actors.orgs["f"])]}
    r = await client.post(
        inv_base(actors, rfq["id"]), json=body, headers=actors.key("b_viewer")
    )
    assert r.status_code == 403
    for who in ("c_owner", "f_owner", "nobody"):
        r = await client.post(
            inv_base(actors, rfq["id"]), json=body, headers=actors.key(who)
        )
        assert r.status_code == 404, who


async def test_factory_reads_and_viewed_at(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    r = await client.get(fac(actors), headers=actors.h("f_viewer"))
    assert r.status_code == 200
    [item] = r.json()["items"]
    assert item["rfq_number"] == rfq["number"] and item["effective_status"] == "pending"

    r = await client.get(f"{fac(actors)}/{inv['id']}", headers=actors.h("f_viewer"))
    assert r.status_code == 200
    body = r.json()
    assert body["rfq"]["id"] == rfq["id"] and body["version"] == 1
    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_owner"))
    first_view = r.json()[0]["viewed_at"]
    assert first_view is not None
    await client.get(f"{fac(actors)}/{inv['id']}", headers=actors.h("f_owner"))
    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_owner"))
    assert r.json()[0]["viewed_at"] == first_view

    # Another factory sees nothing.
    r = await client.get(f"{fac(actors, 'g')}/{inv['id']}", headers=actors.h("g_owner"))
    assert r.status_code == 404
    r = await client.get(f"{fac(actors)}/{inv['id']}", headers=actors.h("g_owner"))
    assert r.status_code == 404
    # A buyer cannot use the factory routes.
    r = await client.get(fac(actors, "b"), headers=actors.h("b_owner"))
    assert r.status_code == 404


async def test_accept_and_decline(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    f_inv, g_inv = await invite(client, actors, rfq, orgs=("f", "g"))

    r = await client.post(
        f"{fac(actors)}/{f_inv['id']}/accept",
        json={"version": 1},
        headers=actors.h("f_viewer"),
    )
    assert r.status_code == 403
    accepted = await accept(client, actors, f_inv["id"])
    assert accepted["status"] == "accepted" and accepted["version"] == 2
    r = await client.post(
        f"{fac(actors)}/{f_inv['id']}/decline",
        json={"version": 2, "reason": "capacity"},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "invitation_not_pending"

    r = await client.post(
        f"{fac(actors, 'g')}/{g_inv['id']}/decline",
        json={"version": 1, "reason": "other"},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 422 and r.json()["code"] == "reason_required"
    r = await client.post(
        f"{fac(actors, 'g')}/{g_inv['id']}/decline",
        json={"version": 1, "reason": "capacity"},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 200 and r.json()["decline_reason"] == "capacity"
    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_viewer"))
    assert {i["status"] for i in r.json()} == {"accepted", "declined"}


async def test_respond_refused_after_deadline(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    await make_due(db_session, rfq["id"])
    r = await client.get(f"{fac(actors)}?status=expired", headers=actors.h("f_owner"))
    assert [i["id"] for i in r.json()["items"]] == [inv["id"]]
    r = await client.post(
        f"{fac(actors)}/{inv['id']}/accept",
        json={"version": 1},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_published"


async def test_revoke(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    url = f"{inv_base(actors, rfq['id'])}/{inv['id']}/revoke"
    r = await client.post(
        url, json={"version": 1, "reason": "other"}, headers=actors.h("b_member")
    )
    assert r.status_code == 422 and r.json()["code"] == "reason_required"
    r = await client.post(
        url,
        json={"version": 1, "reason": "invited_by_mistake"},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    # PD5-01: the factory no longer sees it at all.
    r = await client.get(f"{fac(actors)}/{inv['id']}", headers=actors.h("f_owner"))
    assert r.status_code == 404
    r = await client.get(fac(actors), headers=actors.h("f_owner"))
    assert r.json()["items"] == []
    # The factory is told, without the reason (PD5-59).
    note = await db_session.scalar(
        select(Notification).where(
            Notification.user_id == actors.users["f_owner"],
            Notification.kind == "rfq.invitation_revoked",
        )
    )
    assert note is not None and "invited_by_mistake" not in str(note.data)
    # And can be invited again.
    again = await invite(client, actors, rfq)
    assert again[0]["id"] != inv["id"]


async def test_attachment_download_is_audited(
    client, db_session, actors, vocab, storage
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    file = await upload(client, actors)
    rfq = await published_rfq(
        client,
        actors,
        vocab,
        attachments=[{"file_id": file["id"], "item_position": None}],
    )
    inv = (await invite(client, actors, rfq))[0]
    url = f"{fac(actors)}/{inv['id']}/attachments/{file['id']}/content"
    r = await client.get(url, headers=actors.h("f_viewer"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    audited = await db_session.scalar(
        select(AuditLog.id).where(
            AuditLog.action == "rfq.attachment_viewed",
            AuditLog.target_id == uuid.UUID(inv["id"]),
        )
    )
    assert audited is not None
    r = await client.get(
        f"{fac(actors, 'g')}/{inv['id']}/attachments/{file['id']}/content",
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 404
    other = await upload(client, actors, who="f_owner", org="f", purpose="quotation")
    r = await client.get(
        f"{fac(actors)}/{inv['id']}/attachments/{other['id']}/content",
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 404


async def test_invitation_cap(client, db_session, actors, vocab, monkeypatch):
    from packly.modules.sourcing import invitation_service

    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    monkeypatch.setattr(invitation_service, "MAX_ACTIVE", 1)
    rfq = await published_rfq(client, actors, vocab)
    await invite(client, actors, rfq)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["g"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "invitation_limit"


async def test_invite_quota_counts_invitations(
    client, db_session, actors, vocab, monkeypatch
):
    from packly.core import user_limits
    from packly.modules.sourcing import buyer_router

    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    monkeypatch.setattr(
        buyer_router, "RFQ_INVITE", (user_limits.Window("day", 1, 86400),)
    )
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs["f"]), str(actors.orgs["g"])]},
        headers=actors.key("b_member"),
    )
    assert r.status_code == 429 and r.json()["code"] == "quota_exceeded"
    assert r.headers.get("Retry-After")


async def test_close_and_cancel_notify_invitees_once(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    f_inv, g_inv = await invite(client, actors, rfq, orgs=("f", "g"))
    await accept(client, actors, f_inv["id"])
    r = await client.post(
        f"{fac(actors, 'g')}/{g_inv['id']}/decline",
        json={"version": 1, "reason": "capacity"},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 200
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}",
        headers=actors.h("b_owner"),
    )
    r = await client.post(
        f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}/close",
        json={"version": r.json()["version"]},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}/cancel",
        json={"version": r.json()["version"], "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    for user, expected in (("f_owner", 1), ("g_owner", 0)):
        kinds = list(
            await db_session.scalars(
                select(Notification.kind).where(
                    Notification.user_id == actors.users[user]
                )
            )
        )
        assert kinds.count("rfq.closed") == expected, (user, kinds)
        assert kinds.count("rfq.cancelled") == expected, (user, kinds)
