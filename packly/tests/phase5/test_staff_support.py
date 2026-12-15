"""Step 5.5: audited, read-only staff support (E44–E48; PD5-14, PD5-56).

I-STF-01 every staff role reads, non-staff 403, a missing or unknown
reason 422; I-STF-02 one audit event per read with the target, ``view`` and
``reason`` (identifiers only), fails closed, no customer notification;
I-STF-03 drafts never returned; I-STF-04 no staff write (405) and staff get
404 on organization routes; I-STF-05 the ``staff_support_read`` quota;
S-05 and S-14.
"""

import json
import uuid

import pytest
from sqlalchemy import func, select

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.identity.sessions import SessionService
from packly.modules.notifications.models import Notifications
from tests.phase5.conftest import (
    base,
    create_rfq,
    published_rfq,
    upload,
)
from tests.phase5.test_orders import ordered

S = "/v1/staff/sourcing"
STAFF = ("staff_owner", "staff_member", "staff_viewer")
REASON = {"X-Support-Reason": "customer_request"}


@pytest.fixture
async def staffed(db_session, make_user, actors):
    """``actors`` plus a staff member and a staff viewer."""
    for name, role in (
        ("staff_member", MembershipType.member),
        ("staff_viewer", MembershipType.viewer),
    ):
        user = await make_user()
        db_session.add(
            Memberships(
                user_id=user.id, organization_id=actors.orgs["staff"], role=role
            )
        )
        await db_session.commit()
        actors.users[name] = user.id
        actors.tokens[name] = (
            await SessionService(db_session).login(user.id)
        ).access_token
    return actors


async def world(client, actors, vocab, db, storage):
    """An awarded RFQ with an attachment (``f`` won, ``g`` lost) and its order."""
    file = await upload(client, actors)
    rfq, _invitations, quotes, order_id = await ordered(client, actors, vocab, db)
    # A second RFQ with the attachment, published, to test E48.
    with_file = await published_rfq(
        client, actors, vocab, attachments=[{"file_id": file["id"]}]
    )
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/orders/{order_id}",
        headers=actors.h("b_owner"),
    )
    number = r.json()["number"]
    return {
        "rfq": rfq,
        "quotes": quotes,
        "order_id": order_id,
        "order_number": number,
        "file_rfq": with_file,
        "file": file,
    }


def urls(w: dict) -> dict[str, str]:
    return {
        "search": f"{S}/search?rfq_number={w['rfq']['number']}",
        "rfq": f"{S}/rfqs/{w['rfq']['id']}",
        "quotation": f"{S}/rfqs/{w['rfq']['id']}/quotations/{w['quotes']['f']['id']}",
        "order": f"{S}/orders/{w['order_id']}",
        "file": f"{S}/rfqs/{w['file_rfq']['id']}/files/{w['file']['id']}/content",
    }


async def staff_events(db, actor: uuid.UUID) -> list[AuditEvents]:
    rows = await db.scalars(
        select(AuditEvents)
        .where(
            AuditEvents.actor_user_id == actor,
            AuditEvents.action.in_(
                ("staff.sourcing_viewed", "staff.sourcing_file_downloaded")
            ),
        )
        .order_by(AuditEvents.occurred_at, AuditEvents.id)
    )
    return list(rows)


# ───────────────────────── I-STF-01 ─────────────────────────


async def test_every_staff_role_reads(client, db_session, staffed, vocab, storage):
    actors = staffed
    w = await world(client, actors, vocab, db_session, storage)
    for who in STAFF:
        for name, url in urls(w).items():
            r = await client.get(url, headers=actors.h(who, **REASON))
            assert r.status_code == 200, (who, name, r.text)
            if name == "file":
                assert r.headers["content-disposition"].startswith("attachment")
                assert r.headers["cache-control"] == "private, no-store"
            else:
                assert r.headers["cache-control"] == "no-store"
    r = await client.get(urls(w)["rfq"], headers=actors.h("staff_viewer", **REASON))
    body = r.json()
    assert body["buyer"]["organization_id"] == str(actors.orgs["b"])
    assert {i["factory"]["organization_id"] for i in body["invitations"]} == {
        str(actors.orgs["f"]),
        str(actors.orgs["g"]),
    }
    assert {i["quotation"]["status"] for i in body["invitations"]} == {"submitted"}
    assert [o["id"] for o in body["orders"]] == [w["order_id"]]
    r = await client.get(urls(w)["order"], headers=actors.h("staff_viewer", **REASON))
    order = r.json()
    assert "actions" not in order and "role" not in order
    assert order["rfq_id"] == w["rfq"]["id"] and order["events"]
    r = await client.get(
        urls(w)["quotation"], headers=actors.h("staff_viewer", **REASON)
    )
    assert r.json()["rfq_id"] == w["rfq"]["id"]
    assert r.json()["current_revision"]["revision_no"] == 1
    r = await client.get(
        f"{S}/search?order_number={w['order_number']}",
        headers=actors.h("staff_viewer", **REASON),
    )
    assert r.json() == {"rfq_id": None, "order_id": w["order_id"]}


