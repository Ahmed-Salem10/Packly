"""Step 5.2: quotations and revisions (Q1–Q5, E21–E27; PD5-20, PD5-42,
PD5-43, PD5-53)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from packly.core.audit import AuditEvents
from packly.modules.notifications.models import Notifications
from tests.phase5.conftest import (
    accept,
    draft_body,
    fac,
    inv_base,
    invite,
    item_body,
    make_due,
    make_factory,
    published_rfq,
    quoted,
    upload,
)


def q_url(actors, inv_id, tail="", org="f") -> str:
    return f"{fac(actors, org)}/{inv_id}/quotation{tail}"


async def _accepted(client, db_session, actors, vocab, **rfq_overrides):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab, **rfq_overrides)
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    return rfq, inv["id"]


async def test_draft_submit_and_totals(client, db_session, actors, vocab):
    rfq, _inv_id, q = await quoted(client, actors, vocab, db_session)
    current = q["current_revision"]
    assert q["status"] == "submitted" and q["draft"] is None
    assert current["revision_no"] == 1 and current["is_current"]
    # 1000 × 2.50 = 2500.00; VAT 14 % = 350.00 (PD5-42).
    assert current["items_subtotal"] == "2500.00"
    assert current["tax_amount"] == "350.00"
    assert current["total"] == "2850.00"
    assert current["submitted_at"] is not None
    audited = await db_session.scalar(
        select(AuditEvents.event_metadata).where(
            AuditEvents.action == "quotation.submitted"
        )
    )
    assert audited == {"revision_no": "1"}
    kinds = list(
        await db_session.scalars(
            select(Notifications.kind).where(
                Notifications.user_id == actors.users["b_owner"]
            )
        )
    )
    assert "rfq.quotation_submitted" in kinds
    # The buyer sees the state, not the prices, in the invitation list.
    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_viewer"))
    summary = r.json()[0]["quotation"]
    assert summary["status"] == "submitted" and summary["current_revision_no"] == 1
    assert "total" not in summary


async def test_partial_quotation_marks_not_quoted(client, db_session, actors, vocab):
    rfq, inv_id = await _accepted(
        client,
        db_session,
        actors,
        vocab,
        items=[item_body(vocab), item_body(vocab, name="Second box")],
    )
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    assert draft["not_quoted"] == [rfq["items"][1]["id"]]
    assert len(draft["lines"]) == 1


async def test_draft_validation(client, db_session, actors, vocab):
    rfq, inv_id = await _accepted(client, db_session, actors, vocab)
    line = draft_body(rfq)["lines"][0]
    cases = [
        ({"currency": "USD"}, "currency_mismatch"),
        ({"lines": [line | {"offered_quantity": "500"}]}, "deviation_required"),
        ({"lines": [line | {"moq": "2000"}]}, "moq_exceeds_quantity"),
        (
            {"lines": [line | {"rfq_item_id": "00000000-0000-0000-0000-000000000001"}]},
            "unknown_item",
        ),
        ({"vat_treatment": "no_vat", "tax_rate_percent": "14.00"}, "vat_rate_invalid"),
        (
            {
                "delivery_method": "ex_works",
                "charges": [{"kind": "shipping", "amount": "100.00"}],
            },
            "charge_not_applicable",
        ),
    ]
    for change, code in cases:
        r = await client.put(
            q_url(actors, inv_id, "/draft"),
            json=draft_body(rfq, **change),
            headers=actors.h("f_member"),
        )
        assert r.status_code == 422, (code, r.text)
        assert r.json()["code"] == code


async def test_draft_needs_acceptance_and_versions(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    url = q_url(actors, inv["id"], "/draft")
    r = await client.put(url, json=draft_body(rfq), headers=actors.h("f_member"))
    assert r.status_code == 409 and r.json()["code"] == "invitation_not_accepted"
    await accept(client, actors, inv["id"])
    r = await client.put(url, json=draft_body(rfq), headers=actors.h("f_viewer"))
    assert r.status_code == 403
    r = await client.put(url, json=draft_body(rfq), headers=actors.h("f_member"))
    assert r.status_code == 200
    version = r.json()["version"]
    r = await client.put(url, json=draft_body(rfq), headers=actors.h("f_member"))
    assert r.status_code == 409 and r.json()["code"] == "version_mismatch"
    r = await client.put(
        url, json=draft_body(rfq, version=version), headers=actors.h("f_member")
    )
    assert r.status_code == 200 and r.json()["version"] == version + 1


async def test_submit_and_withdraw_are_owner_only(client, db_session, actors, vocab):
    _rfq, inv_id, q = await quoted(client, actors, vocab, db_session, submit=False)
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": q["version"]},
        headers=actors.key("f_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "owner_required"
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": q["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 200
    q = r.json()
    r = await client.post(
        q_url(actors, inv_id, "/withdraw"),
        json={"version": q["version"], "reason": "capacity"},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "owner_required"


async def test_revise_supersedes(client, db_session, actors, vocab):
    rfq, inv_id, q = await quoted(client, actors, vocab, db_session)
    r = await client.post(
        q_url(actors, inv_id, "/draft/from-current"),
        json={"version": q["version"]},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["draft"]["revision_no"] == 2
    assert q["draft"]["lines"] == q["current_revision"]["lines"]
    line = q["draft"]["lines"][0]
    body = draft_body(rfq, version=q["version"])
    body["lines"][0]["unit_price"] = "2.00"
    assert Decimal(line["unit_price"]) == Decimal("2.50")
    r = await client.put(
        q_url(actors, inv_id, "/draft"), json=body, headers=actors.h("f_member")
    )
    assert r.status_code == 200
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": r.json()["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["current_revision"]["revision_no"] == 2
    assert q["current_revision"]["total"] == "2280.00"
    [old] = q["history"]
    assert old["status"] == "superseded" and old["superseded_at"] is not None
    r = await client.get(
        q_url(actors, inv_id, f"/revisions/{old['id']}"), headers=actors.h("f_viewer")
    )
    assert r.status_code == 200 and r.json()["total"] == "2850.00"
    kinds = list(
        await db_session.scalars(
            select(Notifications.kind).where(
                Notifications.user_id == actors.users["b_owner"]
            )
        )
    )
    assert "rfq.quotation_revised" in kinds


async def test_discard(client, db_session, actors, vocab):
    _rfq, inv_id, q = await quoted(client, actors, vocab, db_session, submit=False)
    r = await client.delete(
        q_url(actors, inv_id, f"/draft?version={q['version']}"),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 204
    r = await client.get(q_url(actors, inv_id), headers=actors.h("f_owner"))
    assert r.status_code == 404  # nothing was ever submitted


async def test_submitted_revision_is_immutable(client, db_session, actors, vocab):
    _, _, q = await quoted(client, actors, vocab, db_session)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.DBAPIError, match="cannot change"):
            await db_session.execute(
                sa.text("UPDATE quotation_revisions SET total = 1 WHERE id = :i"),
                {"i": q["current_revision"]["id"]},
            )
        await nested.rollback()


async def test_deadline_refuses_submit_and_withdraw(client, db_session, actors, vocab):
    rfq, inv_id, q = await quoted(client, actors, vocab, db_session, submit=False)
    await make_due(db_session, rfq["id"])
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": q["version"]},
        headers=actors.key("f_owner"),
    )
    # Stored published, clock past the deadline (PD5-43, architecture 4.2).
    assert r.status_code == 409 and r.json()["code"] == "deadline_passed"
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, version=q["version"]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 409


async def test_withdraw(client, db_session, actors, vocab):
    rfq, inv_id, q = await quoted(client, actors, vocab, db_session)
    url = q_url(actors, inv_id, "/withdraw")
    r = await client.post(
        url,
        json={"version": q["version"], "reason": "other"},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 422 and r.json()["code"] == "reason_required"
    r = await client.post(
        url,
        json={"version": q["version"], "reason": "pricing_error"},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200
    assert r.json()["status"] == "withdrawn"
    # The factory still sees its own withdrawn offer.
    assert r.json()["current_revision"]["offer_state"] == "withdrawn"
    r = await client.get(inv_base(actors, rfq["id"]), headers=actors.h("b_owner"))
    assert r.json()[0]["quotation"]["status"] == "withdrawn"
    # A withdrawn quotation blocks revoking (I5).
    inv = r.json()[0]
    r = await client.post(
        f"{inv_base(actors, rfq['id'])}/{inv['id']}/revoke",
        json={"version": inv["version"], "reason": "factory_unsuitable"},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "invitation_has_quotation"


async def test_validity_range(client, db_session, actors, vocab):
    rfq, inv_id = await _accepted(client, db_session, actors, vocab)
    too_late = (datetime.now(UTC) + timedelta(days=400)).date().isoformat()
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, valid_until=too_late),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": r.json()["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "validity_invalid"


async def test_quotation_files(client, db_session, actors, vocab, storage):
    rfq, inv_id = await _accepted(client, db_session, actors, vocab)
    wrong = await upload(client, actors, who="f_member", org="f", purpose="rfq")
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, attachments=[{"file_id": wrong["id"]}]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 422 and r.json()["code"] == "file_purpose"
    buyer_file = await upload(client, actors, purpose="quotation")
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, attachments=[{"file_id": buyer_file["id"]}]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 404
    file = await upload(client, actors, who="f_member", org="f", purpose="quotation")
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, attachments=[{"file_id": file["id"]}]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["draft"]["attachments"][0]["file_id"] == file["id"]
    r = await client.delete(
        f"/v1/organizations/{actors.orgs['f']}/files/{file['id']}",
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "file_in_use"


async def test_other_factory_cannot_see_quotation(client, db_session, actors, vocab):
    _, inv_id, _ = await quoted(client, actors, vocab, db_session)
    r = await client.get(q_url(actors, inv_id, org="g"), headers=actors.h("g_owner"))
    assert r.status_code == 404
    r = await client.get(q_url(actors, inv_id), headers=actors.h("g_owner"))
    assert r.status_code == 404


async def test_empty_duplicate_and_no_draft(client, db_session, actors, vocab):
    rfq, inv_id = await _accepted(client, db_session, actors, vocab)
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": 1},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "quotation_no_draft"
    line = draft_body(rfq)["lines"][0]
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, lines=[line, line]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 422
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, lines=[]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200  # a draft may be empty
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": r.json()["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "quotation_empty"


async def test_amount_too_large_and_server_totals(client, db_session, actors, vocab):
    rfq, inv_id = await _accepted(client, db_session, actors, vocab)
    line = draft_body(rfq)["lines"][0] | {"unit_price": "9999999999.9999"}
    r = await client.put(
        q_url(actors, inv_id, "/draft"),
        json=draft_body(rfq, lines=[line]),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 422 and r.json()["code"] == "amount_too_large"
    body = draft_body(rfq) | {"total": "1.00"}  # client totals are not accepted
    r = await client.put(
        q_url(actors, inv_id, "/draft"), json=body, headers=actors.h("f_member")
    )
    assert r.status_code == 422


async def test_resubmit_after_withdraw(client, db_session, actors, vocab):
    _rfq, inv_id, q = await quoted(client, actors, vocab, db_session)
    r = await client.post(
        q_url(actors, inv_id, "/withdraw"),
        json={"version": q["version"], "reason": "capacity"},
        headers=actors.h("f_owner"),
    )
    r = await client.post(
        q_url(actors, inv_id, "/draft/from-current"),
        json={"version": r.json()["version"]},
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        q_url(actors, inv_id, "/submit"),
        json={"version": r.json()["version"]},
        headers=actors.key("f_owner"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "submitted"
    assert r.json()["current_revision"]["revision_no"] == 2
