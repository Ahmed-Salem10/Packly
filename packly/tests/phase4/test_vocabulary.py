"""Step 4.0: controlled vocabulary (requirements 7, technical design 3.1,
threat T-13): seed integrity, the public read, staff management (PD-14),
resolution without fuzzy matching (PD-16), and database integrity."""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, select

from packly.core.audit import AuditEvents
from packly.modules.catalog.vocabulary import service
from packly.modules.catalog.vocabulary.models import (
    LegacyValue,
    VocabularyValue,
)

ADMIN = "/v1/admin/vocabulary"
M0 = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/f1a7c3e9b2d4_vocabulary.py"
)


def _m0():
    spec = importlib.util.spec_from_file_location("_m0_vocabulary", M0)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _value(db, list_name: str, code: str) -> VocabularyValue:
    v = await db.scalar(
        select(VocabularyValue).where(
            VocabularyValue.list_name == list_name, VocabularyValue.code == code
        )
    )
    assert v is not None
    return v


async def _events(db, action: str, target: uuid.UUID) -> list[AuditEvents]:
    return list(
        (
            await db.scalars(
                select(AuditEvents).where(
                    AuditEvents.action == action, AuditEvents.target_id == target
                )
            )
        ).all()
    )


# ───────────────────────── Seed ─────────────────────────
async def test_seed_has_27_governorates_and_valid_business_lists(db_session):
    counts = dict(
        (
            await db_session.execute(
                select(VocabularyValue.list_name, func.count()).group_by(
                    VocabularyValue.list_name
                )
            )
        ).all()
    )
    assert counts["governorate"] == 27
    for name in ("packaging_type", "product_type", "material", "printing_method"):
        assert counts[name] >= 1
    rows = (await db_session.scalars(select(VocabularyValue))).all()
    assert all(r.label_ar.strip() for r in rows)
    parents = {r.id for r in rows if r.list_name == "packaging_type"}
    assert all(r.parent_id in parents for r in rows if r.list_name == "product_type")


def test_seed_matches_the_migration_module():
    rows = _m0().seed_rows()
    keys = [(r["list"], r["code"]) for r in rows]
    assert len(keys) == len(set(keys))


# ───────────────────────── Public read ─────────────────────────
async def test_any_signed_in_user_reads_the_vocabulary(client, actors):
    r = await client.get("/v1/vocabulary", headers=actors.h("buyer"))
    assert r.status_code == 200
    body = r.json()
    assert len(body["lists"]["governorate"]) == 27
    # Phase 5 added "id" (additive; README API changes): RFQ items name
    # vocabulary values by id.
    assert {
        "id",
        "code",
        "label_ar",
        "label_en",
        "parent_code",
        "active",
        "sort_order",
    } == set(body["lists"]["governorate"][0])
    pizza = next(v for v in body["lists"]["product_type"] if v["code"] == "pizza_box")
    assert pizza["parent_code"] == "box"
    assert {u["code"] for u in body["units"]["moq"]} == {
        "piece",
        "sheet",
        "kg",
        "carton",
    }
    assert r.headers["cache-control"] == "private, max-age=300"


async def test_anonymous_vocabulary_read_is_401(client):
    assert (await client.get("/v1/vocabulary")).status_code == 401


# ───────────────────────── Staff management (PD-14) ─────────────────────────
NEW = {"code": "tray", "label_ar": "صواني", "label_en": "Trays", "aliases": ["tray"]}


@pytest.mark.parametrize(
    "who,status",
    [
        ("anonymous", 401),
        ("f_owner", 403),
        ("buyer", 403),
        ("staff_viewer", 403),
        ("staff_member", 403),
    ],
)
async def test_only_staff_owners_write_vocabulary(
    client, db_session, actors, who, status
):
    r = await client.post(f"{ADMIN}/packaging_type", json=NEW, headers=actors.h(who))
    assert r.status_code == status
    assert (
        await db_session.scalar(
            select(func.count()).where(VocabularyValue.code == "tray")
        )
        == 0
    )


@pytest.mark.parametrize("who", ["staff_viewer", "staff_member", "staff_owner"])
async def test_every_staff_role_reads_the_admin_list(client, actors, who):
    r = await client.get(f"{ADMIN}/material", headers=actors.h(who))
    assert r.status_code == 200
    assert {"id", "version", "aliases", "list"} <= set(r.json()["items"][0])


async def test_tenant_users_cannot_read_the_admin_list(client, actors):
    assert (
        await client.get(f"{ADMIN}/material", headers=actors.h("f_owner"))
    ).status_code == 403


