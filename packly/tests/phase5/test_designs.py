"""Saved packaging designs: access, validation, versions and isolation."""

import copy
import uuid

import pytest

DOCUMENT = {
    "product": "paper_bag",
    "size": {"length_mm": 240, "width_mm": 100, "height_mm": 320},
    "material": "kraft",
    "sides": {
        "front": {
            "background": "#0b3f8c",
            "pattern": {"kind": "dots", "color": "#ffffff", "scale": 0.1},
            "layers": [
                {"id": "t1", "type": "text", "text": "متجر الورد", "font": "cairo",
                 "size": 0.2, "color": "#ffffff", "x": 0.5, "y": 0.4},
                {"id": "s1", "type": "shape", "shape": "circle", "color": "#ffcc00",
                 "x": 0.5, "y": 0.7, "w": 0.3, "h": 0.3},
                {"id": "i1", "type": "image", "file_id": str(uuid.uuid4()),
                 "x": 0.5, "y": 0.2, "w": 0.3, "h": 0.2},
            ],
        }
    },
}  # fmt: skip


def url(actors, org="b", design=None) -> str:
    base = f"/v1/organizations/{actors.orgs[org]}/designs"
    return f"{base}/{design}" if design else base


async def _create(client, actors, name="شنطة العيد", who="b_member"):
    return await client.post(
        url(actors), json={"name": name, "document": DOCUMENT}, headers=actors.h(who)
    )


async def test_create_read_replace_delete(client, actors):
    r = await _create(client, actors)
    assert r.status_code == 201, r.text
    design = r.json()
    assert design["version"] == 1
    assert design["document"]["sides"]["front"]["layers"][0]["text"] == "متجر الورد"

    r = await client.get(url(actors), headers=actors.h("b_viewer"))
    assert [d["id"] for d in r.json()["items"]] == [design["id"]]

    body = {"name": "New", "document": DOCUMENT, "version": 1}
    path = url(actors, design=design["id"])
    r = await client.put(path, json=body, headers=actors.h("b_owner"))
    assert (r.status_code, r.json()["version"]) == (200, 2)
    r = await client.put(path, json=body, headers=actors.h("b_member"))
    assert (r.status_code, r.json()["code"]) == (409, "version_mismatch")

    r = await client.delete(path, headers=actors.h("b_member"))
    assert r.status_code == 204
    r = await client.get(path, headers=actors.h("b_viewer"))
    assert r.status_code == 404


async def test_viewers_only_read(client, actors):
    assert (await _create(client, actors, who="b_viewer")).status_code == 403
    design = (await _create(client, actors)).json()
    path = url(actors, design=design["id"])
    h = actors.h("b_viewer")
    body = {"name": "x", "document": DOCUMENT, "version": 1}
    assert (await client.get(path, headers=h)).status_code == 200
    assert (await client.put(path, json=body, headers=h)).status_code == 403
    assert (await client.delete(path, headers=h)).status_code == 403


async def test_other_organizations_see_nothing(client, actors):
    design = (await _create(client, actors)).json()
    body = {"name": "x", "document": DOCUMENT, "version": 1}
    # Through the owner's address, and through the caller's own.
    for who, org in (("c_owner", "b"), ("c_owner", "c"), ("f_owner", "b"),
                     ("f_owner", "f"), ("staff_owner", "b"), ("nobody", "b")):  # fmt: skip
        path = url(actors, org, design["id"])
        h = actors.h(who)
        assert (await client.get(path, headers=h)).status_code == 404
        assert (await client.put(path, json=body, headers=h)).status_code == 404
        assert (await client.delete(path, headers=h)).status_code == 404


def _broken(change):
    doc = copy.deepcopy(DOCUMENT)
    change(doc)
    return doc


@pytest.mark.parametrize(
    "document",
    [
        _broken(lambda d: d.update(product="shirt")),
        _broken(lambda d: d["sides"].update(top={})),  # a bag has no top
        _broken(lambda d: d["size"].update(length_mm=0)),
        _broken(lambda d: d["sides"]["front"].update(background="red")),
        _broken(lambda d: d["sides"]["front"]["layers"][0].update(html="<b>")),
        _broken(lambda d: d["sides"]["front"]["layers"][2].update(file_id="x")),
        _broken(
            lambda d: d["sides"]["front"].update(
                layers=[d["sides"]["front"]["layers"][1]] * 201
            )
        ),
    ],
)
async def test_invalid_documents_are_refused(client, actors, document):
    r = await client.post(
        url(actors),
        json={"name": "x", "document": document},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 422, r.text


async def test_the_number_of_designs_is_bounded(client, actors, monkeypatch):
    monkeypatch.setattr("packly.modules.designs.router.MAX_DESIGNS", 1)
    assert (await _create(client, actors)).status_code == 201
    r = await _create(client, actors)
    assert (r.status_code, r.json()["code"]) == (409, "design_limit_reached")
