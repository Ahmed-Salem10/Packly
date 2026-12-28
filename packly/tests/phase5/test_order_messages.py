"""Messages between the two parties of an order, and what the Packly owner
sees of the work (``orders.messages``, ``sourcing.owner_router``)."""

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from packly.core.audit import AuditEvents
from packly.modules.notifications.models import Notifications
from packly.modules.orders.models import OrderMessage
from packly.runtime.email.models import EmailMessages
from tests.phase5.conftest import create_rfq, published_rfq, quoted, upload
from tests.phase5.test_orders import (
    ORG_OF,
    act,
    code,
    confirmed,
    ok,
    order_url,
    ordered,
)
from tests.phase5.test_staff_support import staffed  # noqa: F401 (fixture)

A = "/v1/admin/activity"


async def say(client, actors, who, order_id, body="", **extra):
    return await client.post(
        order_url(actors, who, order_id, "messages"),
        json={"body": body, **extra},
        headers=actors.h(who),
    )


async def chat(client, actors, who, order_id, **params):
    return await client.get(
        order_url(actors, who, order_id, "messages"),
        params=params,
        headers=actors.h(who),
    )


async def seen(client, actors, who, order_id, seq):
    r = await client.post(
        order_url(actors, who, order_id, "messages/seen"),
        json={"seq": seq},
        headers=actors.h(who),
    )
    assert r.status_code == 204, r.text


async def unread(client, actors, who):
    org = actors.orgs[ORG_OF[who]]
    return ok(
        await client.get(
            f"/v1/organizations/{org}/order-messages/unread", headers=actors.h(who)
        )
    )


async def told(db, actors, who) -> tuple[int, int]:
    """(notifications, emails) of ``order.message`` for one person."""
    notes = await db.scalar(
        select(func.count()).where(
            Notifications.user_id == actors.users[who],
            Notifications.kind == "order.message",
        )
    )
    mails = await db.scalar(
        select(func.count()).where(
            EmailMessages.to_user_id == actors.users[who],
            EmailMessages.context["event"].astext == "message",
        )
    )
    return notes or 0, mails or 0


async def test_both_sides_talk_and_read(client, db_session, actors, vocab):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    r = await say(client, actors, "b_member", order_id, "  العينة وصلت؟\nشكرًا ")
    assert r.status_code == 201, r.text
    assert (await say(client, actors, "f_member", order_id, "بكرة")).status_code == 201

    page = ok(await chat(client, actors, "b_viewer", order_id))
    assert [(m["seq"], m["side"], m["body"]) for m in page["items"]] == [
        (1, "buyer", "العينة وصلت؟\nشكرًا"),
        (2, "factory", "بكرة"),
    ]
    assert page["items"][0]["sender_name"]
    assert (page["state"], page["can_send"]) == ("open", False)  # a viewer
    assert page["read_by_other"] == 0

    assert await unread(client, actors, "b_member") == {
        "total": 1,
        "orders": [{"order_id": order_id, "count": 1}],
    }
    await seen(client, actors, "b_member", order_id, 99)  # never past the last
    assert (await unread(client, actors, "b_member"))["total"] == 0
    assert (await unread(client, actors, "b_owner"))["total"] == 1  # per person
    await seen(client, actors, "b_member", order_id, 1)  # never backwards
    page = ok(await chat(client, actors, "f_owner", order_id))
    assert (page["read_by_other"], page["can_send"]) == (2, True)


async def test_open_only_between_confirmation_and_end(
    client, db_session, actors, vocab
):
    *_, order_id = await ordered(client, actors, vocab, db_session)
    assert ok(await chat(client, actors, "b_owner", order_id))["state"] == "not_started"
    r = await say(client, actors, "b_owner", order_id, "x")
    assert code(r) == (409, "order_state")
    ok(await act(client, actors, "f_owner", order_id, "confirm"))
    assert (await say(client, actors, "b_owner", order_id, "x")).status_code == 201
    ok(await act(client, actors, "b_owner", order_id, "complete"))
    r = await say(client, actors, "f_owner", order_id, "y")
    assert code(r) == (409, "order_state")
    page = ok(await chat(client, actors, "f_owner", order_id))
    assert (page["state"], page["can_send"], len(page["items"])) == ("closed", False, 1)


