"""Phase 4, Step 4.2: capabilities with coded values (R-CAP) and the overview.

Covers tenant isolation (T-1: another org's capability is the same 404),
roles, strict input, optimistic versions, the vocabulary rules (unknown,
inactive, mismatch), units and lead-time normalisation, the per-factory
limit (PD-15), audit in the same transaction, the staff compatibility
fields (PD-16), the legacy mapping of capability values, and the overview.
"""

import uuid

import pytest
from sqlalchemy import func, select

from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.modules.catalog.models import Capability, CapabilityValue
from packly.modules.catalog.vocabulary.models import LegacyValue, VocabularyValue


def base(actors, org="f") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/factory"


def phone() -> str:
    return f"010{uuid.uuid4().int % 10**8:08d}"


def cap_body(**overrides) -> dict:
    data = {
        "packaging_type": "box",
        "product_type": "pizza_box",
        "summary": "Printed pizza boxes",
        "moq": 1000,
        "moq_unit": "piece",
        "lead_time": 2,
        "lead_time_unit": "week",
        "materials": ["corrugated", "kraft"],
        "printing_methods": ["flexo"],
        "finishes": [],
        "size_min_mm": 200,
        "size_max_mm": 450,
    }
    data.update(overrides)
    return data


def idem(actors, who: str) -> dict[str, str]:
    return actors.h(who) | {"Idempotency-Key": uuid.uuid4().hex}