async def test_non_staff_and_reasons(client, db_session, staffed, vocab, storage):
    actors = staffed
    w = await world(client, actors, vocab, db_session, storage)
    for who in ("b_owner", "f_owner", "nobody"):
        for url in urls(w).values():
            r = await client.get(url, headers=actors.h(who, **REASON))
            assert r.status_code == 403, (who, url)
            # Staff is checked first: no reason does not change the answer.
            r = await client.get(url, headers=actors.h(who))
            assert r.status_code == 403
    for url in urls(w).values():
        r = await client.get(url, headers=actors.h("anonymous", **REASON))
        assert r.status_code == 401
        for headers in ({}, {"X-Support-Reason": "curious"}, {"X-Support-Reason": ""}):
            r = await client.get(url, headers=actors.h("staff_viewer", **headers))
            assert r.status_code == 422 and r.json()["code"] == (
                "support_reason_required"
            )
    assert await staff_events(db_session, actors.users["staff_viewer"]) == []
    for query in ("", "?rfq_number=1&order_number=1", "?rfq_number=0"):
        r = await client.get(
            f"{S}/search{query}", headers=actors.h("staff_viewer", **REASON)
        )
        assert r.status_code == 422, query


# ───────────────────────── I-STF-02, S-14 ─────────────────────────


async def test_each_read_is_audited_once(client, db_session, staffed, vocab, storage):
    actors = staffed
    w = await world(client, actors, vocab, db_session, storage)
    who = actors.users["staff_member"]
    notes_before = await db_session.scalar(select(func.count(Notifications.id)))
    expected = {
        "search": ("staff.sourcing_viewed", "rfq", w["rfq"]["id"], "search"),
        "rfq": ("staff.sourcing_viewed", "rfq", w["rfq"]["id"], "rfq"),
        "quotation": (
            "staff.sourcing_viewed",
            "quotation",
            w["quotes"]["f"]["id"],
            "quotation",
        ),
        "order": ("staff.sourcing_viewed", "order", w["order_id"], "order"),
        "file": ("staff.sourcing_file_downloaded", "rfq", w["file_rfq"]["id"], None),
    }
    for reason, (name, url) in zip(
        ("customer_request", "incident", "abuse_review", "other", "incident"),
        urls(w).items(),
        strict=True,
    ):
        before = len(await staff_events(db_session, who))
        r = await client.get(
            url, headers=actors.h("staff_member", **{"X-Support-Reason": reason})
        )
        assert r.status_code == 200
        events = await staff_events(db_session, who)
        assert len(events) == before + 1, name
        event = events[-1]
        action, target_type, target_id, view = expected[name]
        assert (event.action, event.target_type, str(event.target_id)) == (
            action,
            target_type,
            target_id,
        )
        meta = {"reason": reason} | ({"view": view} if view else {})
        assert event.event_metadata == meta
    # S-14: identifiers and enums only: no number, amount, name or note.
    dumped = json.dumps(
        [e.event_metadata for e in await staff_events(db_session, who)],
        ensure_ascii=False,
    )
    for forbidden in (
        str(w["rfq"]["number"]),
        str(w["order_number"]),
        w["rfq"]["title"],
        "Factory",
        "Buyer",
        "2.50",
        "spec.pdf",
    ):
        assert forbidden not in dumped
    # Customers are not notified of individual reads.
    assert await db_session.scalar(select(func.count(Notifications.id))) == notes_before


async def test_a_search_without_a_match_is_audited(client, db_session, staffed):
    actors = staffed
    r = await client.get(
        f"{S}/search?order_number=999999999", headers=actors.h("staff_viewer", **REASON)
    )
    assert r.status_code == 200 and r.json() == {"rfq_id": None, "order_id": None}
    (event,) = await staff_events(db_session, actors.users["staff_viewer"])
    # The audit row needs a target: the searching staff user (no search text).
    assert (event.target_type, event.target_id) == (
        "user",
        actors.users["staff_viewer"],
    )
    assert event.event_metadata == {"view": "search", "reason": "customer_request"}


