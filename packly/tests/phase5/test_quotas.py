"""Phase 5, Step 5.5 hardening, test plan S-09: every Phase 5 quota key
answers 429 ``quota_exceeded`` with ``Retry-After`` on a route that consumes
it (each limit forced to zero for the test), and the refused request changes
nothing. ``rfq_invite`` and ``staff_support_read`` have their own tests in
test_invitations.py and test_staff_support.py.
"""

import uuid

import pytest
from sqlalchemy import func, select

from packly.core import user_limits
from packly.core.config import get_settings
from packly.modules.orders import router as orders_router
from packly.modules.orders.models import OrderEvent
from packly.modules.sourcing import buyer_router, factory_router
from packly.modules.sourcing.matching import service as suggestion_service
from packly.modules.sourcing.models import Rfq
from tests.phase5.conftest import base, draft_body, line, rfq_body
from tests.phase5.test_orders import ordered

ZERO = (user_limits.Window("hour", 0, 3600),)


async def _setup(client, actors, vocab, db):
    rfq, invitations, quotes, order_id = await ordered(client, actors, vocab, db)
    return {"rfq": rfq, "inv": invitations, "quotes": quotes, "order": order_id}


def _request(case: str, actors, vocab, w) -> tuple[str, str, dict, dict | None]:
    b = actors.orgs["b"]
    f = actors.orgs["f"]
    rfq = w["rfq"]
    if case == "rfq_write":
        return "POST", base(actors), actors.key("b_member"), rfq_body(vocab)
    if case == "factory_directory":
        return (
            "GET",
            f"/v1/organizations/{b}/factory-directory",
            actors.h("b_member"),
            None,
        )
    if case == "factory_suggestions":  # Phase 6A.5 (E3)
        url = f"{base(actors)}/{rfq['id']}/factory-suggestions"
        return "GET", url, actors.h("b_member"), None
    if case == "quotation_write":
        url = f"/v1/organizations/{f}/rfq-invitations/{w['inv']['f']}/quotation/draft"
        body = draft_body(rfq, lines=[line(rfq["items"][0])])
        return "PUT", url, actors.h("f_owner"), body
    if case == "award":
        q = w["quotes"]["g"]
        body = {
            "quotation_id": q["id"],
            "revision_id": q["current_revision"]["id"],
            "version": 1,
        }
        return "POST", f"{base(actors)}/{rfq['id']}/award", actors.key("b_owner"), body
    if case == "order_write":
        url = f"/v1/organizations/{f}/orders/{w['order']}/confirm"
        return "POST", url, actors.h("f_owner"), {"version": 1}
    if case == "cross_org_download:buyer":
        q = w["quotes"]["f"]
        url = (
            f"{base(actors)}/{rfq['id']}/quotations/{q['id']}/revisions/"
            f"{q['current_revision']['id']}/attachments/{uuid.uuid4()}/content"
        )
        return "GET", url, actors.h("b_viewer"), None
    if case == "cross_org_download:factory":
        url = (
            f"/v1/organizations/{f}/rfq-invitations/{w['inv']['f']}"
            f"/attachments/{uuid.uuid4()}/content"
        )
        return "GET", url, actors.h("f_viewer"), None
    assert case == "cross_org_download:order"
    url = f"/v1/organizations/{b}/orders/{w['order']}/documents/{uuid.uuid4()}/content"
    return "GET", url, actors.h("b_viewer"), None


CASES = {
    "rfq_write": (buyer_router, "RFQ_WRITE"),
    "factory_directory": (buyer_router, "FACTORY_DIRECTORY"),
    "factory_suggestions": (suggestion_service, "QUOTA"),
    "quotation_write": (factory_router, "QUOTATION_WRITE"),
    "award": (buyer_router, "AWARD"),
    "order_write": (orders_router, "ORDER_WRITE"),
    "cross_org_download:buyer": (buyer_router, "CROSS_ORG_DOWNLOAD"),
    "cross_org_download:factory": (factory_router, "CROSS_ORG_DOWNLOAD"),
    "cross_org_download:order": (orders_router, "CROSS_ORG_DOWNLOAD"),
}


@pytest.mark.parametrize("case", sorted(CASES))
async def test_each_quota_key_refuses_with_retry_after(
    client, db_session, actors, vocab, monkeypatch, case
):
    w = await _setup(client, actors, vocab, db_session)
    module, name = CASES[case]
    monkeypatch.setattr(module, name, ZERO)
    if case == "factory_suggestions":  # the route exists only with its flag on
        monkeypatch.setattr(get_settings(), "factory_suggestions_enabled", True)
    rfqs = await db_session.scalar(select(func.count()).select_from(Rfq))
    events = await db_session.scalar(select(func.count()).select_from(OrderEvent))

    method, url, headers, body = _request(case, actors, vocab, w)
    r = await client.request(method, url, headers=headers, json=body)

    assert r.status_code == 429, (case, r.status_code, r.text)
    assert r.json()["code"] == "quota_exceeded"
    assert int(r.headers["Retry-After"]) > 0
    # Nothing was written by the refused request.
    db_session.expire_all()
    assert await db_session.scalar(select(func.count()).select_from(Rfq)) == rfqs
    assert (
        await db_session.scalar(select(func.count()).select_from(OrderEvent)) == events
    )
