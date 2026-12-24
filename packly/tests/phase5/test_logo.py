"""The organization's logo: who sets it, which files qualify, who sees it."""

import uuid

import pytest
from sqlalchemy import select, update

from packly.core.audit import AuditEvents
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.catalog.models import Factory
from packly.modules.files.models import Files
from packly.modules.files.router import MAX_LOGO_BYTES
from packly.modules.identity.models import Organizations
from tests.phase5.conftest import make_factory

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


@pytest.fixture(autouse=True)
def storage(tmp_path):
    set_storage(LocalFileStorage(tmp_path / "files"))
    yield
    set_storage(None)


def org_url(actors, org="f") -> str:
    return f"/v1/organizations/{actors.orgs[org]}"


async def upload(
    client, actors, who="f_owner", *, purpose="logo", name="l.png", body=PNG
):
    return await client.post(
        f"{org_url(actors, who[0])}/files",
        content=body,
        headers=actors.h(who)
        | {
            "Content-Type": "application/octet-stream",
            "X-File-Name": name,
            "X-File-Purpose": purpose,
        },
    )


async def file_id(client, actors, who="f_owner", **kw) -> str:
    r = await upload(client, actors, who, **kw)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def put(client, actors, value, who="f_owner", org=None):
    return await client.put(
        f"{org_url(actors, org or who[0])}/logo",
        json={"file_id": value},
        headers=actors.h(who),
    )


async def shown(client, actors, who="f_viewer") -> str | None:
    """The logo as ``/v1/me`` and the organization itself report it."""
    r = await client.get("/v1/me", headers=actors.h(who))
    org = str(actors.orgs[who[0]])
    (mine,) = [
        m["organization"]
        for m in r.json()["memberships"]
        if m["organization"]["id"] == org
    ]
    r = await client.get(org_url(actors, who[0]), headers=actors.h(who))
    assert r.json()["organization"]["logo_file_id"] == mine["logo_file_id"]
    return mine["logo_file_id"]


async def status(db, value: str) -> str | None:
    return await db.scalar(select(Files.status).where(Files.id == uuid.UUID(value)))


async def test_set_replace_and_remove(client, db_session, actors):
    first, second = await file_id(client, actors), await file_id(client, actors)
    assert await shown(client, actors) is None
    r = await put(client, actors, first)
    assert (r.status_code, r.json()) == (200, {"logo_file_id": first})
    assert await shown(client, actors) == first
    r = await client.get(
        f"{org_url(actors)}/files/{first}/content", headers=actors.h("f_viewer")
    )
    assert (r.status_code, r.content) == (200, PNG)

    assert (await put(client, actors, first)).status_code == 200  # unchanged
    assert await status(db_session, first) == "active"
    assert (await put(client, actors, second)).status_code == 200
    assert await shown(client, actors) == second
    assert await status(db_session, first) == "deleted"
    assert (await put(client, actors, None)).status_code == 200
    assert await shown(client, actors) is None
    assert await status(db_session, second) == "deleted"
    events = await db_session.scalars(
        select(AuditEvents.event_metadata).where(
            AuditEvents.organization_id == actors.orgs["f"],
            AuditEvents.action == "organization.updated",
        )
    )
    assert list(events) == [{"fields": ["logo"]}] * 3


async def test_deleting_the_file_removes_the_logo(client, actors):
    logo = await file_id(client, actors, "b_owner")
    assert (await put(client, actors, logo, "b_owner")).status_code == 200
    r = await client.delete(
        f"{org_url(actors, 'b')}/files/{logo}", headers=actors.h("b_owner")
    )
    assert r.status_code == 204
    assert await shown(client, actors, "b_viewer") is None


async def test_only_owners_and_only_their_own_logo_files(client, actors):
    logo = await file_id(client, actors)
    for who, org, code in (
        ("f_member", "f", 403),
        ("f_viewer", "f", 403),
        ("b_owner", "f", 404),
        ("nobody", "f", 404),
    ):
        assert (await put(client, actors, logo, who, org)).status_code == code, who
    r = await put(client, actors, logo, "b_owner")  # another organization's file
    assert (r.status_code, r.json()["code"]) == (404, "file_not_found")
    gallery = await file_id(client, actors, purpose="gallery")
    r = await put(client, actors, gallery)
    assert (r.status_code, r.json()["code"]) == (422, "file_purpose_mismatch")
    assert await shown(client, actors) is None