async def test_a_failed_audit_returns_nothing(
    internal_client, db_session, staffed, vocab, storage, monkeypatch
):
    actors = staffed
    w = await world(internal_client, actors, vocab, db_session, storage)

    def broken(*_args, **_kwargs):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(audit, "record", broken)
    for name, url in urls(w).items():
        r = await internal_client.get(url, headers=actors.h("staff_owner", **REASON))
        assert r.status_code == 500, name
        assert r.json()["code"] == "internal_error"
        text = r.text
        assert w["rfq"]["title"] not in text and "%PDF" not in text
        assert w["order_id"] not in text and w["rfq"]["id"] not in text


# ───────────────────────── I-STF-03 ─────────────────────────


async def test_drafts_are_never_returned(client, db_session, staffed, vocab, storage):
    actors = staffed
    draft = await create_rfq(client, actors, vocab)
    for url in (
        f"{S}/rfqs/{draft['id']}",
        f"{S}/rfqs/{draft['id']}/quotations/{uuid.uuid4()}",
    ):
        r = await client.get(url, headers=actors.h("staff_owner", **REASON))
        assert r.status_code == 404, url
    r = await client.get(
        f"{S}/search?rfq_number={draft['number']}",
        headers=actors.h("staff_owner", **REASON),
    )
    assert r.json() == {"rfq_id": None, "order_id": None}
    # A quotation that was never submitted (a draft only) is 404 as well.
    from tests.phase5.conftest import quoted

    rfq, _inv, q = await quoted(client, actors, vocab, db_session, submit=False)
    r = await client.get(
        f"{S}/rfqs/{rfq['id']}/quotations/{q['id']}",
        headers=actors.h("staff_owner", **REASON),
    )
    assert r.status_code == 404
    r = await client.get(
        f"{S}/rfqs/{rfq['id']}", headers=actors.h("staff_owner", **REASON)
    )
    (invitation,) = r.json()["invitations"]
    assert invitation["quotation"] is None  # the draft is invisible
    # A file of a draft revision is not reachable either.
    file = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    r = await client.get(
        f"{S}/rfqs/{rfq['id']}/files/{file['id']}/content",
        headers=actors.h("staff_owner", **REASON),
    )
    assert r.status_code == 404


# ───────────────────────── I-STF-04, S-05 ─────────────────────────


async def test_no_staff_write(client, db_session, staffed, vocab, storage):
    actors = staffed
    w = await world(client, actors, vocab, db_session, storage)
    for url in urls(w).values():
        path = url.split("?")[0]
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            r = await client.request(
                method, path, headers=actors.h("staff_owner", **REASON), json={}
            )
            assert r.status_code == 405, (method, path)
    # S-05: every Phase 5 organization route is 404 for staff (not a member).
    org_routes = (
        f"{base(actors)}",
        f"{base(actors)}/{w['rfq']['id']}",
        f"{base(actors)}/{w['rfq']['id']}/comparison",
        f"/v1/organizations/{actors.orgs['b']}/orders/{w['order_id']}",
        f"/v1/organizations/{actors.orgs['f']}/rfq-invitations",
    )
    for who in STAFF:
        for url in org_routes:
            r = await client.get(url, headers=actors.h(who))
            assert r.status_code == 404, (who, url)
        r = await client.post(
            f"/v1/organizations/{actors.orgs['f']}/orders/{w['order_id']}/confirm",
            json={"version": 1},
            headers=actors.h(who),
        )
        assert r.status_code == 404
        r = await client.post(
            f"{base(actors)}/{w['rfq']['id']}/award",
            json={},
            headers=actors.key(who),
        )
        assert r.status_code == 404


# ───────────────────────── I-STF-05 ─────────────────────────


async def test_staff_support_quota(client, db_session, staffed, monkeypatch):
    from packly.core import user_limits
    from packly.modules.sourcing import staff_router

    actors = staffed
    monkeypatch.setattr(
        staff_router,
        "STAFF_SUPPORT_READ",
        (user_limits.Window("hour", 2, 3600),),
    )
    url = f"{S}/search?rfq_number=987654321"
    for _ in range(2):
        r = await client.get(url, headers=actors.h("staff_viewer", **REASON))
        assert r.status_code == 200
    r = await client.get(url, headers=actors.h("staff_viewer", **REASON))
    assert r.status_code == 429 and r.json()["code"] == "quota_exceeded"
    assert len(await staff_events(db_session, actors.users["staff_viewer"])) == 2
