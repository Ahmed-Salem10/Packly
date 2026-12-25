"""Packly Studio: document fields, versions, RFQ links, templates, brand kit,
file protection and statistics."""

import copy
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from packly.modules.designs import service
from tests.phase5.conftest import (
    create_rfq,
    invite,
    make_factory,
    publish_rfq,
    rfq_body,
    upload,
)
from tests.phase5.test_designs import DOCUMENT, _create, url

PATH = "M0 0L100 0C100 50 50 100 0 100Z"
STUDIO: dict[str, Any] = {
    **copy.deepcopy(DOCUMENT),
    "structure": "flat_bottom",
    "coating": "matte",
    "finish_notes": "فويل على الاسم",
    "print": {"bleed_mm": 3, "safe_mm": 5, "from_factory": True},
}
STUDIO["sides"]["back"] = {
    "background": None,
    "gradient": {
        "kind": "linear", "angle": 90,
        "stops": [{"at": 0, "color": "#000000"}, {"at": 1, "color": "#ffffff"}],
    },
    "layers": [
        {"id": "p1", "type": "path", "d": PATH, "color": "#112233", "x": 0.5,
         "y": 0.5, "w": 0.4, "h": 0.4, "group": "g1", "locked": True,
         "finish": "foil_gold", "stroke": {"color": "#ffffff", "width": 0.01}},
        {"id": "t1", "type": "text", "text": "سطر\nتاني", "font": "tajawal",
         "size": 0.1, "color": "#000000", "x": 0.5, "y": 0.5, "group": "g1",
         "width": 0.6, "line_height": 1.4, "direction": "rtl"},
        {"id": "i1", "type": "image", "file_id": str(uuid.uuid4()), "x": 0.5,
         "y": 0.5, "w": 0.3, "h": 0.2, "crop": {"x": 0.1, "y": 0, "w": 0.5, "h": 1}},
    ],
}  # fmt: skip


def _path(**change) -> dict:
    doc = copy.deepcopy(STUDIO)
    doc["sides"]["back"]["layers"][0].update(change)
    return doc


async def _version(client, actors, design, **body):
    return await client.post(
        f"{url(actors, design=design['id'])}/versions",
        json={"version": design["version"], **body},
        headers=actors.h("b_member"),
    )


