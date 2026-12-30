"""The factory directory (E12) and its switch (E42): every factory is shown,
verified or not, unless its owner hid it (2026-12-30)."""

import importlib

from sqlalchemy import select, text

from packly.core.audit import AuditEvents
from packly.modules.catalog.models import Factory
from tests.phase5.conftest import make_factory
from tests.phase5.test_rfq_constraints import _run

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
    "verified",
}


def directory(actors, org="b") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/factory-directory"


async def test_unverified_factories_are_shown_and_marked(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab, verified=False)
    f, g = str(actors.orgs["f"]), str(actors.orgs["g"])

    async def seen(**params) -> dict[str, bool]:
        r = await client.get(
            directory(actors),
            params={"q": "Factory", "limit": 50, **params},
            headers=actors.h("b_member"),
        )
        assert r.status_code == 200
        found = {e["organization_id"]: e["verified"] for e in r.json()["items"]}
        return {k: v for k, v in found.items() if k in (f, g)}

    assert await seen() == {f: True, g: False}
    assert await seen(verified="true") == {f: True}  # the invitation picker
    assert await seen(verified="false") == {g: False}


async def test_a_new_profile_is_shown_from_the_start(db_session, actors):
    factory = Factory(
        org_id=actors.orgs["g"], name="New", wa_phone="+201000000001", kind="factory"
    )
    db_session.add(factory)
    await db_session.flush()
    await db_session.refresh(factory)
    assert factory.rfq_listing is True and factory.rfq_listing_changed_at is None


async def test_hidden_factories_are_not_shown(client, db_session, actors, vocab):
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


async def test_unverified_factory_can_be_shown_again(client, db_session, actors, vocab):
    await make_factory(
        db_session, actors.orgs["g"], vocab, verified=False, listed=False
    )
    r = await client.put(
        f"/v1/organizations/{actors.orgs['g']}/factory/rfq-listing",
        json={"listed": True, "version": 1},
        headers=actors.h("g_owner"),
    )
    assert r.status_code == 200 and r.json() == {"listed": True, "version": 2}


async def test_the_migration_shows_untouched_factories_only(db_session, actors, vocab):
    """Who never touched the switch is shown; who hid the factory stays hidden."""
    m = importlib.import_module(
        "migrations.versions.d4f8b2a6e1c9_directory_shows_every_factory"
    )
    await make_factory(db_session, actors.orgs["f"], vocab, listed=False)
    await make_factory(db_session, actors.orgs["g"], vocab, listed=False)
    await db_session.execute(
        text("UPDATE factories SET rfq_listing_changed_at = now() WHERE org_id = :o"),
        {"o": actors.orgs["g"]},
    )

    async def listed(org: str) -> bool | None:
        return await db_session.scalar(
            text("SELECT rfq_listing FROM factories WHERE org_id = :o"),
            {"o": actors.orgs[org]},
        )

    await _run(db_session, m.upgrade)
    assert (await listed("f"), await listed("g")) == (True, False)
    await _run(db_session, m.downgrade)
    assert (await listed("f"), await listed("g")) == (False, False)
    await _run(db_session, m.upgrade)