async def profile(client, actors, org="f", who="f_owner") -> dict:
    r = await client.put(
        base(actors, org),
        json={
            "name": f"Nile Pack {uuid.uuid4().hex[:6]}",
            "governorate": "cairo",
            "wa_phone": phone(),
            "kind": "factory",
            "coverage": ["giza"],
        },
        headers=actors.h(who),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def add(client, actors, org="f", who="f_owner", **overrides) -> dict:
    r = await client.post(
        f"{base(actors, org)}/capabilities",
        json=cap_body(**overrides),
        headers=idem(actors, who),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def events(db, action: str, target_id) -> list[AuditEvents]:
    return list(
        (
            await db.scalars(
                select(AuditEvents).where(
                    AuditEvents.action == action,
                    AuditEvents.target_id == uuid.UUID(str(target_id)),
                )
            )
        ).all()
    )


# ───────────────────────── CRUD and isolation ─────────────────────────


async def test_create_returns_codes_labels_and_normalised_lead_time(
    client, db_session, actors
):
    await profile(client, actors)
    created = await add(client, actors)

    assert created["packaging_type"]["code"] == "box"
    assert created["product_type"]["code"] == "pizza_box"
    assert created["packaging_type"]["label_ar"]
    assert [v["code"] for v in created["materials"]] == ["kraft", "corrugated"]
    assert [v["code"] for v in created["printing_methods"]] == ["flexo"]
    assert (created["lead_time"], created["lead_time_unit"]) == (2, "week")
    assert created["lead_days"] == 14
    assert created["version"] == 1 and created["needs_mapping"] is False
    assert "embedding" not in created and "factory_id" not in created
    [event] = await events(db_session, "capability.created", created["id"])
    assert event.event_metadata == {"source": "factory"}
    assert event.organization_id == actors.orgs["f"]


async def test_list_is_scoped_to_the_org(client, actors):
    await profile(client, actors)
    await profile(client, actors, org="g", who="g_owner")
    mine = await add(client, actors)
    await add(client, actors, org="g", who="g_owner")

    r = await client.get(f"{base(actors)}/capabilities", headers=actors.h("f_viewer"))
    assert r.status_code == 200
    assert [c["id"] for c in r.json()["items"]] == [mine["id"]]


async def test_capability_of_another_org_is_404(client, db_session, actors):
    await profile(client, actors)
    await profile(client, actors, org="g", who="g_owner")
    theirs = await add(client, actors, org="g", who="g_owner")
    url = f"{base(actors)}/capabilities/{theirs['id']}"

    patch = await client.patch(
        url, json={"version": 1, "moq": 5}, headers=actors.h("f_owner")
    )
    delete = await client.delete(
        url, params={"version": 1}, headers=actors.h("f_owner")
    )

    assert patch.status_code == 404 and delete.status_code == 404
    row = await db_session.get(Capability, uuid.UUID(theirs["id"]))
    await db_session.refresh(row)
    assert row.moq == 1000


@pytest.mark.parametrize("who", ["g_owner", "buyer", "nobody", "staff_owner"])
async def test_non_members_get_the_same_404(client, actors, who):
    await profile(client, actors)
    cap = await add(client, actors)
    for method, url, kwargs in (
        ("GET", f"{base(actors)}/capabilities", {}),
        ("GET", f"{base(actors)}/overview", {}),
        ("POST", f"{base(actors)}/capabilities", {"json": cap_body()}),
        (
            "PATCH",
            f"{base(actors)}/capabilities/{cap['id']}",
            {"json": {"version": 1, "moq": 2}},
        ),
        (
            "DELETE",
            f"{base(actors)}/capabilities/{cap['id']}",
            {"params": {"version": 1}},
        ),
    ):
        r = await client.request(method, url, headers=idem(actors, who), **kwargs)
        assert r.status_code == 404, (method, url, r.text)


async def test_buyer_org_routes_are_404(client, actors):
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/factory/overview",
        headers=actors.h("buyer"),
    )
    assert r.status_code == 404


async def test_viewer_reads_but_cannot_write(client, actors):
    await profile(client, actors)
    cap = await add(client, actors)
    post = await client.post(
        f"{base(actors)}/capabilities",
        json=cap_body(),
        headers=idem(actors, "f_viewer"),
    )
    patch = await client.patch(
        f"{base(actors)}/capabilities/{cap['id']}",
        json={"version": 1, "moq": 2},
        headers=actors.h("f_viewer"),
    )
    assert post.status_code == 403 and patch.status_code == 403


async def test_member_writes_and_missing_profile_is_404(client, actors):
    r = await client.post(
        f"{base(actors)}/capabilities",
        json=cap_body(),
        headers=idem(actors, "f_member"),
    )
    assert r.status_code == 404 and r.json()["code"] == "factory_profile_missing"
    await profile(client, actors)
    assert (await add(client, actors, who="f_member"))["version"] == 1


async def test_update_needs_the_current_version_and_audits_fields(
    client, db_session, actors
):
    await profile(client, actors)
    cap = await add(client, actors)
    url = f"{base(actors)}/capabilities/{cap['id']}"

    ok = await client.patch(
        url,
        json={"version": 1, "moq": 500, "materials": ["kraft"]},
        headers=actors.h("f_member"),
    )
    stale = await client.patch(
        url, json={"version": 1, "moq": 7}, headers=actors.h("f_member")
    )
    same = await client.patch(
        url, json={"version": 2, "moq": 500}, headers=actors.h("f_member")
    )

    assert ok.status_code == 200, ok.text
    assert ok.json()["version"] == 2 and ok.json()["moq"] == 500
    assert stale.status_code == 409 and stale.json()["code"] == "version_mismatch"
    assert same.status_code == 200 and same.json()["version"] == 2  # no change
    [event] = await events(db_session, "capability.updated", cap["id"])
    assert event.event_metadata == {"source": "factory", "fields": ["materials", "moq"]}


async def test_delete_needs_the_version_and_is_audited(client, db_session, actors):
    await profile(client, actors)
    cap = await add(client, actors)
    url = f"{base(actors)}/capabilities/{cap['id']}"

    stale = await client.delete(url, params={"version": 9}, headers=actors.h("f_owner"))
    ok = await client.delete(url, params={"version": 1}, headers=actors.h("f_owner"))

    assert stale.status_code == 409 and ok.status_code == 204
    assert await db_session.get(Capability, uuid.UUID(cap["id"])) is None
    joins = await db_session.scalar(
        select(func.count())
        .select_from(CapabilityValue)
        .where(CapabilityValue.capability_id == uuid.UUID(cap["id"]))
    )
    assert joins == 0
    assert len(await events(db_session, "capability.deleted", cap["id"])) == 1


async def test_create_is_idempotent(client, db_session, actors):
    await profile(client, actors)
    headers = idem(actors, "f_owner")
    first = await client.post(
        f"{base(actors)}/capabilities", json=cap_body(), headers=headers
    )
    again = await client.post(
        f"{base(actors)}/capabilities", json=cap_body(), headers=headers
    )
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert first.json()["id"] == again.json()["id"]


# ───────────────────────── validation ─────────────────────────


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"packaging_type": "spaceship"}, "vocabulary_unknown"),
        ({"materials": ["kraft", "unobtainium"]}, "vocabulary_unknown"),
        ({"materials": ["flexo"]}, "vocabulary_unknown"),  # wrong list
        ({"packaging_type": "bag"}, "vocabulary_mismatch"),  # pizza_box is a box
        ({"size_min_mm": 500, "size_max_mm": 100}, "invalid_size_range"),
        ({"lead_time": 600, "lead_time_unit": "week"}, "invalid_lead_time"),
        ({"moq": 0}, "validation_error"),
        ({"moq_unit": "barrel"}, "validation_error"),
        ({"active": True}, "validation_error"),  # staff-only / unknown field
        ({"embedding": [0.1]}, "validation_error"),
        ({"summary": "bad\x00text"}, "validation_error"),
    ],
)
async def test_invalid_input_is_refused_and_writes_nothing(
    client, db_session, actors, overrides, code
):
    await profile(client, actors)
    r = await client.post(
        f"{base(actors)}/capabilities",
        json=cap_body(**overrides),
        headers=idem(actors, "f_owner"),
    )
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code
    count = await db_session.scalar(select(func.count()).select_from(Capability))
    assert count == 0 or not await db_session.scalar(
        select(Capability.id).where(Capability.summary == "Printed pizza boxes")
    )


