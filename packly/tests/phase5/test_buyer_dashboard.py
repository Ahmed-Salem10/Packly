"""The buyer dashboard and the quotation figures in the RFQ list."""

import pytest

from tests.phase5.conftest import award, close_rfq, create_rfq, quoted, two_quotes


def url(actors, org="b") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/buyer-dashboard"


async def _read(client, actors, who="b_viewer") -> dict:
    r = await client.get(url(actors), headers=actors.h(who))
    assert r.status_code == 200, r.text
    return r.json()


async def _summary(client, actors, rfq_id: str) -> dict:
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/rfqs", headers=actors.h("b_viewer")
    )
    return next(i for i in r.json()["items"] if i["id"] == rfq_id)


async def test_empty_dashboard(client, actors):
    body = await _read(client, actors)
    assert (body["rfqs"], body["quotations"], body["active_orders"]) == (0, 0, 0)
    assert body["first_quotation_hours"] is None
    assert body["activity"] == []
    assert len(body["months"]) == 6
    assert body["months"] == sorted(body["months"], key=lambda m: m["month"])
    assert all(m["rfqs"] == m["quotations"] == 0 for m in body["months"])


async def test_counts_activity_and_lowest_complete_offer(
    client, actors, vocab, db_session
):
    rfq, _, quotes = await two_quotes(client, actors, vocab, db_session)
    await create_rfq(client, actors, vocab)  # a draft
    body = await _read(client, actors)
    assert (body["rfqs"], body["quotations"], body["active_orders"]) == (2, 2, 0)
    assert body["first_quotation_hours"] is not None
    assert body["months"][-1]["rfqs"] == body["months"][-1]["quotations"] == 2
    assert [e["kind"] for e in body["activity"]] == [
        "quotation_received",
        "quotation_received",
        "rfq_published",
    ]
    assert all(e["id"] == rfq["id"] for e in body["activity"])

    # ``g`` is cheaper but quotes one item of two: it is not the lowest total.
    row = await _summary(client, actors, rfq["id"])
    assert row["quotation_count"] == 2
    full = quotes["f"]["current_revision"]["total"]
    assert row["lowest_total"] == full

    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/rfqs?with_quotations=true",
        headers=actors.h("b_viewer"),
    )
    assert [i["id"] for i in r.json()["items"]] == [rfq["id"]]


async def test_a_draft_quotation_is_not_revealed(client, actors, vocab, db_session):
    rfq, *_ = await quoted(client, actors, vocab, db_session, submit=False)
    body = await _read(client, actors)
    assert body["quotations"] == 0
    assert [e["kind"] for e in body["activity"]] == ["rfq_published"]
    row = await _summary(client, actors, rfq["id"])
    assert (row["quotation_count"], row["lowest_total"]) == (0, None)


async def test_an_award_becomes_an_active_order(client, actors, vocab, db_session):
    rfq, _, quotes = await two_quotes(client, actors, vocab, db_session)
    await close_rfq(client, actors, rfq["id"])
    r = await award(client, actors, rfq["id"], quotes["f"])
    assert r.status_code in (200, 201), r.text
    body = await _read(client, actors)
    assert body["active_orders"] == 1
    # Order within the list is not checked: one test transaction, one now().
    [order] = [e for e in body["activity"] if e["kind"] == "order"]
    assert order["order_status"] == "pending_confirmation"


@pytest.mark.parametrize("who", ["f_owner", "c_owner"])
async def test_only_the_buyers_members_read_it(client, actors, who):
    r = await client.get(url(actors), headers=actors.h(who))
    assert r.status_code == 404