async def test_a_logo_is_a_small_image(client, actors):
    r = await upload(client, actors, name="l.pdf", body=PDF)
    assert (r.status_code, r.json()["code"]) == (422, "file_purpose_mismatch")
    r = await upload(client, actors, body=PNG + b"\x00" * MAX_LOGO_BYTES)
    assert (r.status_code, r.json()["code"]) == (413, "payload_too_large")


async def test_buyers_see_the_logo_of_a_listed_factory(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab, listed=False)
    logos = {}
    for org in ("f", "g"):
        logos[org] = await file_id(client, actors, f"{org}_owner")
        r = await put(client, actors, logos[org], f"{org}_owner")
        assert r.status_code == 200, r.text
    directory = f"{org_url(actors, 'b')}/factory-directory"

    async def read(org, value, who="b_member"):
        return await client.get(
            f"{directory}/{actors.orgs[org]}/logo/{value}/content",
            headers=actors.h(who),
        )

    r = await client.get(
        directory, params={"q": "Factory"}, headers=actors.h("b_member")
    )
    entries = {e["organization_id"]: e["logo_file_id"] for e in r.json()["items"]}
    assert entries[str(actors.orgs["f"])] == logos["f"]
    r = await read("f", logos["f"])
    assert (r.status_code, r.content) == (200, PNG)
    assert r.headers["content-type"] == "image/png"

    private = await file_id(client, actors)  # uploaded, but not the logo
    for org, value in (("f", private), ("g", logos["g"]), ("f", logos["g"])):
        r = await read(org, value)
        assert (r.status_code, r.json()["code"]) == (404, "file_not_found")
    assert (await read("f", logos["f"], "f_owner")).status_code == 404


async def test_a_test_account_with_a_logo_can_be_deleted(client, db_session, actors):
    from packly.modules.accounts.service import delete_organization

    logo = await file_id(client, actors)
    assert (await put(client, actors, logo)).status_code == 200
    org = actors.orgs["f"]
    await delete_organization(
        db_session, actors.users["b_owner"], org, test_account=True
    )
    await db_session.commit()
    assert await db_session.get(Organizations, org, populate_existing=True) is None
    assert await status(db_session, logo) is None


async def test_the_logo_stays_with_quotations_and_orders(
    client, db_session, actors, vocab
):
    from tests.phase5.test_orders import ordered
    from tests.phase5.test_orders import read as read_order

    *_, order_id = await ordered(client, actors, vocab, db_session)
    factory = str(actors.orgs["f"])
    logo = await file_id(client, actors)
    assert (await put(client, actors, logo)).status_code == 200
    order = await read_order(client, actors, order_id)
    assert (order["factory_org_id"], order["factory_logo_file_id"]) == (factory, logo)

    async def get(path, who="b_owner"):
        return await client.get(
            f"{org_url(actors, who[0])}/{path}", headers=actors.h(who)
        )

    (row,) = (await get("orders")).json()["items"]
    assert (row["factory_org_id"], row["factory_logo_file_id"]) == (factory, logo)
    rfq = f"rfqs/{order['rfq_id']}"
    for body in (
        (await get(f"{rfq}/invitations")).json(),
        (await get(f"{rfq}/quotations")).json(),
    ):
        rows = body if isinstance(body, list) else body["items"]
        found = {
            r["factory"]["organization_id"]: r["factory"]["logo_file_id"] for r in rows
        }
        assert found[factory] == logo

    # The factory's own view names no logo to fetch.
    (row,) = (await get("orders", "f_owner")).json()["items"]
    assert (row["factory_org_id"], row["factory_logo_file_id"]) == (None, None)

    # Unlisted later: this buyer still sees it, others do not.
    await db_session.execute(
        update(Factory)
        .where(Factory.org_id == actors.orgs["f"])
        .values(rfq_listing=False)
    )
    await db_session.commit()
    path = f"factory-directory/{factory}/logo/{logo}/content"
    r = await get(path)
    assert (r.status_code, r.content) == (200, PNG)
    assert (await get(path, "c_owner")).status_code == 404
