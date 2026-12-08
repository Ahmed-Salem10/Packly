"""Phase 4, Step 4.1: factory self-service profile and staff catalog security.

Covers R-PROF, R-ISO and the staff catalog rules S1–S8 (requirements 8.7):
tenant isolation (404 for every non-member and for non-factory orgs), role
checks, strict input, optimistic versions, the vocabulary rules, audit in
the same transaction, the phone conflict, and the staff conflict-of-interest
(PD-25) and link checks.
"""

import uuid

import pytest
from sqlalchemy import func, select

from packly.core import audit
from packly.core.audit import AuditEvents
from packly.modules.catalog.models import Factory, FactoryValue
from packly.modules.identity.models import Memberships, MembershipType


def path(actors, org="f") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/factory"


def phone() -> str:
    return f"010{uuid.uuid4().int % 10**8:08d}"


def body(**overrides) -> dict:
    data = {
        "name": "Nile Pack",
        "governorate": "cairo",
        "wa_phone": phone(),
        "kind": "factory",
        "city": "Nasr City",
        "coverage": ["giza", "alexandria"],
        "services": ["custom_printing"],
    }
    data.update(overrides)
    return data


async def events(db, action: str, target_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(
            AuditEvents.action == action,
            AuditEvents.target_id == uuid.UUID(str(target_id)),
        )
    )


async def create(client, actors, who="f_owner", org="f", **overrides):
    r = await client.put(
        path(actors, org), json=body(**overrides), headers=actors.h(who)
    )
    assert r.status_code == 200, r.text
    return r.json()


# ───────────────────────── isolation and roles ─────────────────────────


async def test_missing_profile_is_404_for_members(client, actors):
    r = await client.get(path(actors), headers=actors.h("f_viewer"))
    assert r.status_code == 404
    assert r.json()["code"] == "factory_profile_missing"


@pytest.mark.parametrize("who", ["g_owner", "buyer", "nobody", "staff_owner"])
async def test_non_members_get_the_same_404(client, actors, who):
    await create(client, actors)
    for method in ("GET", "PUT"):
        r = await client.request(
            method,
            path(actors),
            json=body() if method == "PUT" else None,
            headers=actors.h(who),
        )
        assert r.status_code == 404, (who, method)
        assert r.json()["code"] == "not_found"


async def test_buyer_org_route_is_404_even_for_its_owner(client, actors):
    r = await client.get(path(actors, "b"), headers=actors.h("buyer"))
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


async def test_anonymous_is_401(client, actors):
    r = await client.get(path(actors))
    assert r.status_code == 401


async def test_viewer_reads_but_cannot_write(client, db_session, actors):
    created = await create(client, actors)
    r = await client.get(path(actors), headers=actors.h("f_viewer"))
    assert r.status_code == 200 and r.json()["id"] == created["id"]
    r = await client.put(
        path(actors),
        json=body(version=created["version"]),
        headers=actors.h("f_viewer"),
    )
    assert r.status_code == 403
    assert await events(db_session, "factory.profile_updated", created["id"]) == 0


async def test_member_can_write(client, actors):
    created = await create(client, actors, who="f_member")
    assert created["version"] == 1


# ───────────────────────── create, read, update ─────────────────────────


async def test_create_returns_labels_and_audits(client, db_session, actors):
    created = await create(client, actors)
    assert created["governorate"] == {
        "code": "cairo",
        "label_ar": "القاهرة",
        "active": True,
    }
    assert {v["code"] for v in created["coverage"]} == {"giza", "alexandria"}
    assert [v["code"] for v in created["services"]] == ["custom_printing"]
    assert created["version"] == 1
    assert "active" not in created and "response_rate" not in created
    assert await events(db_session, "factory.profile_created", created["id"]) == 1
    event = await db_session.scalar(
        select(AuditEvents).where(AuditEvents.target_id == uuid.UUID(created["id"]))
    )
    assert event.organization_id == actors.orgs["f"]
    assert event.actor_user_id == actors.users["f_owner"]
    assert event.event_metadata == {"source": "factory"}


async def test_legacy_text_resolves_to_the_code(client, actors):
    created = await create(client, actors, governorate="  القاهره ")
    assert created["governorate"]["code"] == "cairo"