async def _save(client, actors, design, document=None, name="Changed"):
    r = await client.put(
        url(actors, design=design["id"]),
        json={
            "name": name,
            "document": document or DOCUMENT,
            "version": design["version"],
        },
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_studio_document_is_kept_and_old_ones_stay_valid(client, actors):
    r = await client.post(
        url(actors),
        json={"name": "Studio", "document": STUDIO},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 201, r.text
    layer = r.json()["document"]["sides"]["back"]["layers"][0]
    assert (layer["d"], layer["finish"], layer["group"]) == (PATH, "foil_gold", "g1")
    old = (await _create(client, actors)).json()["document"]
    assert old["structure"] is None


@pytest.mark.parametrize(
    "document",
    [
        _path(d="M0 0L1 1<script>"),
        _path(d="url(javascript:1)"),
        _path(d=""),
        _path(finish="holographic"),
        _path(stroke={"color": "red", "width": 0.1}),
        _path(d="M0 0" + "L1 1" * 20_000),
        {**STUDIO, "print": {"bleed_mm": -1, "safe_mm": 5, "from_factory": True}},
        {**STUDIO, "product": "custom_dieline", "sides": {}},
        {**STUDIO, "dieline": {"name": "x", "cut": PATH, "crease": ""}},
    ],
)
async def test_unsafe_or_inconsistent_documents_are_refused(client, actors, document):
    r = await client.post(
        url(actors),
        json={"name": "x", "document": document},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 422


async def test_a_factory_dieline_is_kept(client, actors):
    document = {
        "product": "custom_dieline",
        "size": {"length_mm": 500, "width_mm": 400, "height_mm": 10},
        "material": "white",
        "sides": {"sheet": {"layers": []}},
        "dieline": {"name": "box.svg", "cut": "M0 0L500 0L500 400Z", "crease": ""},
    }
    r = await client.post(
        url(actors),
        json={"name": "x", "document": document},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 201, r.text


async def test_versions_are_frozen_listed_and_restored(client, actors):
    design = (await _create(client, actors)).json()
    first = await _version(client, actors, design, label="قبل العيد")
    assert first.status_code == 201, first.text
    first = first.json()
    assert (first["number"], first["kind"], first["label"]) == (
        1,
        "manual",
        "قبل العيد",
    )
    again = (await _version(client, actors, design)).json()
    assert again["id"] == first["id"]  # nothing changed: no second copy

    changed = copy.deepcopy(DOCUMENT)
    changed["sides"]["front"]["background"] = "#ff0000"
    design = await _save(client, actors, design, changed)
    second = (await _version(client, actors, design)).json()
    assert second["number"] == 2 and second["sha256"] != first["sha256"]

    base = url(actors, design=design["id"])
    r = await client.get(f"{base}/versions", headers=actors.h("b_viewer"))
    assert [v["number"] for v in r.json()["items"]] == [2, 1]
    assert "document" not in r.json()["items"][0]
    r = await client.get(
        f"{url(actors)}/versions/{first['id']}", headers=actors.h("b_viewer")
    )
    assert r.json()["document"]["sides"]["front"]["background"] == "#0b3f8c"

    body = {"version": design["version"], "version_id": first["id"]}
    r = await client.post(f"{base}/restore", json=body, headers=actors.h("b_viewer"))
    assert r.status_code == 403
    r = await client.post(f"{base}/restore", json=body, headers=actors.h("b_member"))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "شنطة العيد"
    assert r.json()["document"]["sides"]["front"]["background"] == "#0b3f8c"
    r = await client.post(f"{base}/restore", json=body, headers=actors.h("b_member"))
    assert (r.status_code, r.json()["code"]) == (409, "version_mismatch")


async def test_a_version_is_only_made_from_the_save_it_names(client, actors):
    design = (await _create(client, actors)).json()
    await _save(client, actors, design)
    r = await _version(client, actors, design)
    assert (r.status_code, r.json()["code"]) == (409, "version_mismatch")


async def test_saves_keep_checkpoints_but_not_every_keystroke(client, actors):
    design = (await _create(client, actors)).json()
    for n in range(3):
        design = await _save(client, actors, design, name=f"n{n}")
    r = await client.get(
        f"{url(actors, design=design['id'])}/versions", headers=actors.h("b_owner")
    )
    assert [(v["kind"], v["name"]) for v in r.json()["items"]] == [
        ("auto", "شنطة العيد")
    ]


async def test_automatic_checkpoints_are_bounded(client, actors, monkeypatch):
    monkeypatch.setattr(service, "MAX_AUTO", 2)
    monkeypatch.setattr(service, "CHECKPOINT_AFTER", -service.CHECKPOINT_AFTER)
    design = (await _create(client, actors)).json()
    kept = (await _version(client, actors, design)).json()
    for n in range(5):
        design = await _save(client, actors, design, name=f"n{n}")
    r = await client.get(
        f"{url(actors, design=design['id'])}/versions", headers=actors.h("b_owner")
    )
    items = r.json()["items"]
    assert [v["kind"] for v in items] == ["auto", "auto", "manual"]
    assert items[-1]["id"] == kept["id"]


async def test_the_database_refuses_to_change_a_version(client, actors, db_session):
    design = (await _create(client, actors)).json()
    version = (await _version(client, actors, design)).json()
    with pytest.raises(DBAPIError, match="never changes"):
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE design_versions SET document='{}' WHERE id=:i"),
                {"i": version["id"]},
            )


async def _sent(client, actors, vocab, storage):
    """A design, its frozen version, and a draft RFQ that names both."""
    design = (await _create(client, actors)).json()
    version = (await _version(client, actors, design, kind="submitted")).json()
    file_id = (await upload(client, actors))["id"]
    body = rfq_body(
        vocab,
        attachments=[{"file_id": file_id, "item_position": None}],
        designs=[{"version_id": version["id"], "file_id": file_id}],
    )
    rfq = await create_rfq(client, actors, vocab, **body)
    return design, version, file_id, body, rfq


async def test_an_rfq_names_the_exact_version(
    client, actors, vocab, storage, db_session
):
    design, version, _, body, rfq = await _sent(client, actors, vocab, storage)
    ref = rfq["designs"][0]
    assert (ref["version_id"], ref["number"], ref["sha256"]) == (
        version["id"], 1, version["sha256"],
    )  # fmt: skip

    # A client that does not know the field keeps the link.
    path = f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}"
    old_client = {k: v for k, v in body.items() if k != "designs"}
    r = await client.put(
        path,
        json={**old_client, "version": rfq["version"]},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    assert [d["version_id"] for d in r.json()["designs"]] == [version["id"]]

    await publish_rfq(client, actors, r.json())

    # Editing and then deleting the design changes nothing that was sent.
    changed = copy.deepcopy(DOCUMENT)
    changed["sides"]["front"]["background"] = "#ff0000"
    design = await _save(client, actors, design, changed)
    r = await client.delete(
        url(actors, design=design["id"]), headers=actors.h("b_member")
    )
    assert r.status_code == 204, r.text
    r = await client.get(path, headers=actors.h("b_viewer"))
    assert r.json()["designs"] == [ref]
    r = await client.get(
        f"{url(actors)}/versions/{version['id']}", headers=actors.h("b_viewer")
    )
    assert r.status_code == 200
    assert r.json()["design_id"] is None
    assert r.json()["document"]["sides"]["front"]["background"] == "#0b3f8c"
    for sql in (
        "DELETE FROM rfq_designs WHERE rfq_id=:i",
        "UPDATE rfq_designs SET position=2 WHERE rfq_id=:i",
    ):
        with pytest.raises(DBAPIError, match="keeps its designs"):
            async with db_session.begin_nested():
                await db_session.execute(text(sql), {"i": rfq["id"]})


async def test_duplicating_or_deleting_a_draft_with_a_design(
    client, actors, vocab, storage
):
    _, version, _, _, rfq = await _sent(client, actors, vocab, storage)
    path = f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}"
    r = await client.post(
        f"{path}/duplicate",
        json={},
        headers={**actors.h("b_member"), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 201, r.text
    assert [d["version_id"] for d in r.json()["designs"]] == [version["id"]]
    r = await client.delete(
        path, params={"version": rfq["version"]}, headers=actors.h("b_member")
    )
    assert r.status_code == 204, r.text


async def test_the_design_file_must_be_attached(client, actors, vocab, storage):
    _, _, _, body, rfq = await _sent(client, actors, vocab, storage)
    path = f"/v1/organizations/{actors.orgs['b']}/rfqs/{rfq['id']}"
    r = await client.put(
        path,
        json={**body, "attachments": [], "version": rfq["version"]},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 422
    without = {**body, "attachments": []}
    del without["designs"]
    r = await client.put(
        path, json={**without, "version": rfq["version"]}, headers=actors.h("b_member")
    )
    assert (r.status_code, r.json()["designs"]) == (200, [])


async def test_another_organizations_version_is_unknown(client, actors, vocab, storage):
    _, version, _, _, _ = await _sent(client, actors, vocab, storage)
    base = f"/v1/organizations/{actors.orgs['c']}"
    h = actors.h("c_owner")
    r = await client.get(f"{base}/designs/versions/{version['id']}", headers=h)
    assert r.status_code == 404
    r = await client.post(
        f"{base}/designs",
        json={"name": "mine", "document": DOCUMENT},
        headers=h,
    )
    mine = r.json()
    r = await client.post(
        f"{base}/designs/{mine['id']}/restore",
        json={"version": 1, "version_id": version["id"]},
        headers=h,
    )
    assert r.status_code == 404
    for org, who in (("f", "f_owner"), ("b", "f_owner"), ("b", "c_owner")):
        for tail in ("designs/stats", "brand-kit", f"designs/versions/{version['id']}"):
            r = await client.get(
                f"/v1/organizations/{actors.orgs[org]}/{tail}", headers=actors.h(who)
            )
            assert r.status_code == 404, (org, who, tail)


async def test_files_in_a_design_or_brand_kit_cannot_be_deleted(
    client, actors, storage
):
    in_design, in_kit, free = [(await upload(client, actors))["id"] for _ in range(3)]
    document = copy.deepcopy(DOCUMENT)
    document["sides"]["front"]["layers"][2]["file_id"] = in_design
    r = await client.post(
        url(actors),
        json={"name": "x", "document": document},
        headers=actors.h("b_member"),
    )
    kit = {"logos": [{"name": "logo", "file_id": in_kit}]}
    r = await client.put(
        f"/v1/organizations/{actors.orgs['b']}/brand-kit",
        json={"version": 0, "kit": kit},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200, r.text
    files = f"/v1/organizations/{actors.orgs['b']}/files"
    for file_id, status in ((in_design, 409), (in_kit, 409), (free, 204)):
        r = await client.delete(f"{files}/{file_id}", headers=actors.h("b_owner"))
        assert r.status_code == status, r.text


async def test_brand_kit(client, actors):
    path = f"/v1/organizations/{actors.orgs['b']}/brand-kit"
    r = await client.get(path, headers=actors.h("b_viewer"))
    assert r.json()["version"] == 0
    kit = {"colors": [{"name": "الأساسي", "color": "#0b2545"}], "heading_font": "cairo"}
    body = {"version": 0, "kit": kit}
    assert (
        await client.put(path, json=body, headers=actors.h("b_viewer"))
    ).status_code == 403
    r = await client.put(path, json=body, headers=actors.h("b_member"))
    assert r.json()["version"] == 1
    r = await client.put(path, json=body, headers=actors.h("b_owner"))
    assert (r.status_code, r.json()["code"]) == (409, "version_mismatch")
    r = await client.put(path, json={**body, "version": 1}, headers=actors.h("b_owner"))
    assert r.json()["version"] == 2
    assert r.json()["kit"]["colors"][0]["color"] == "#0b2545"


async def test_templates_are_listed_apart(client, actors):
    await _create(client, actors)
    r = await client.post(
        url(actors),
        json={"name": "قالب", "document": DOCUMENT, "kind": "template"},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 201, r.text
    for query, names in (("", ["شنطة العيد"]), ("?kind=template", ["قالب"])):
        r = await client.get(url(actors) + query, headers=actors.h("b_viewer"))
        assert [d["name"] for d in r.json()["items"]] == names


async def test_statistics_count_only_what_was_sent(client, actors, vocab, storage):
    *_, rfq = await _sent(client, actors, vocab, storage)
    path = f"{url(actors)}/stats"
    r = await client.get(path, headers=actors.h("b_viewer"))
    assert r.status_code == 200, r.text
    assert (r.json()["designs"], r.json()["sent"]) == (1, 0)
    assert r.json()["products"] == {"paper_bag": 1}
    await publish_rfq(client, actors, rfq)
    stats = (await client.get(path, headers=actors.h("b_viewer"))).json()
    assert (stats["sent"], stats["rfqs_with_design"], stats["offers_on_designs"]) == (
        1,
        1,
        0,
    )


async def test_an_invited_factory_sees_the_version_but_not_the_design(
    client, actors, vocab, storage, db_session
):
    design, version, file_id, _, rfq = await _sent(client, actors, vocab, storage)
    await make_factory(db_session, actors.orgs["f"], vocab)
    invitation = (await invite(client, actors, await publish_rfq(client, actors, rfq)))[
        0
    ]
    base = f"/v1/organizations/{actors.orgs['f']}/rfq-invitations/{invitation['id']}"
    r = await client.get(base, headers=actors.h("f_member"))
    assert r.status_code == 200, r.text
    seen = r.json()["rfq"]["designs"]
    assert [(d["name"], d["number"], d["file_id"]) for d in seen] == [
        (design["name"], 1, file_id)
    ]
    assert "document" not in seen[0] and "design_id" not in seen[0]
    r = await client.get(
        f"{base}/attachments/{file_id}/content", headers=actors.h("f_member")
    )
    assert r.status_code == 200
    for org in ("b", "f"):
        r = await client.get(
            f"/v1/organizations/{actors.orgs[org]}/designs/versions/{version['id']}",
            headers=actors.h("f_member"),
        )
        assert r.status_code == 404