async def test_who_may_write_and_what(client, db_session, actors, vocab):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    for who in ("b_viewer", "f_viewer"):
        assert code(await say(client, actors, who, order_id, "x")) == (403, "forbidden")
    for who in ("c_owner", "g_owner", "staff_owner"):
        assert (await say(client, actors, who, order_id, "x")).status_code == 404
        assert (await chat(client, actors, who, order_id)).status_code == 404
    for bad in ({"body": "   "}, {"body": "a" * 2001}, {"body": "a\x07"}, {}):
        r = await client.post(
            order_url(actors, "b_owner", order_id, "messages"),
            json=bad,
            headers=actors.h("b_owner"),
        )
        assert r.status_code == 422, bad


async def test_one_notification_and_email_until_read(client, db_session, actors, vocab):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    for n in range(3):
        r = await say(client, actors, "b_owner", order_id, f"m{n}")
        assert r.status_code == 201
    assert await told(db_session, actors, "f_owner") == (1, 1)
    assert await told(db_session, actors, "f_member") == (1, 1)
    assert await told(db_session, actors, "f_viewer") == (0, 0)
    assert await told(db_session, actors, "b_member") == (0, 0)
    # The email names the order only, never what was said.
    context = await db_session.scalar(
        select(EmailMessages.context).where(
            EmailMessages.to_user_id == actors.users["f_owner"],
            EmailMessages.context["event"].astext == "message",
        )
    )
    assert set(context) == {"event", "order_number"}

    # Reading it now: the conversation is open, so nothing is sent.
    await seen(client, actors, "f_owner", order_id, 3)
    await say(client, actors, "b_owner", order_id, "m3")
    assert await told(db_session, actors, "f_owner") == (1, 1)
    # Gone for a minute: told again, but no second email within the hour.
    await db_session.execute(
        text("UPDATE order_message_readers SET seen_at = seen_at - interval '1 minute'")
    )
    await db_session.commit()
    await seen_past(db_session, order_id, actors.users["f_owner"])
    await say(client, actors, "b_owner", order_id, "m4")
    assert await told(db_session, actors, "f_owner") == (2, 1)


async def seen_past(db, order_id, user_id):
    n = await db.scalar(
        text(
            "SELECT count(*) FROM order_message_readers WHERE order_id = :o"
            " AND user_id = :u AND seen_at < clock_timestamp() - interval '50 seconds'"
        ),
        {"o": uuid.UUID(order_id), "u": user_id},
    )
    assert n == 1


