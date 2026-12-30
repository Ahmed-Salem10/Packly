"""A factory's page for buyers: its public entry and its cleaned gallery."""

import uuid

import pytest
from sqlalchemy import text, update

from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.catalog.models import Factory
from packly.modules.files.models import Files
from tests.phase5.conftest import make_factory
from tests.phase5.test_directory import PUBLIC_FIELDS, directory
from tests.phase5.test_logo import file_id, org_url
from tests.test_photo_privacy import SECRET, jpeg


@pytest.fixture(autouse=True)
def storage(tmp_path):
    set_storage(LocalFileStorage(tmp_path / "files"))
    yield
    set_storage(None)


async def photos(client, actors, org="f", count=2) -> list[str]:
    ids = [
        await file_id(
            client,
            actors,
            f"{org}_owner",
            purpose="gallery",
            name="01012345678.jpg",
            body=jpeg(),
        )
        for _ in range(count)
    ]
    r = await client.get(
        f"{org_url(actors, org)}/factory/gallery", headers=actors.h(f"{org}_owner")
    )
    r = await client.put(
        f"{org_url(actors, org)}/factory/gallery",
        json={"version": r.json()["version"], "file_ids": ids},
        headers=actors.h(f"{org}_owner"),
    )
    assert r.status_code == 200, r.text
    return ids


async def page(client, actors, org="f", who="b_member"):
    return await client.get(
        f"{directory(actors, who[0])}/{actors.orgs[org]}", headers=actors.h(who)
    )


async def photo(client, actors, value, org="f", who="b_member"):
    return await client.get(
        f"{directory(actors, who[0])}/{actors.orgs[org]}/photos/{value}/content",
        headers=actors.h(who),
    )


async def test_the_page_has_public_fields_and_the_gallery(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab, verified=False)
    await db_session.execute(
        update(Factory)
        .where(Factory.org_id == actors.orgs["f"])
        .values(address="7 Hidden Street")
    )
    await db_session.commit()
    ids = await photos(client, actors)
    r = await page(client, actors)
    assert r.status_code == 200, r.text
    assert set(r.json()) == PUBLIC_FIELDS | {"photos"}  # S-09: no phone, no address
    assert r.json()["photos"] == ids and "Hidden Street" not in r.text
    r = await page(client, actors, "g")  # unverified: shown, and marked
    assert (r.json()["verified"], r.json()["photos"]) == (False, [])


async def test_a_photo_carries_no_place_and_no_file_name(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    first, _ = await photos(client, actors)
    r = await photo(client, actors, first)
    assert (r.status_code, r.headers["content-type"]) == (200, "image/jpeg")
    assert SECRET not in r.content and r.content.startswith(b"\xff\xd8")
    assert int(r.headers["content-length"]) == len(r.content)
    assert "01012345678" not in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "private, no-store"
    # The factory's own copy is untouched.
    r = await client.get(
        f"{org_url(actors)}/files/{first}/content", headers=actors.h("f_viewer")
    )
    assert r.content == jpeg()


async def test_only_gallery_photos_of_shown_factories(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    first, second = await photos(client, actors)
    (other,) = await photos(client, actors, "g", 1)
    loose = await file_id(client, actors, purpose="gallery", body=jpeg(), name="a.jpg")
    for value in (other, loose, str(uuid.uuid4())):
        r = await photo(client, actors, value)
        assert (r.status_code, r.json()["code"]) == (404, "file_not_found")

    r = await client.put(  # removed from the gallery: gone for buyers at once
        f"{org_url(actors)}/factory/gallery",
        json={"version": 2, "file_ids": [second]},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200, r.text
    assert (await photo(client, actors, first)).status_code == 404
    assert (await page(client, actors)).json()["photos"] == [second]


@pytest.mark.parametrize("case", ["hidden", "inactive", "suspended", "file_deleted"])
async def test_what_the_directory_hides_has_no_page(
    client, db_session, actors, vocab, case
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    first, second = await photos(client, actors)
    org = {"o": actors.orgs["f"]}
    if case == "file_deleted":
        await db_session.execute(
            update(Files)
            .where(Files.id == uuid.UUID(first))
            .values(status="deleted", deleted_at=text("now()"))
        )
    else:
        change = {
            "hidden": "UPDATE factories SET rfq_listing = false WHERE org_id = :o",
            "inactive": "UPDATE factories SET active = false WHERE org_id = :o",
            "suspended": "UPDATE organizations SET suspended_at = now(), suspension_reason = 'x' WHERE id = :o",
        }[case]
        await db_session.execute(text(change), org)
    await db_session.commit()
    assert (await photo(client, actors, first)).status_code == 404
    r = await page(client, actors)
    if case == "file_deleted":
        assert r.json()["photos"] == [second]
    else:
        assert (r.status_code, r.json()["code"]) == (404, "not_found")


async def test_who_may_open_the_page(client, db_session, actors, vocab):
    await make_factory(db_session, actors.orgs["f"], vocab)
    (first,) = await photos(client, actors, count=1)
    for who, code in (("b_viewer", 403), ("f_owner", 404)):
        assert (await page(client, actors, who=who)).status_code == code, who
        assert (await photo(client, actors, first, who=who)).status_code == code, who
    url = f"{directory(actors)}/{actors.orgs['f']}"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=actors.h("nobody"))).status_code == 404