async def test_update_needs_the_current_version(client, db_session, actors):
    created = await create(client, actors)
    stale = await client.put(path(actors), json=body(), headers=actors.h("f_owner"))
    assert stale.status_code == 409 and stale.json()["code"] == "version_mismatch"
    wrong = await client.put(
        path(actors), json=body(version=7), headers=actors.h("f_owner")
    )
    assert wrong.status_code == 409 and wrong.json()["code"] == "version_mismatch"

    ok = await client.put(
        path(actors),
        json=body(
            version=1,
            wa_phone=created["wa_phone"],
            name="Nile Pack 2",
            coverage=["giza"],
        ),
        headers=actors.h("f_owner"),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["version"] == 2
    event = await db_session.scalar(
        select(AuditEvents).where(
            AuditEvents.action == "factory.profile_updated",
            AuditEvents.target_id == uuid.UUID(created["id"]),
        )
    )
    assert event.event_metadata["source"] == "factory"
    assert set(event.event_metadata["fields"]) >= {"name", "coverage"}
    replay = await client.put(
        path(actors), json=body(version=1), headers=actors.h("f_owner")
    )
    assert replay.status_code == 409


async def test_unchanged_write_does_not_bump_or_audit(client, db_session, actors):
    data = body()
    first = await client.put(path(actors), json=data, headers=actors.h("f_owner"))
    same = await client.put(
        path(actors), json={**data, "version": 1}, headers=actors.h("f_owner")
    )
    assert same.status_code == 200 and same.json()["version"] == 1
    assert await events(db_session, "factory.profile_updated", first.json()["id"]) == 0


@pytest.mark.parametrize(
    "overrides, code",
    [
        ({"governorate": "atlantis"}, "vocabulary_unknown"),
        ({"coverage": ["cairo", "nowhere"]}, "vocabulary_unknown"),
        ({"services": ["box"]}, "vocabulary_unknown"),  # a code of another list
        ({"active": False}, "validation_error"),
        ({"response_rate": 0.9}, "validation_error"),
        ({"established_year": 1700}, "validation_error"),
        ({"workforce_band": "huge"}, "validation_error"),
        ({"name": "bad\x00name"}, "validation_error"),
        ({"city": "two\nlines"}, "validation_error"),
        ({"wa_phone": "not a phone"}, "validation_error"),
    ],
)
async def test_invalid_input_is_refused_and_writes_nothing(
    client, db_session, actors, overrides, code
):
    r = await client.put(
        path(actors), json=body(**overrides), headers=actors.h("f_owner")
    )
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code
    count = await db_session.scalar(
        select(func.count())
        .select_from(Factory)
        .where(Factory.org_id == actors.orgs["f"])
    )
    assert count == 0


async def test_inactive_value_is_refused_for_new_use_but_kept(
    client, db_session, actors
):
    created = await create(client, actors, coverage=["giza"])
    from packly.modules.catalog.vocabulary.models import VocabularyValue

    giza = await db_session.scalar(
        select(VocabularyValue).where(
            VocabularyValue.list_name == "governorate", VocabularyValue.code == "giza"
        )
    )
    luxor = await db_session.scalar(
        select(VocabularyValue).where(
            VocabularyValue.list_name == "governorate", VocabularyValue.code == "luxor"
        )
    )
    # Plain ids: a refused request rolls back the shared session and
    # expires loaded objects.
    giza_id, luxor_id = giza.id, luxor.id
    giza.active = False
    luxor.active = False
    await db_session.commit()
    try:
        kept = await client.put(
            path(actors),
            json=body(
                version=1, wa_phone=created["wa_phone"], coverage=["giza"], name="Kept"
            ),
            headers=actors.h("f_owner"),
        )
        assert kept.status_code == 200, kept.text
        assert kept.json()["coverage"][0] == {
            "code": "giza",
            "label_ar": "الجيزة",
            "active": False,
        }
        new = await client.put(
            path(actors),
            json=body(version=2, wa_phone=created["wa_phone"], coverage=["luxor"]),
            headers=actors.h("f_owner"),
        )
        assert new.status_code == 422 and new.json()["code"] == "vocabulary_inactive"
    finally:
        giza = await db_session.get(VocabularyValue, giza_id)
        luxor = await db_session.get(VocabularyValue, luxor_id)
        giza.active = True
        luxor.active = True
        await db_session.commit()


async def test_phone_of_another_factory_is_a_conflict_without_hints(
    client, db_session, actors
):
    other = await create(client, actors, who="g_owner", org="g")
    r = await client.put(
        path(actors), json=body(wa_phone=other["wa_phone"]), headers=actors.h("f_owner")
    )
    assert r.status_code == 409
    assert r.json()["code"] == "phone_in_use"
    assert str(actors.orgs["g"]) not in r.text and other["id"] not in r.text
    count = await db_session.scalar(
        select(func.count())
        .select_from(Factory)
        .where(Factory.org_id == actors.orgs["f"])
    )
    assert count == 0


async def test_failed_write_leaves_no_audit_or_values(client, db_session, actors):
    created = await create(client, actors)
    before = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.target_id == uuid.UUID(created["id"]))
    )
    r = await client.put(
        path(actors),
        json=body(version=1, wa_phone=created["wa_phone"], coverage=["giza", "bad"]),
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 422
    after = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.target_id == uuid.UUID(created["id"]))
    )
    assert after == before
    values = await db_session.scalar(
        select(func.count())
        .select_from(FactoryValue)
        .where(FactoryValue.factory_id == uuid.UUID(created["id"]))
    )
    assert values == 3  # giza, alexandria, custom_printing