async def test_files(client, db_session, actors, vocab, storage):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    mine = await upload(client, actors, purpose="general")
    rfq_file = await upload(client, actors, purpose="rfq")
    theirs = await upload(client, actors, who="c_owner", org="c", purpose="general")
    for wrong in (rfq_file["id"], theirs["id"], str(uuid.uuid4())):
        r = await say(client, actors, "b_member", order_id, file_id=wrong)
        assert r.status_code == 404, r.text
    r = await say(client, actors, "b_member", order_id, file_id=mine["id"])
    assert r.status_code == 201, r.text
    item = r.json()["items"][0]
    assert (item["body"], item["file"]["filename"]) == (None, "spec.pdf")

    path = f"messages/files/{mine['id']}/content"
    for who in ("b_viewer", "f_viewer"):
        r = await client.get(
            order_url(actors, who, order_id, path), headers=actors.h(who)
        )
        assert r.status_code == 200, r.text
        assert r.content.startswith(b"%PDF")
    r = await client.get(
        order_url(
            actors, "f_owner", order_id, f"messages/files/{rfq_file['id']}/content"
        ),
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 404
    r = await client.delete(
        f"/v1/organizations/{actors.orgs['b']}/files/{mine['id']}",
        headers=actors.h("b_owner"),
    )
    assert code(r) == (409, "file_in_use")


async def test_older_messages_are_paged(client, db_session, actors, vocab):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    for seq in range(1, 54):
        db_session.add(
            OrderMessage(
                order_id=uuid.UUID(order_id),
                seq=seq,
                sender_org_id=actors.orgs["b"],
                sender_user_id=actors.users["b_owner"],
                body=str(seq),
            )
        )
    await db_session.commit()
    page = ok(await chat(client, actors, "f_owner", order_id))
    assert [page["items"][0]["seq"], page["items"][-1]["seq"]] == [4, 53]
    assert page["has_older"]
    page = ok(await chat(client, actors, "f_owner", order_id, before=4))
    assert [m["seq"] for m in page["items"]] == [1, 2, 3]
    assert not page["has_older"]


async def test_messages_cannot_be_changed(client, db_session, actors, vocab):
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    await say(client, actors, "b_owner", order_id, "x")
    for statement in (
        "UPDATE order_messages SET body = 'y'",
        "DELETE FROM order_messages",
        "TRUNCATE order_messages",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            async with db_session.begin_nested():
                await db_session.execute(text(statement))


# ───────────────────────── the Packly owner ─────────────────────────


async def views(db, who_id) -> list[tuple[str | None, str]]:
    rows = await db.scalars(
        select(AuditEvents)
        .where(
            AuditEvents.actor_user_id == who_id,
            AuditEvents.action.in_(
                ("staff.sourcing_viewed", "staff.sourcing_file_downloaded")
            ),
        )
        .order_by(AuditEvents.occurred_at, AuditEvents.id)
    )
    kept = list(rows)
    assert all(e.event_metadata["reason"] == "oversight" for e in kept)
    return [(e.event_metadata.get("view"), e.target_type) for e in kept]


async def test_the_owner_reviews_a_conversation(
    client,
    db_session,
    staffed,  # noqa: F811
    vocab,
    storage,
):
    actors = staffed
    *_, order_id = await confirmed(client, actors, vocab, db_session)
    file = await upload(client, actors, purpose="general")
    await say(client, actors, "b_owner", order_id, "سر", file_id=file["id"])
    url = f"{A}/orders/{order_id}/messages"
    download = f"{url}/files/{file['id']}/content"
    # Other Packly staff, and the parties themselves, do not have this door.
    for who in ("staff_member", "staff_viewer", "b_owner", "f_owner"):
        for path in (A, f"{A}/orders", f"{A}/orders/{order_id}", url, download):
            r = await client.get(path, headers=actors.h(who))
            assert code(r) == (403, "forbidden"), (who, path)
    h = actors.h("staff_owner")
    r = await client.get(url, headers=h)
    page = ok(r)
    assert r.headers["Cache-Control"] == "no-store"
    assert page["items"][0]["body"] == "سر"
    assert not page["can_send"]
    assert (await client.get(download, headers=h)).status_code == 200
    # Reading leaves no trace for the parties, and one in the audit trail.
    assert (await unread(client, actors, "f_owner"))["total"] == 1
    assert await views(db_session, actors.users["staff_owner"]) == [
        ("messages", "order"),
        (None, "order"),
    ]


async def test_owner_overview_and_order_path(client, db_session, actors, vocab):
    h = actors.h("staff_owner")
    before = ok(await client.get(A, params={"period": "all"}, headers=h))
    rfq, _, _, order_id = await confirmed(client, actors, vocab, db_session)
    await published_rfq(client, actors, vocab)
    await create_rfq(client, actors, vocab)  # a draft counts nowhere
    after = ok(await client.get(A, params={"period": "all"}, headers=h))
    detail = ok(await client.get(f"{A}/orders/{order_id}", headers=h))
    total = float(detail["order"]["total"])
    assert float(after["order_value"]) - float(before["order_value"]) == pytest.approx(
        total
    )
    grew = {k: after["funnel"][k] - before["funnel"][k] for k in after["funnel"]}
    assert grew == {
        "sent": 2,
        "quoted": 1,
        "ordered": 1,
        "confirmed": 1,
        "completed": 0,
    }
    path = detail["path"]
    assert (path["factories_invited"], path["quotations"]) == (2, 2)
    assert float(path["lowest_total"]) <= total <= float(path["highest_total"])
    assert detail["order"]["confirmed_at"]
    assert detail["buyer_org_id"] == str(actors.orgs["b"])
    for period in ("today", "week", "month"):
        r = await client.get(f"{A}/orders", params={"period": period}, headers=h)
        assert order_id in [o["id"] for o in ok(r)["items"]], period
    r = await client.get(f"{A}/orders", params={"status": "declined"}, headers=h)
    assert order_id not in [o["id"] for o in ok(r)["items"]]
    assert rfq["title"] == detail["order"]["rfq_title"]


async def test_declined_orders_are_not_value_and_late_ones_wait(
    client, db_session, actors, vocab
):
    h = actors.h("staff_owner")
    before = ok(await client.get(A, params={"period": "all"}, headers=h))
    *_, order_id = await ordered(client, actors, vocab, db_session)
    assert order_id not in [
        o["id"]
        for o in ok(await client.get(A, params={"period": "all"}, headers=h))[
            "waiting_orders"
        ]
    ]
    await db_session.execute(text("ALTER TABLE orders DISABLE TRIGGER USER"))
    await db_session.execute(
        text(
            "UPDATE orders SET created_at = clock_timestamp() - interval '3 days'"
            " WHERE id = :i"
        ),
        {"i": uuid.UUID(order_id)},
    )
    await db_session.execute(text("ALTER TABLE orders ENABLE TRIGGER USER"))
    await db_session.commit()
    late = ok(await client.get(A, params={"period": "all"}, headers=h))
    (row,) = [o for o in late["waiting_orders"] if o["id"] == order_id]
    assert row["waiting_for"] == "confirmation"
    ok(await act(client, actors, "f_owner", order_id, "decline", reason="capacity"))
    after = ok(await client.get(A, params={"period": "all"}, headers=h))
    assert after["order_value"] == before["order_value"]
    assert after["orders_ended"] == before["orders_ended"] + 1


async def test_everything_one_organization_did(client, db_session, actors, vocab):
    h = actors.h("staff_owner")
    # ``f`` has written an offer it has not sent.
    rfq, _, _ = await quoted(client, actors, vocab, db_session, submit=False)
    draft = await create_rfq(client, actors, vocab, title="لسه مسودة")

    buyer = ok(await client.get(f"{A}/organizations/{actors.orgs['b']}", headers=h))
    rows = {r["id"]: r for r in buyer["rfqs"]}
    assert rows[draft["id"]]["status"] == "draft"
    assert rows[draft["id"]]["title"] == "لسه مسودة"
    assert (rows[rfq["id"]]["invited"], rows[rfq["id"]]["quotations"]) == (1, 0)
    assert {c["status"]: c["count"] for c in buyer["rfq_counts"]} == {
        "draft": 1,
        "published": 1,
    }

    r = await client.get(f"{A}/organizations/{actors.orgs['f']}", headers=h)
    (invitation,) = ok(r)["invitations"]
    assert invitation["rfq_number"] == rfq["number"]
    assert (invitation["quotation_status"], invitation["total"]) == ("draft", None)

    for missing in (actors.orgs["staff"], uuid.uuid4()):
        r = await client.get(f"{A}/organizations/{missing}", headers=h)
        assert r.status_code == 404
    assert await views(db_session, actors.users["staff_owner"]) == [
        ("activity", "organization"),
        ("activity", "organization"),
    ]
