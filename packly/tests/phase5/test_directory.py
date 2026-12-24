"""Step 5.2: factory directory (E12) and listing opt-in (E42; PD5-02, PD5-40)."""

from sqlalchemy import select

from packly.core.audit import AuditEvents
from tests.phase5.conftest import make_factory

PUBLIC_FIELDS = {
    "organization_id",
    "name",
    "display_name",
    "logo_file_id",
    "governorate",
    "city",
    "description",
    "established_year",
    "workforce_band",
    "coverage",
    "services",
    "capabilities",
    "verified",  # always true here (only verified factories are listed)
}


def directory(actors, org="b") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/factory-directory"


async def test_only_verified_listed_factories(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab, listed=False)
    r = await client.get(
        directory(actors), params={"q": "Factory"}, headers=actors.h("b_member")
    )
    assert r.status_code == 200
    ids = [e["organization_id"] for e in r.json()["items"]]
    assert str(actors.orgs["f"]) in ids and str(actors.orgs["g"]) not in ids
    entry = next(
        e for e in r.json()["items"] if e["organization_id"] == str(actors.orgs["f"])
    )
    assert set(entry) == PUBLIC_FIELDS  # S-09: no phone, no rates


async def test_directory_access(client, actors):
    r = await client.get(directory(actors), headers=actors.h("b_viewer"))
    assert r.status_code == 403
    for who, org in (("f_owner", "f"), ("nobody", "b"), ("c_owner", "b")):
        r = await client.get(directory(actors, org), headers=actors.h(who))
        assert r.status_code == 404, who


async def test_listing_toggle(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab, listed=False)
    url = f"/v1/organizations/{actors.orgs['f']}/factory/rfq-listing"
    r = await client.put(
        url, json={"listed": True, "version": 1}, headers=actors.h("f_member")
    )
    assert r.status_code == 403 and r.json()["code"] == "owner_required"
    r = await client.put(
        url, json={"listed": True, "version": 1}, headers=actors.h("f_owner")
    )
    assert r.status_code == 200 and r.json() == {"listed": True, "version": 2}
    r = await client.put(
        url, json={"listed": False, "version": 1}, headers=actors.h("f_owner")
    )
    assert r.status_code == 409 and r.json()["code"] == "version_mismatch"
    meta = await db_session.scalar(
        select(AuditEvents.event_metadata).where(
            AuditEvents.action == "factory.rfq_listing_changed"
        )
    )
    assert meta == {"listed": True}


async def test_unverified_factory_cannot_list(client, db_session, actors, vocab):
    await make_factory(
        db_session, actors.orgs["g"], vocab, verified=False, listed=False
    )
    r = await client.put(
        f"/v1/organizations/{actors.orgs['g']}/factory/rfq-listing",
        json={"listed": True, "version": 1},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "listing_requires_verification"
