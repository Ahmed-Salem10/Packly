"""Phase 5, Step 5.1: the buyer RFQ API (test plan I-RFQ-01–13, U-04, U-05
for the RFQ transitions).

Workflows section 2 (R1–R11) and the permission matrix (PD5-53): viewers
read; members create, edit, delete, duplicate and extend; publish, early
close and cancel are owner-only.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from packly.core.audit import AuditEvents
from packly.modules.files.scanning import set_scanner
from packly.modules.sourcing.models import Rfq, RfqItem
from tests.phase5.conftest import (
    award,
    base,
    close_rfq,
    create_rfq,
    future,
    item_body,
    make_due,
    publish_rfq,
    published_rfq,
    quoted,
    rfq_body,
    upload,
)


async def audits(db, action: str, target) -> list[AuditEvents]:
    return list(
        await db.scalars(
            select(AuditEvents).where(
                AuditEvents.action == action,
                AuditEvents.target_id == uuid.UUID(str(target)),
            )
        )
    )


def url(actors, rfq, suffix="", org="b") -> str:
    return f"{base(actors, org)}/{rfq['id']}{suffix}"


# ───────────────────────── I-RFQ-01 create, read, list ─────────────────────────


async def test_create_read_and_list(client, db_session, actors, vocab):
    rfq = await create_rfq(client, actors, vocab)
    assert rfq["status"] == "draft" and rfq["effective_status"] == "draft"
    assert rfq["version"] == 1 and rfq["currency"] == "EGP"
    assert rfq["number"] > 0
    item = rfq["items"][0]
    assert item["quantity"] == "1000.000"  # decimal strings
    assert item["product_type"]["code"] == "pizza_box"
    assert item["finishes"][0]["code"] == "foil_stamping"
    assert item["attributes"] == [{"name": "Flute", "value": "E"}]
    assert rfq["quote_deadline_cairo"].endswith(("+02:00", "+03:00"))
    assert rfq["server_time"]
    assert len(await audits(db_session, "rfq.created", rfq["id"])) == 1

    r = await client.get(url(actors, rfq), headers=actors.h("b_viewer"))
    assert r.status_code == 200 and r.json()["id"] == rfq["id"]

    for _ in range(2):
        await create_rfq(client, actors, vocab, title="Another RFQ")
    r = await client.get(base(actors) + "?limit=2", headers=actors.h("b_viewer"))
    page = r.json()
    assert r.status_code == 200 and len(page["items"]) == 2 and page["next_cursor"]
    r = await client.get(
        base(actors) + f"?limit=2&after={page['next_cursor']}",
        headers=actors.h("b_viewer"),
    )
    rest = r.json()["items"]
    ids = [i["id"] for i in page["items"] + rest]
    assert len(ids) == len(set(ids)) == 3
    assert rest[-1]["id"] == rfq["id"]  # newest first
    r = await client.get(base(actors) + "?q=another", headers=actors.h("b_viewer"))
    assert {i["title"] for i in r.json()["items"]} == {"Another RFQ"}
    r = await client.get(base(actors) + "?q=%25", headers=actors.h("b_viewer"))
    assert r.json()["items"] == []  # LIKE wildcards are literal


async def test_create_is_idempotent(client, db_session, actors, vocab):
    headers = actors.key("b_member")
    body = rfq_body(vocab)
    first = await client.post(base(actors), json=body, headers=headers)
    again = await client.post(base(actors), json=body, headers=headers)
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert again.json()["id"] == first.json()["id"]
    other = await client.post(
        base(actors), json=body | {"title": "Changed title"}, headers=headers
    )
    assert other.status_code == 422 and other.json()["code"] == "idempotency_key_reuse"
    missing = await client.post(base(actors), json=body, headers=actors.h("b_member"))
    assert missing.status_code == 400


@pytest.mark.parametrize("who", ["c_owner", "f_owner", "nobody", "staff_owner"])
async def test_other_organizations_get_404(client, actors, vocab, who):
    rfq = await create_rfq(client, actors, vocab)
    r = await client.get(url(actors, rfq), headers=actors.h(who))
    assert r.status_code == 404
    r = await client.get(base(actors), headers=actors.h(who))
    assert r.status_code == 404
    # Another buyer's own path never reaches this RFQ either.
    if who == "c_owner":
        r = await client.get(url(actors, rfq, org="c"), headers=actors.h(who))
        assert r.status_code == 404


async def test_factory_organization_cannot_use_rfq_routes(client, actors, vocab):
    r = await client.post(
        base(actors, "f"), json=rfq_body(vocab), headers=actors.key("f_owner")
    )
    assert r.status_code == 404


async def test_anonymous_is_401(client, actors):
    r = await client.get(base(actors))
    assert r.status_code == 401


# ───────────────────────── I-RFQ-02 validation (U-04) ─────────────────────────


@pytest.mark.parametrize(
    "change",
    [
        {"title": "ab"},
        {"title": "x" * 151},
        {"description": "x" * 4001},
        {"unknown_field": 1},
        {"quote_deadline": "2030-05-01T12:00:00"},  # no offset
        {"delivery_address": "line\nbreak"},
        {"attachments": [{"file_id": str(uuid.uuid4()), "item_position": 2}]},
    ],
)
async def test_header_validation(client, actors, vocab, change):
    r = await client.post(
        base(actors), json=rfq_body(vocab) | change, headers=actors.key("b_member")
    )
    assert r.status_code == 422, r.text


@pytest.mark.parametrize(
    "change",
    [
        {"quantity": "0"},
        {"quantity": "1.0001"},
        {"quantity": "100000000000000"},
        {"unit": "litre"},
        {"colors_count": 13},
        {"length_mm": 0},
        {"finish_ids": ["00000000-0000-0000-0000-000000000001"] * 2},
        {"attributes": [{"name": "A", "value": "1"}, {"name": "a", "value": "2"}]},
        {"attributes": [{"name": f"n{i}", "value": "v"} for i in range(21)]},
        {"name": ""},
    ],
)
async def test_item_validation(client, actors, vocab, change):
    body = rfq_body(vocab, items=[item_body(vocab, **change)])
    r = await client.post(base(actors), json=body, headers=actors.key("b_member"))
    assert r.status_code == 422, r.text


async def test_list_caps(client, actors, vocab):
    body = rfq_body(vocab, items=[item_body(vocab)] * 51)
    r = await client.post(base(actors), json=body, headers=actors.key("b_member"))
    assert r.status_code == 422
    body = rfq_body(vocab, items=[item_body(vocab)] * 50)
    r = await client.post(base(actors), json=body, headers=actors.key("b_member"))
    assert r.status_code == 201 and len(r.json()["items"]) == 50


async def test_vocabulary_rules(client, actors, vocab):
    wrong_list = rfq_body(vocab, packaging_type_id=str(vocab["material:kraft"]))
    r = await client.post(base(actors), json=wrong_list, headers=actors.key("b_member"))
    assert r.status_code == 422 and r.json()["code"] == "vocabulary_unknown"
    mismatch = rfq_body(
        vocab,
        items=[
            item_body(
                vocab,
                packaging_type_id=str(vocab["packaging_type:bag"]),
                product_type_id=str(vocab["product_type:pizza_box"]),
            )
        ],
    )
    r = await client.post(base(actors), json=mismatch, headers=actors.key("b_member"))
    assert r.status_code == 422 and r.json()["code"] == "vocabulary_mismatch"


async def test_draft_may_omit_publish_fields(client, actors, vocab):
    body = {"title": "Minimal draft"}
    r = await client.post(base(actors), json=body, headers=actors.key("b_member"))
    assert r.status_code == 201
    assert r.json()["items"] == [] and r.json()["quote_deadline"] is None


# ───────────────────────── I-RFQ-03 edit with versions ─────────────────────────


async def test_draft_replace_with_versions(client, actors, vocab):
    rfq = await create_rfq(client, actors, vocab)
    body = rfq_body(
        vocab, title="Renamed", items=[item_body(vocab), item_body(vocab, name="Lid")]
    )
    r = await client.put(
        url(actors, rfq), json=body | {"version": 1}, headers=actors.h("b_member")
    )
    assert r.status_code == 200, r.text
    edited = r.json()
    assert edited["version"] == 2 and edited["title"] == "Renamed"
    assert [i["position"] for i in edited["items"]] == [1, 2]
    stale = await client.put(
        url(actors, rfq), json=body | {"version": 1}, headers=actors.h("b_member")
    )
    assert stale.status_code == 409 and stale.json()["code"] == "version_mismatch"


# ───────────────────────── I-RFQ-04 delete ─────────────────────────


async def test_delete_draft_only(client, db_session, actors, vocab):
    rfq = await create_rfq(client, actors, vocab)
    r = await client.delete(
        url(actors, rfq, "?version=9"), headers=actors.h("b_member")
    )
    assert r.status_code == 409 and r.json()["code"] == "version_mismatch"
    r = await client.delete(
        url(actors, rfq, "?version=1"), headers=actors.h("b_member")
    )
    assert r.status_code == 204
    assert await db_session.get(Rfq, uuid.UUID(rfq["id"])) is None
    left = await db_session.scalar(
        select(func.count())
        .select_from(RfqItem)
        .where(RfqItem.rfq_id == uuid.UUID(rfq["id"]))
    )
    assert left == 0

    published = await published_rfq(client, actors, vocab)
    r = await client.delete(
        url(actors, published, f"?version={published['version']}"),
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_editable"


async def test_draft_cannot_be_cancelled(client, actors, vocab):
    rfq = await create_rfq(client, actors, vocab)
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": 1, "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_cancellable"


# ───────────────────────── I-RFQ-05 publish ─────────────────────────


async def test_publish(client, db_session, actors, vocab):
    rfq = await create_rfq(client, actors, vocab)
    published = await publish_rfq(client, actors, rfq)
    assert published["status"] == "published" and published["published_at"]
    assert published["version"] == rfq["version"] + 1
    assert len(await audits(db_session, "rfq.published", rfq["id"])) == 1
    again = await client.post(
        url(actors, rfq, "/publish"),
        json={"version": published["version"]},
        headers=actors.h("b_owner"),
    )
    assert again.status_code == 409 and again.json()["code"] == "rfq_not_editable"


async def test_publish_requires_every_field(client, actors, vocab):
    r = await client.post(
        base(actors), json={"title": "Bare draft"}, headers=actors.key("b_member")
    )
    rfq = r.json()
    r = await client.post(
        url(actors, rfq, "/publish"), json={"version": 1}, headers=actors.h("b_owner")
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_incomplete"
    assert set(r.json()["details"]["fields"]) == {
        "packaging_type_id",
        "delivery_governorate_id",
        "target_delivery_date",
        "quote_deadline",
        "items",
    }


@pytest.mark.parametrize(
    ("hours", "reason"),
    [(0.5, "too_soon"), (-1, "too_soon"), (24 * 61, "too_late")],
)
async def test_publish_deadline_range(client, actors, vocab, hours, reason):
    deadline = datetime.now(UTC) + timedelta(hours=hours)
    rfq = await create_rfq(
        client,
        actors,
        vocab,
        quote_deadline=deadline.isoformat(),
        target_delivery_date=(deadline + timedelta(days=5)).date().isoformat(),
    )
    r = await client.post(
        url(actors, rfq, "/publish"), json={"version": 1}, headers=actors.h("b_owner")
    )
    assert r.status_code == 409 and r.json()["code"] == "deadline_invalid"
    assert r.json()["details"]["reason"] == reason


async def test_publish_refuses_delivery_before_deadline(client, actors, vocab):
    deadline = datetime.now(UTC) + timedelta(days=5)
    rfq = await create_rfq(
        client,
        actors,
        vocab,
        quote_deadline=deadline.isoformat(),
        target_delivery_date=(deadline - timedelta(days=2)).date().isoformat(),
    )
    r = await client.post(
        url(actors, rfq, "/publish"), json={"version": 1}, headers=actors.h("b_owner")
    )
    assert r.json()["details"]["reason"] == "delivery_before_deadline"


# ───────────────────────── I-RFQ-06 frozen, extension ─────────────────────────


async def test_published_is_frozen_and_deadline_only_grows(
    client, db_session, actors, vocab
):
    rfq = await published_rfq(client, actors, vocab)
    r = await client.put(
        url(actors, rfq),
        json=rfq_body(vocab) | {"version": rfq["version"]},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_editable"

    current = datetime.fromisoformat(rfq["quote_deadline"])
    earlier = (current - timedelta(hours=1)).isoformat()
    r = await client.post(
        url(actors, rfq, "/deadline"),
        json={"version": rfq["version"], "quote_deadline": earlier},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 409 and r.json()["details"]["reason"] == "not_later"
    too_far = (datetime.now(UTC) + timedelta(days=61)).isoformat()
    r = await client.post(
        url(actors, rfq, "/deadline"),
        json={"version": rfq["version"], "quote_deadline": too_far},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 409 and r.json()["details"]["reason"] == "too_late"
    later = (current + timedelta(days=1)).isoformat()
    r = await client.post(
        url(actors, rfq, "/deadline"),
        json={"version": rfq["version"], "quote_deadline": later},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["quote_deadline"]) > current
    assert len(await audits(db_session, "rfq.deadline_extended", rfq["id"])) == 1


async def test_extend_refused_when_not_published(client, actors, vocab):
    draft = await create_rfq(client, actors, vocab)
    r = await client.post(
        url(actors, draft, "/deadline"),
        json={"version": 1, "quote_deadline": future(100)},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_published"


# ───────────────────────── I-RFQ-07 effective status ─────────────────────────


async def test_passed_deadline_is_closed_without_the_job(
    client, db_session, actors, vocab
):
    rfq = await published_rfq(client, actors, vocab)
    await make_due(db_session, rfq["id"])
    r = await client.get(url(actors, rfq), headers=actors.h("b_viewer"))
    body = r.json()
    assert body["status"] == "published" and body["effective_status"] == "closed"
    r = await client.get(base(actors) + "?status=closed", headers=actors.h("b_viewer"))
    assert [i["id"] for i in r.json()["items"]] == [rfq["id"]]
    r = await client.get(
        base(actors) + "?status=published", headers=actors.h("b_viewer")
    )
    assert r.json()["items"] == []
    # Reads never record the close.
    assert await audits(db_session, "rfq.closed", rfq["id"]) == []
    # Writes treat it as closed.
    for path, payload in (
        ("/close", {"version": body["version"]}),
        ("/deadline", {"version": body["version"], "quote_deadline": future(100)}),
    ):
        r = await client.post(
            url(actors, rfq, path), json=payload, headers=actors.h("b_owner")
        )
        assert r.status_code == 409 and r.json()["code"] == "rfq_not_published"


# ───────────────────────── I-RFQ-08 early close ─────────────────────────


async def test_early_close(client, db_session, actors, vocab):
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        url(actors, rfq, "/close"),
        json={"version": rfq["version"]},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    closed = r.json()
    assert closed["status"] == "closed" and closed["close_reason"] == "manual"
    [event] = await audits(db_session, "rfq.closed", rfq["id"])
    assert event.event_metadata == {"reason": "manual"}
    assert event.actor_user_id == actors.users["b_owner"]
    r = await client.post(
        url(actors, rfq, "/close"),
        json={"version": closed["version"]},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_published"


# ───────────────────────── I-RFQ-09 cancel ─────────────────────────


async def test_cancel_from_published_and_closed(client, db_session, actors, vocab):
    rfq = await published_rfq(client, actors, vocab)
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": rfq["version"], "reason": "other"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 422 and r.json()["code"] == "reason_required"
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": rfq["version"], "reason": "other", "note": "Supplier found"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    cancelled = r.json()
    assert (
        cancelled["status"] == "cancelled"
        and cancelled["cancel_note"] == "Supplier found"
    )
    [event] = await audits(db_session, "rfq.cancelled", rfq["id"])
    assert event.event_metadata == {"reason": "other"}  # never the note
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": cancelled["version"], "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_cancellable"

    other = await published_rfq(client, actors, vocab)
    r = await client.post(
        url(actors, other, "/close"),
        json={"version": other["version"]},
        headers=actors.h("b_owner"),
    )
    closed = r.json()
    r = await client.post(
        url(actors, other, "/cancel"),
        json={"version": closed["version"], "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


async def test_cancel_refused_from_awarded(client, db_session, actors, vocab):
    # Step 5.3: a real award (M5.3's CHECK no longer lets SQL set `awarded`
    # without its award, so the 5.1 shortcut is replaced; same expectation).
    rfq, _, q = await quoted(client, actors, vocab, db_session)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], q)
    assert r.status_code == 201, r.text
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": r.json()["rfq"]["version"], "reason": "budget"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "rfq_not_cancellable"


# ───────────────────────── I-RFQ-13 cancel records the due close ───────────


async def test_cancel_of_a_due_rfq_records_the_close_first(
    client, db_session, actors, vocab
):
    rfq = await published_rfq(client, actors, vocab)
    await make_due(db_session, rfq["id"])
    r = await client.post(
        url(actors, rfq, "/cancel"),
        json={"version": rfq["version"], "reason": "no_suitable_offers"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text  # the recorded close is no mismatch
    body = r.json()
    assert body["status"] == "cancelled" and body["close_reason"] == "deadline"
    assert body["closed_at"] == body["quote_deadline"]
    [closed] = await audits(db_session, "rfq.closed", rfq["id"])
    assert closed.event_metadata == {"reason": "deadline"}
    assert closed.actor_type == "system" and closed.actor_user_id is None
    assert len(await audits(db_session, "rfq.cancelled", rfq["id"])) == 1


# ───────────────────────── I-RFQ-10 duplicate ─────────────────────────


async def test_duplicate(client, db_session, actors, vocab, storage):
    file = await upload(client, actors)
    rfq = await published_rfq(
        client, actors, vocab, attachments=[{"file_id": file["id"], "item_position": 1}]
    )
    headers = actors.key("b_member")
    r = await client.post(url(actors, rfq, "/duplicate"), json={}, headers=headers)
    assert r.status_code == 201, r.text
    copy = r.json()
    assert (
        copy["id"] != rfq["id"] and copy["status"] == "draft" and copy["version"] == 1
    )
    assert copy["title"] == rfq["title"]
    strip = lambda items: [{k: v for k, v in i.items() if k != "id"} for i in items]
    assert strip(copy["items"]) == strip(rfq["items"])
    assert copy["attachments"] == rfq["attachments"]
    again = await client.post(url(actors, rfq, "/duplicate"), json={}, headers=headers)
    assert again.json()["id"] == copy["id"]  # replayed
    assert len(await audits(db_session, "rfq.created", copy["id"])) == 1
    r = await client.post(
        url(actors, rfq, "/duplicate", org="c"), json={}, headers=actors.key("c_owner")
    )
    assert r.status_code == 404


async def test_contact_is_kept_and_checked(client, actors, vocab):
    contact = {"contact_name": "نور", "contact_phone": "010 1234 5678"}
    rfq = await create_rfq(client, actors, vocab, **contact)
    r = await client.get(url(actors, rfq), headers=actors.h("b_viewer"))
    assert r.json()["contact_name"] == "نور"
    assert r.json()["contact_phone"] == "+201012345678"
    r = await client.post(
        url(actors, rfq, "/duplicate"), json={}, headers=actors.key("b_member")
    )
    assert r.json()["contact_phone"] == "+201012345678"
    bad = rfq_body(vocab) | {"contact_phone": "12345"}
    r = await client.post(base(actors), json=bad, headers=actors.key("b_member"))
    assert r.status_code == 422


# ───────────────────────── I-RFQ-11 attachments ─────────────────────────


async def test_attachments_purpose_owner_and_download(client, actors, vocab, storage):
    general = await upload(client, actors, purpose=None)
    r = await client.post(
        base(actors),
        json=rfq_body(vocab, attachments=[{"file_id": general["id"]}]),
        headers=actors.key("b_member"),
    )
    assert r.status_code == 422 and r.json()["code"] == "file_purpose"
    foreign = await upload(client, actors, who="c_owner", org="c")
    r = await client.post(
        base(actors),
        json=rfq_body(vocab, attachments=[{"file_id": foreign["id"]}]),
        headers=actors.key("b_member"),
    )
    assert r.status_code == 404
    mine = await upload(client, actors)
    rfq = await create_rfq(client, actors, vocab, attachments=[{"file_id": mine["id"]}])
    assert rfq["attachments"][0]["file_id"] == mine["id"]
    r = await client.get(
        url(actors, rfq, f"/attachments/{mine['id']}/content"),
        headers=actors.h("b_viewer"),
    )
    assert r.status_code == 200 and r.headers["content-disposition"].startswith(
        "attachment"
    )
    assert r.headers["cache-control"] == "private, no-store"
    r = await client.get(
        url(actors, rfq, f"/attachments/{general['id']}/content"),
        headers=actors.h("b_viewer"),
    )
    assert r.status_code == 404  # not attached
    # An attached file cannot be deleted (INV-18).
    r = await client.delete(
        f"/v1/organizations/{actors.orgs['b']}/files/{mine['id']}",
        headers=actors.h("b_member"),
    )
    assert r.status_code == 409 and r.json()["code"] == "file_in_use"


async def test_publish_requires_scanned_attachments(client, actors, vocab, storage):
    file = await upload(client, actors)  # the test scanner marks nothing
    rfq = await create_rfq(client, actors, vocab, attachments=[{"file_id": file["id"]}])

    class Scanning:
        marks_scanned = True

    set_scanner(Scanning())  # type: ignore[arg-type]
    try:
        r = await client.post(
            url(actors, rfq, "/publish"),
            json={"version": 1},
            headers=actors.h("b_owner"),
        )
        assert r.status_code == 409 and r.json()["code"] == "file_not_scanned"
    finally:
        set_scanner(None)


# ───────────────────────── I-RFQ-12 roles (PD5-53) ─────────────────────────


async def test_viewer_is_read_only(client, actors, vocab):
    rfq = await published_rfq(client, actors, vocab)
    draft = await create_rfq(client, actors, vocab)
    attempts = [
        ("POST", base(actors), rfq_body(vocab), True),
        ("PUT", url(actors, draft), rfq_body(vocab) | {"version": 1}, False),
        ("DELETE", url(actors, draft, "?version=1"), None, False),
        ("POST", url(actors, draft, "/publish"), {"version": 1}, False),
        (
            "POST",
            url(actors, rfq, "/deadline"),
            {"version": rfq["version"], "quote_deadline": future(200)},
            False,
        ),
        ("POST", url(actors, rfq, "/close"), {"version": rfq["version"]}, False),
        (
            "POST",
            url(actors, rfq, "/cancel"),
            {"version": rfq["version"], "reason": "budget"},
            False,
        ),
        ("POST", url(actors, rfq, "/duplicate"), {}, True),
    ]
    for method, path, body, keyed in attempts:
        headers = actors.key("b_viewer") if keyed else actors.h("b_viewer")
        r = await client.request(method, path, json=body, headers=headers)
        assert r.status_code == 403, (method, path, r.text)


async def test_member_allowed_and_owner_only_actions(client, actors, vocab):
    draft = await create_rfq(client, actors, vocab, who="b_member")
    r = await client.post(
        url(actors, draft, "/publish"),
        json={"version": 1},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "owner_required"
    rfq = await publish_rfq(client, actors, draft)
    r = await client.post(
        url(actors, rfq, "/deadline"),
        json={"version": rfq["version"], "quote_deadline": future(200)},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200  # extend: member allowed
    rfq = r.json()
    for path, body in (
        ("/close", {"version": rfq["version"]}),
        ("/cancel", {"version": rfq["version"], "reason": "budget"}),
    ):
        r = await client.post(
            url(actors, rfq, path), json=body, headers=actors.h("b_member")
        )
        assert r.status_code == 403 and r.json()["code"] == "owner_required"
    r = await client.post(
        url(actors, rfq, "/duplicate"), json={}, headers=actors.key("b_member")
    )
    assert r.status_code == 201
    copy = r.json()
    r = await client.delete(
        url(actors, copy, "?version=1"), headers=actors.h("b_member")
    )
    assert r.status_code == 204