# ───────────────────────── staff catalog (S1–S8) ─────────────────────────

ADMIN = "/v1/admin/factories"


def staff_body(**overrides) -> dict:
    data = {
        "name": "Staff Pack",
        "governorate": "giza",
        "wa_phone": phone(),
        "kind": "factory",
    }
    data.update(overrides)
    return data


def idem(actors, who="staff_member") -> dict:
    return {**actors.h(who), "Idempotency-Key": uuid.uuid4().hex}


async def test_staff_create_and_link_are_audited(client, db_session, actors):
    r = await client.post(
        ADMIN, json=staff_body(org_id=str(actors.orgs["f"])), headers=idem(actors)
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["governorate"] == "giza" and data["governorate_label_ar"] == "الجيزة"
    assert await events(db_session, "factory.profile_created", data["id"]) == 1
    assert await events(db_session, "factory.linked", data["id"]) == 1


async def test_staff_relink_and_unlink_are_audited_and_validated(
    client, db_session, actors
):
    r = await client.post(ADMIN, json=staff_body(), headers=idem(actors))
    fid = r.json()["id"]
    to_buyer = await client.patch(
        f"{ADMIN}/{fid}",
        json={"org_id": str(actors.orgs["b"])},
        headers=actors.h("staff_member"),
    )
    assert to_buyer.status_code == 422 and to_buyer.json()["code"] == "invalid_org_type"
    to_missing = await client.patch(
        f"{ADMIN}/{fid}",
        json={"org_id": str(uuid.uuid4())},
        headers=actors.h("staff_member"),
    )
    assert to_missing.status_code == 404

    linked = await client.patch(
        f"{ADMIN}/{fid}",
        json={"org_id": str(actors.orgs["f"])},
        headers=actors.h("staff_member"),
    )
    assert linked.status_code == 200, linked.text
    moved = await client.patch(
        f"{ADMIN}/{fid}",
        json={"org_id": str(actors.orgs["g"])},
        headers=actors.h("staff_member"),
    )
    assert moved.status_code == 200
    unlinked = await client.patch(
        f"{ADMIN}/{fid}", json={"org_id": None}, headers=actors.h("staff_member")
    )
    assert unlinked.status_code == 200 and unlinked.json()["org_id"] is None
    assert await events(db_session, "factory.linked", fid) == 2
    assert await events(db_session, "factory.unlinked", fid) == 2
    rows = (
        await db_session.scalars(
            select(AuditEvents).where(
                AuditEvents.target_id == uuid.UUID(fid),
                AuditEvents.action == "factory.unlinked",
            )
        )
    ).all()
    assert {e.organization_id for e in rows} == {actors.orgs["f"], actors.orgs["g"]}


async def test_staff_cannot_link_an_org_already_linked(client, actors):
    await create(client, actors)
    r = await client.post(
        ADMIN, json=staff_body(org_id=str(actors.orgs["f"])), headers=idem(actors)
    )
    assert r.status_code == 409


async def test_staff_viewer_cannot_write_the_catalog(client, actors):
    r = await client.post(
        ADMIN, json=staff_body(), headers=idem(actors, "staff_viewer")
    )
    assert r.status_code == 403


async def _member_of(db, user_id, org_id) -> None:
    db.add(
        Memberships(user_id=user_id, organization_id=org_id, role=MembershipType.viewer)
    )
    await db.commit()


async def test_current_member_staff_has_a_conflict_of_interest(
    client, db_session, actors
):
    created = await create(client, actors)
    await _member_of(db_session, actors.users["staff_member"], actors.orgs["f"])
    r = await client.patch(
        f"{ADMIN}/{created['id']}",
        json={"name": "Taken over"},
        headers=actors.h("staff_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "conflict_of_interest"
    cap = await client.post(
        f"{ADMIN}/{created['id']}/capabilities",
        json={"product_type": "box", "summary": "x", "moq": 1, "lead_days": 1},
        headers=idem(actors),
    )
    assert cap.status_code == 403 and cap.json()["code"] == "conflict_of_interest"
    assert await events(db_session, "factory.profile_updated", created["id"]) == 0
    link = await client.post(
        ADMIN, json=staff_body(org_id=str(actors.orgs["g"])), headers=idem(actors)
    )
    assert link.status_code == 201  # no conflict with g


async def test_former_member_staff_has_a_conflict_of_interest(
    client, db_session, actors
):
    created = await create(client, actors)
    audit.record(
        db_session,
        action="membership.left",
        target_type="membership",
        target_id=uuid.uuid4(),
        actor_user_id=actors.users["staff_member"],
        organization_id=actors.orgs["f"],
        target_user_id=actors.users["staff_member"],
        metadata={"role": "member"},
    )
    await db_session.commit()
    r = await client.patch(
        f"{ADMIN}/{created['id']}",
        json={"name": "Taken over"},
        headers=actors.h("staff_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "conflict_of_interest"


async def test_relink_checks_conflict_on_both_orgs(client, db_session, actors):
    r = await client.post(
        ADMIN, json=staff_body(org_id=str(actors.orgs["g"])), headers=idem(actors)
    )
    fid = r.json()["id"]
    await _member_of(db_session, actors.users["staff_member"], actors.orgs["g"])
    unlink = await client.patch(
        f"{ADMIN}/{fid}", json={"org_id": None}, headers=actors.h("staff_member")
    )
    assert unlink.status_code == 403
    assert await events(db_session, "factory.unlinked", fid) == 0


async def test_staff_capability_writes_are_audited(client, db_session, actors):
    r = await client.post(ADMIN, json=staff_body(), headers=idem(actors))
    fid = r.json()["id"]
    cap = await client.post(
        f"{ADMIN}/{fid}/capabilities",
        json={"product_type": "box", "summary": "s", "moq": 5, "lead_days": 2},
        headers=idem(actors),
    )
    assert cap.status_code == 201, cap.text
    cid = cap.json()["id"]
    upd = await client.patch(
        f"/v1/admin/capabilities/{cid}",
        json={"moq": 9},
        headers=actors.h("staff_member"),
    )
    assert upd.status_code == 200
    assert await events(db_session, "capability.created", cid) == 1
    event = await db_session.scalar(
        select(AuditEvents).where(
            AuditEvents.action == "capability.updated",
            AuditEvents.target_id == uuid.UUID(cid),
        )
    )
    assert event.event_metadata == {"source": "staff", "fields": ["moq"]}


# ───────────────── membership re-check under the org lock ─────────────────


@pytest.mark.parametrize("change", ["removed", "demoted"])
async def test_save_rechecks_membership_under_the_lock(db_session, actors, change):
    """The route checks the role before save_profile takes the org lock.

    A membership change in between (removal, or a demotion to viewer, both
    taken under the same org lock) must be seen: save_profile re-reads the
    role inside its transaction, after the lock.
    """
    from sqlalchemy import delete

    from packly.core.errors import AppError
    from packly.modules.catalog import profile

    user, org = actors.users["f_member"], actors.orgs["f"]
    if change == "removed":
        await db_session.execute(
            delete(Memberships).where(
                Memberships.user_id == user, Memberships.organization_id == org
            )
        )
        expected = 404
    else:
        row = await db_session.scalar(
            select(Memberships).where(
                Memberships.user_id == user, Memberships.organization_id == org
            )
        )
        row.role = MembershipType.viewer
        expected = 403
    await db_session.flush()

    data = body()
    with pytest.raises(AppError) as exc:
        await profile.save_profile(
            db_session,
            org_id=org,
            actor_id=user,
            actor_role="member",  # what the route saw before the change
            version=None,
            data={k: v for k, v in data.items()}
            | {
                "wa_phone": "+20" + data["wa_phone"][1:],
                "coverage_all": False,
                "address": None,
                "description": None,
                "established_year": None,
                "workforce_band": None,
            },
        )
    assert exc.value.status == expected
    count = await db_session.scalar(
        select(func.count()).select_from(Factory).where(Factory.org_id == org)
    )
    assert count == 0