async def test_inactive_value_is_refused_for_new_use_but_kept(
    client, db_session, actors
):
    await profile(client, actors)
    cap = await add(client, actors)
    kraft = await db_session.scalar(
        select(VocabularyValue).where(
            VocabularyValue.list_name == "material", VocabularyValue.code == "kraft"
        )
    )
    kraft.active = False
    await db_session.commit()

    new = await client.post(
        f"{base(actors)}/capabilities",
        json=cap_body(),
        headers=idem(actors, "f_owner"),
    )
    kept = await client.patch(
        f"{base(actors)}/capabilities/{cap['id']}",
        json={"version": 1, "moq": 42},
        headers=actors.h("f_owner"),
    )
    overview = await client.get(
        f"{base(actors)}/overview", headers=actors.h("f_viewer")
    )

    assert new.status_code == 422 and new.json()["code"] == "vocabulary_inactive"
    assert kept.status_code == 200, kept.text
    kraft_ref = [m for m in kept.json()["materials"] if m["code"] == "kraft"]
    assert kraft_ref and kraft_ref[0]["active"] is False
    body = overview.json()
    assert body["capabilities"]["inactive_value_entries"] == [cap["id"]]
    assert "replace_inactive_values" in body["actions"]


async def test_limit_is_enforced(client, actors, monkeypatch):
    await profile(client, actors)
    monkeypatch.setattr(get_settings(), "factory_max_capabilities", 2)
    await add(client, actors)
    await add(client, actors)
    r = await client.post(
        f"{base(actors)}/capabilities",
        json=cap_body(),
        headers=idem(actors, "f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "capability_limit_reached"


async def test_packaging_change_rechecks_the_product_type(client, actors):
    await profile(client, actors)
    cap = await add(client, actors)
    url = f"{base(actors)}/capabilities/{cap['id']}"
    mismatch = await client.patch(
        url, json={"version": 1, "packaging_type": "bag"}, headers=actors.h("f_owner")
    )
    ok = await client.patch(
        url,
        json={"version": 1, "packaging_type": "bag", "product_type": None},
        headers=actors.h("f_owner"),
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["code"] == "vocabulary_mismatch"
    assert ok.status_code == 200, ok.text
    assert ok.json()["packaging_type"]["code"] == "bag"
    assert ok.json()["product_type"] is None


# ───────────────────────── staff compatibility (PD-16) ─────────────────────────


async def test_staff_routes_accept_codes_or_legacy_text_and_return_codes(
    client, db_session, actors
):
    created = await profile(client, actors)
    r = await client.post(
        f"/v1/admin/factories/{created['id']}/capabilities",
        json={
            "product_type": "علب بيتزا",  # the Arabic label of a product type
            "summary": "s",
            "moq": 5,
            "lead_days": 3,
            "materials": ["Kraft paper", "PE"],
            "printing": ["silk screen"],  # an alias
        },
        headers=idem(actors, "staff_member"),
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["product_type"] == "pizza_box" and data["packaging_type"] == "box"
    assert data["product_type_label_ar"] == "علب بيتزا"
    assert sorted(data["materials"]) == ["kraft", "pe"]
    assert data["printing"] == ["screen"]
    assert data["printing_label_ar"] == ["سلك سكرين"]

    unknown = await client.patch(
        f"/v1/admin/capabilities/{data['id']}",
        json={"materials": ["cardboard-ish"]},
        headers=actors.h("staff_member"),
    )
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "vocabulary_unknown"


async def test_factory_and_staff_writes_share_the_rules(client, actors):
    created = await profile(client, actors)
    cap = await add(client, actors)
    r = await client.patch(
        f"/v1/admin/capabilities/{cap['id']}",
        json={"lead_days": 10},
        headers=actors.h("staff_member"),
    )
    assert r.status_code == 200, r.text
    # 10 days is not a whole number of weeks: the unit falls back to days.
    assert (r.json()["lead_days"], r.json()["lead_time_unit"]) == (10, "day")
    detail = await client.get(
        f"/v1/admin/factories/{created['id']}", headers=actors.h("staff_viewer")
    )
    [listed] = detail.json()["capabilities"]
    assert listed["version"] == 2


async def test_staff_member_of_the_org_has_a_conflict_of_interest(
    client, db_session, actors
):
    from packly.modules.identity.models import Memberships, MembershipType

    await profile(client, actors)
    cap = await add(client, actors)
    db_session.add(
        Memberships(
            user_id=actors.users["staff_member"],
            organization_id=actors.orgs["f"],
            role=MembershipType.viewer,
        )
    )
    await db_session.commit()
    r = await client.patch(
        f"/v1/admin/capabilities/{cap['id']}",
        json={"moq": 3},
        headers=actors.h("staff_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "conflict_of_interest"


# ───────────────────────── legacy mapping ─────────────────────────


async def _legacy_capability(db_session, actors, factory_id) -> Capability:
    """A capability as M2 leaves an unmatched legacy row."""
    cap = Capability(
        factory_id=uuid.UUID(factory_id),
        summary="legacy",
        moq=10,
        lead_days=5,
        needs_mapping=True,
    )
    db_session.add(cap)
    await db_session.flush()
    for column, original in (("product_type", "Cartonage"), ("materials", "Krafty")):
        db_session.add(
            LegacyValue(
                source_table="capabilities",
                source_column=column,
                row_id=cap.id,
                original_text=original,
                result="unmatched",
            )
        )
    await db_session.commit()
    return cap


async def test_staff_mapping_resolves_legacy_values_and_clears_the_flag(
    client, db_session, actors
):
    created = await profile(client, actors)
    cap = await _legacy_capability(db_session, actors, created["id"])
    cap_id = cap.id
    report = await client.get(
        "/v1/admin/vocabulary/unmapped", headers=actors.h("staff_viewer")
    )
    rows = {
        r["source_column"]: r
        for r in report.json()["items"]
        if r["row_id"] == str(cap_id)
    }
    assert set(rows) == {"product_type", "materials"}

    ids = {
        (v.list_name, v.code): v.id
        for v in (await db_session.scalars(select(VocabularyValue))).all()
    }
    first = await client.post(
        f"/v1/admin/vocabulary/unmapped/{rows['product_type']['id']}/map",
        json={"value_id": str(ids[("packaging_type", "box")])},
        headers=actors.h("staff_owner"),
    )
    assert first.status_code == 204, first.text
    row = await db_session.get(Capability, cap_id)
    await db_session.refresh(row)
    assert row.packaging_type_id == ids[("packaging_type", "box")]
    assert row.needs_mapping is True  # the material is still unmapped

    second = await client.post(
        f"/v1/admin/vocabulary/unmapped/{rows['materials']['id']}/map",
        json={"value_id": str(ids[("material", "kraft")])},
        headers=actors.h("staff_owner"),
    )
    assert second.status_code == 204, second.text
    await db_session.refresh(row)
    assert row.needs_mapping is False
    assert [v.code for v in row.values_in("material")] == ["kraft"]
    assert len(await events(db_session, "capability.updated", cap_id)) == 2

    wrong_list = await client.post(
        f"/v1/admin/vocabulary/unmapped/{rows['materials']['id']}/map",
        json={"value_id": str(ids[("printing_method", "flexo")])},
        headers=actors.h("staff_owner"),
    )
    assert wrong_list.status_code in (404, 409, 422)


# ───────────────────────── overview ─────────────────────────


async def test_overview_before_and_after_setup(client, actors):
    empty = await client.get(f"{base(actors)}/overview", headers=actors.h("f_viewer"))
    assert empty.status_code == 200
    body = empty.json()
    assert body["profile_exists"] is False and body["ready_to_submit"] is False
    assert body["required_done"] == 0
    assert "complete_basics" in body["actions"]

    await profile(client, actors)
    await add(client, actors)
    await add(client, actors, moq=50, moq_unit="kg", lead_time=3, lead_time_unit="day")
    full = (
        await client.get(f"{base(actors)}/overview", headers=actors.h("f_viewer"))
    ).json()
    items = {i["item"]: i for i in full["completeness"]}
    assert items["basics"]["done"] and items["capability"]["done"]
    assert items["coverage"]["done"]
    assert full["capabilities"]["count"] == 2
    assert [p["code"] for p in full["capabilities"]["packaging_types"]] == ["box"]
    assert full["capabilities"]["moq_ranges"] == [
        {"unit": "kg", "min": 50, "max": 50},
        {"unit": "piece", "min": 1000, "max": 1000},
    ]
    assert (
        full["capabilities"]["lead_days_min"],
        full["capabilities"]["lead_days_max"],
    ) == (
        3,
        14,
    )


async def test_overview_never_counts_another_orgs_data(client, actors):
    await profile(client, actors)
    await profile(client, actors, org="g", who="g_owner")
    await add(client, actors, org="g", who="g_owner")
    mine = (
        await client.get(f"{base(actors)}/overview", headers=actors.h("f_owner"))
    ).json()
    assert mine["capabilities"]["count"] == 0