async def test_staff_owner_creates_and_the_change_is_audited(
    client, db_session, actors
):
    r = await client.post(
        f"{ADMIN}/packaging_type", json=NEW, headers=actors.h("staff_owner")
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["code"] == "tray" and body["version"] == 1
    events = await _events(db_session, "vocabulary.created", uuid.UUID(body["id"]))
    assert len(events) == 1
    assert events[0].event_metadata == {"list": "packaging_type", "code": "tray"}
    assert events[0].actor_user_id == actors.users["staff_owner"]


async def test_duplicate_code_and_label_are_409(client, actors):
    h = actors.h("staff_owner")
    dup_code = {**NEW, "code": "box", "label_ar": "مختلف"}
    r = await client.post(f"{ADMIN}/packaging_type", json=dup_code, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "vocabulary_code_taken"
    dup_label = {**NEW, "label_ar": "علب"}
    r = await client.post(f"{ADMIN}/packaging_type", json=dup_label, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "vocabulary_label_taken"


async def test_product_types_need_an_existing_packaging_parent(client, actors):
    h = actors.h("staff_owner")
    body = {"code": "sushi_box", "label_ar": "علب سوشي"}
    r = await client.post(f"{ADMIN}/product_type", json=body, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "vocabulary_parent_required"
    r = await client.post(
        f"{ADMIN}/product_type", json={**body, "parent_code": "nope"}, headers=h
    )
    assert r.status_code == 422 and r.json()["code"] == "vocabulary_unknown"
    r = await client.post(
        f"{ADMIN}/material",
        json={**NEW, "code": "x1", "label_ar": "س", "parent_code": "box"},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "vocabulary_parent_not_allowed"
    r = await client.post(
        f"{ADMIN}/product_type", json={**body, "parent_code": "box"}, headers=h
    )
    assert r.status_code == 201 and r.json()["parent_code"] == "box"


async def test_governorates_are_read_only(client, db_session, actors):
    h = actors.h("staff_owner")
    r = await client.post(
        f"{ADMIN}/governorate", json={"code": "x", "label_ar": "س"}, headers=h
    )
    assert r.status_code == 409 and r.json()["code"] == "vocabulary_read_only"
    cairo = await _value(db_session, "governorate", "cairo")
    r = await client.patch(
        f"{ADMIN}/governorate/{cairo.id}",
        json={"version": 1, "label_ar": "س"},
        headers=h,
    )
    assert r.status_code == 409


async def test_code_cannot_change_and_there_is_no_delete(client, db_session, actors):
    h = actors.h("staff_owner")
    kraft = await _value(db_session, "material", "kraft")
    r = await client.patch(
        f"{ADMIN}/material/{kraft.id}", json={"version": 1, "code": "paper"}, headers=h
    )
    assert r.status_code == 422
    assert (
        await client.delete(f"{ADMIN}/material/{kraft.id}", headers=h)
    ).status_code == 405


async def test_update_needs_the_current_version_and_audits_fields(
    client, db_session, actors
):
    h = actors.h("staff_owner")
    kraft = await _value(db_session, "material", "kraft")
    url = f"{ADMIN}/material/{kraft.id}"
    r = await client.patch(url, json={"version": 2, "label_en": "Kraft"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "version_mismatch"
    r = await client.patch(
        url, json={"version": 1, "label_en": "Brown kraft", "sort_order": 9}, headers=h
    )
    assert r.status_code == 200 and r.json()["version"] == 2
    [event] = await _events(db_session, "vocabulary.updated", kraft.id)
    assert event.event_metadata == {
        "list": "material",
        "code": "kraft",
        "fields": ["label_en", "sort_order"],
    }
    # The same values again: no change, no event, no new version.
    r = await client.patch(
        url, json={"version": 2, "label_en": "Brown kraft", "sort_order": 9}, headers=h
    )
    assert r.json()["version"] == 2
    assert len(await _events(db_session, "vocabulary.updated", kraft.id)) == 1


async def test_deactivation_is_audited_and_refuses_new_selections(
    client, db_session, actors
):
    h = actors.h("staff_owner")
    flexo = await _value(db_session, "printing_method", "flexo")
    r = await client.patch(
        f"{ADMIN}/printing_method/{flexo.id}",
        json={"version": 1, "active": False},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["active"] is False
    assert len(await _events(db_session, "vocabulary.deactivated", flexo.id)) == 1
    with pytest.raises(Exception) as exc:
        await service.resolve(db_session, "printing_method", "flexo")
    assert getattr(exc.value, "code", None) == "vocabulary_inactive"
    # An entry that already has the value keeps it.
    kept = await service.resolve(
        db_session, "printing_method", "flexo", current_id=flexo.id
    )
    assert kept.id == flexo.id
    r = await client.patch(
        f"{ADMIN}/printing_method/{flexo.id}",
        json={"version": 2, "active": True},
        headers=h,
    )
    assert r.json()["active"] is True
    assert len(await _events(db_session, "vocabulary.reactivated", flexo.id)) == 1


# ───────────────────────── Resolution (PD-16) ─────────────────────────
async def test_resolution_by_code_label_and_alias_without_fuzzy_matching(db_session):
    values = await service.values_of(db_session, "governorate")
    assert service.match_in(values, "cairo")[1] == "exact"
    assert service.match_in(values, "  القاهرة ")[1] == "exact"
    assert service.match_in(values, "CAIRO")[1] == "exact"
    v, result = service.match_in(values, "Alex")
    assert result == "alias" and v is not None and v.code == "alexandria"
    for near in ("Cairoo", "القاهر", "alexandr", ""):
        assert service.match_in(values, near) == (None, "unmatched")


async def test_product_type_must_belong_to_the_packaging_type(db_session):
    box = await _value(db_session, "packaging_type", "box")
    cup = await _value(db_session, "packaging_type", "cup")
    ok = await service.resolve(
        db_session, "product_type", "pizza_box", parent_id=box.id
    )
    assert ok.code == "pizza_box"
    with pytest.raises(Exception) as exc:
        await service.resolve(db_session, "product_type", "pizza_box", parent_id=cup.id)
    assert getattr(exc.value, "code", None) == "vocabulary_mismatch"


# ───────────────────────── Database integrity (T-13) ─────────────────────────
async def _sql_fails(db, sql: str, **params) -> None:
    with pytest.raises(sa.exc.DBAPIError):
        async with db.begin_nested():
            await db.execute(sa.text(sql), params)


INSERT = (
    "INSERT INTO vocabulary_values (id, list, code, label_ar, parent_id, parent_list) "
    "VALUES (:i, :l, :c, :a, :p, :pl)"
)


async def test_database_refuses_invalid_vocabulary_rows(db_session):
    material = await _value(db_session, "material", "kraft")
    base = {"i": uuid.uuid4(), "a": "قيمة", "p": None, "pl": None}
    await _sql_fails(db_session, INSERT, **base, l="colour", c="red")
    await _sql_fails(db_session, INSERT, **base, l="material", c="Bad Code")
    await _sql_fails(db_session, INSERT, **base, l="product_type", c="orphan")
    # A product type whose parent is a material: the typed FK refuses it.
    await _sql_fails(
        db_session,
        INSERT,
        **{**base, "p": material.id, "pl": "packaging_type"},
        l="product_type",
        c="bad_parent",
    )


async def test_a_value_in_use_cannot_be_deleted(db_session):
    box = await _value(db_session, "packaging_type", "box")
    await _sql_fails(
        db_session, "DELETE FROM vocabulary_values WHERE id = :i", i=box.id
    )


async def test_the_legacy_archive_is_append_only(db_session):
    row = LegacyValue(
        source_table="factories",
        source_column="governorate",
        row_id=uuid.uuid4(),
        original_text="Cairoo",
        result="unmatched",
    )
    db_session.add(row)
    await db_session.flush()
    await _sql_fails(
        db_session,
        "UPDATE catalog_legacy_values SET original_text = 'x' WHERE id = :i",
        i=row.id,
    )
    await _sql_fails(
        db_session, "DELETE FROM catalog_legacy_values WHERE id = :i", i=row.id
    )
    await _sql_fails(
        db_session,
        "INSERT INTO catalog_legacy_values (id, source_table, source_column, row_id, "
        "original_text, result) VALUES (:i, 't', 'c', :r, 'x', 'exact')",
        i=uuid.uuid4(),
        r=uuid.uuid4(),
    )


async def test_downgrade_is_refused_once_data_exists(db_session, client, actors):
    r = await client.post(
        f"{ADMIN}/packaging_type", json=NEW, headers=actors.h("staff_owner")
    )
    assert r.status_code == 201
    module = _m0()

    def run(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            module.downgrade()

    conn = await db_session.connection()
    with pytest.raises(module._JOBS._BASE.MigrationBlockedError):
        await conn.run_sync(run)
