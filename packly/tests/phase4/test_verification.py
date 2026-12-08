"""Phase 4, Step 4.4: verification through the API (requirements 8;
threat model T-3, T-5, T-12, T-17).

Transitions T1–T11 by actor, the display state, locking of identity fields,
the legacy switch, conflict of interest and the request-scoped download.
The direct-SQL invariant is in ``test_verification_constraints.py``; races
are in ``test_verification_concurrency.py`` (``e2e_db``).
"""

import uuid
from urllib.parse import quote

import pytest
from sqlalchemy import func, select

from packly.core import user_limits as ul
from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.redis import redis_client
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.files.router import FILE_UPLOAD
from packly.modules.files.scanning import Clean, set_scanner
from packly.modules.identity.models import Memberships, MembershipType, Organizations
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
)
from packly.modules.verification.router import VERIFICATION_WRITE
from tests.phase4.test_factory_capabilities import cap_body
from tests.phase4.test_file_scanning_gallery import StubScanner

PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


@pytest.fixture(autouse=True)
def storage(tmp_path):
    backend = LocalFileStorage(tmp_path / "files")
    set_storage(backend)
    set_scanner(StubScanner(Clean("ClamAV 1.4.1/27500")))
    yield backend
    set_scanner(None)
    set_storage(None)


@pytest.fixture(autouse=True)
async def _clean_limits(actors):
    yield
    keys = [
        k
        for org in (actors.orgs["f"], actors.orgs["g"])
        for k in ul.keys_for("file_upload", org, FILE_UPLOAD)
    ]
    for who in ("f_owner", "f_member", "g_owner"):
        keys += ul.keys_for("verification_write", actors.users[who], VERIFICATION_WRITE)
    if keys:
        await redis_client.delete(*keys)


def base(actors, org="f") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/factory"


def vbase(actors, org="f") -> str:
    return f"{base(actors, org)}/verification"


ADMIN = "/v1/admin/verification"


def body(**overrides) -> dict:
    data = {
        "name": "Nile Pack",
        "governorate": "cairo",
        "wa_phone": f"010{uuid.uuid4().int % 10**8:08d}",
        "kind": "factory",
        "coverage": ["giza"],
        "city": "Nasr City",
        "address": "1 Industrial Zone",
    }
    data.update(overrides)
    return data


async def ready(client, actors, org="f", who=None) -> dict:
    """A profile that is ready to submit (basics, a capability, coverage)."""
    who = who or f"{org}_owner"
    created = await client.put(base(actors, org), json=body(), headers=actors.h(who))
    assert created.status_code == 200, created.text
    cap = await client.post(
        f"{base(actors, org)}/capabilities",
        json=cap_body(),
        headers=actors.h(who) | {"Idempotency-Key": uuid.uuid4().hex},
    )
    assert cap.status_code == 201, cap.text
    return (await client.get(base(actors, org), headers=actors.h(who))).json()


async def upload(client, actors, org="f", who=None, name="doc.pdf") -> str:
    who = who or f"{org}_owner"
    r = await client.post(
        f"/v1/organizations/{actors.orgs[org]}/files",
        content=PDF,
        headers=actors.h(who)
        | {
            "Content-Type": "application/octet-stream",
            "X-File-Name": quote(name, safe=""),
            "X-File-Purpose": "verification",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def documents(client, actors, org="f", types=None) -> list[dict]:
    types = types or ["commercial_register", "tax_card", "industrial_license"]
    return [
        {
            "file_id": await upload(client, actors, org, name=f"{t}.pdf"),
            "document_type": t,
        }
        for t in types
    ]


async def submit(client, actors, org="f", who=None, docs=None):
    who = who or f"{org}_owner"
    if docs is None:
        docs = await documents(client, actors, org)
    return await client.post(
        f"{vbase(actors, org)}/requests",
        json={"documents": docs},
        headers=actors.h(who),
    )


async def state(client, actors, org="f") -> dict:
    r = await client.get(vbase(actors, org), headers=actors.h(f"{org}_owner"))
    assert r.status_code == 200, r.text
    return r.json()


async def staff_read(client, actors, request_id, who="staff_member") -> dict:
    r = await client.get(f"{ADMIN}/requests/{request_id}", headers=actors.h(who))
    assert r.status_code == 200, r.text
    return r.json()


async def accept_all(client, actors, request_id, who="staff_member") -> dict:
    req = await staff_read(client, actors, request_id, who)
    for doc in req["documents"]:
        r = await client.post(
            f"{ADMIN}/requests/{request_id}/documents/{doc['file_id']}/review",
            json={"version": req["version"], "status": "accepted"},
            headers=actors.h(who),
        )
        assert r.status_code == 200, r.text
        req = r.json()
    return req


async def approve(client, actors, request_id, who="staff_member", **extra):
    req = await staff_read(client, actors, request_id, who)
    return await client.post(
        f"{ADMIN}/requests/{request_id}/approve",
        json={"version": req["version"], **extra},
        headers=actors.h(who),
    )


async def verified_org(client, actors, org="f") -> dict:
    await ready(client, actors, org)
    r = await submit(client, actors, org)
    assert r.status_code == 201, r.text
    request_id = r.json()["open_request"]["id"]
    await accept_all(client, actors, request_id)
    ok = await approve(client, actors, request_id)
    assert ok.status_code == 200, ok.text
    return await state(client, actors, org)


async def org_row(db, actors, org="f") -> Organizations:
    row = await db.get(Organizations, actors.orgs[org], populate_existing=True)
    assert row is not None
    return row


async def audit_count(db, action: str, org_id) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(AuditEvents)
            .where(AuditEvents.action == action, AuditEvents.organization_id == org_id)
        )
    )


# ───────────────────────── reads ─────────────────────────


async def test_unverified_state_lists_required_documents(client, actors):
    await ready(client, actors)
    data = await state(client, actors)
    assert data["state"] == "unverified"
    assert data["required_documents"] == [
        "commercial_register",
        "tax_card",
        "industrial_license",
    ]
    assert data["grant"] is None and data["open_request"] is None


@pytest.mark.parametrize("who", ["buyer", "g_owner", "nobody", "staff_owner"])
async def test_outsiders_get_404(client, actors, who):
    r = await client.get(vbase(actors), headers=actors.h(who))
    assert r.status_code == 404


async def test_buyer_org_has_no_verification_routes(client, actors):
    r = await client.get(vbase(actors, "b"), headers=actors.h("buyer"))
    assert r.status_code == 404


# ───────────────────────── T1 / T2 ─────────────────────────


async def test_owner_submits_and_audit_is_written(client, db_session, actors):
    await ready(client, actors)
    r = await submit(client, actors)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["state"] == "under_review"
    assert data["open_request"]["kind"] == "review"
    assert {d["review_status"] for d in data["open_request"]["documents"]} == {
        "pending"
    }
    assert "internal_note" not in r.text and "decided_by" not in r.text
    assert (
        await audit_count(db_session, "verification.submitted", actors.orgs["f"]) == 1
    )
    row = await db_session.get(
        VerificationRequest, uuid.UUID(data["open_request"]["id"])
    )
    assert row.profile_snapshot["name"] == "Nile Pack"
    assert row.profile_snapshot["governorate"] == "cairo"


@pytest.mark.parametrize(
    ("who", "status", "code"),
    [
        ("f_member", 403, "verification_owner_required"),
        ("f_viewer", 403, "forbidden"),
    ],
)
async def test_only_the_owner_submits(client, actors, who, status, code):
    await ready(client, actors)
    docs = await documents(client, actors)
    r = await submit(client, actors, who=who, docs=docs)
    assert (r.status_code, r.json()["code"]) == (status, code)


async def test_submit_requires_a_ready_profile(client, actors):
    created = await client.put(base(actors), json=body(), headers=actors.h("f_owner"))
    assert created.status_code == 200
    r = await submit(client, actors)
    assert r.status_code == 409
    assert r.json()["code"] == "verification_profile_incomplete"
    assert "capability" in r.json()["details"]["items"]


async def test_submit_requires_the_kind_specific_documents(client, actors):
    await ready(client, actors)
    docs = await documents(client, actors, types=["commercial_register", "tax_card"])
    r = await submit(client, actors, docs=docs)
    assert r.status_code == 422
    assert r.json()["details"]["document_types"] == ["industrial_license"]


async def test_distributor_needs_only_the_common_documents(client, actors):
    await ready(client, actors)
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    changed = await client.put(
        base(actors),
        json=body(kind="distributor", version=profile["version"]),
        headers=actors.h("f_owner"),
    )
    assert changed.status_code == 200, changed.text
    docs = await documents(client, actors, types=["commercial_register", "tax_card"])
    assert (await submit(client, actors, docs=docs)).status_code == 201


async def test_submit_refuses_other_files(client, actors):
    await ready(client, actors)
    await ready(client, actors, "g")
    theirs = await upload(client, actors, "g")
    docs = await documents(client, actors)
    docs[0]["file_id"] = theirs
    assert (await submit(client, actors, docs=docs)).status_code == 404
    general = await client.post(
        f"/v1/organizations/{actors.orgs['f']}/files",
        content=PDF,
        headers=actors.h("f_owner")
        | {"Content-Type": "application/octet-stream", "X-File-Name": "x.pdf"},
    )
    docs[0]["file_id"] = general.json()["id"]
    wrong = await submit(client, actors, docs=docs)
    assert (wrong.status_code, wrong.json()["code"]) == (422, "file_purpose_mismatch")
    docs[0]["file_id"] = docs[1]["file_id"]
    assert (await submit(client, actors, docs=docs)).status_code == 422


async def test_second_submission_is_refused(client, actors):
    await ready(client, actors)
    assert (await submit(client, actors)).status_code == 201
    again = await submit(client, actors)
    assert (again.status_code, again.json()["code"]) == (
        409,
        "verification_already_open",
    )


async def test_owner_withdraws_a_review(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    url = f"{vbase(actors)}/requests/{opened['id']}/withdraw"
    stale = await client.post(url, json={"version": 99}, headers=actors.h("f_owner"))
    assert stale.status_code == 409 and stale.json()["code"] == "version_mismatch"
    member = await client.post(
        url, json={"version": opened["version"]}, headers=actors.h("f_member")
    )
    assert member.json()["code"] == "verification_owner_required"
    ok = await client.post(
        url, json={"version": opened["version"]}, headers=actors.h("f_owner")
    )
    assert ok.status_code == 200 and ok.json()["state"] == "unverified"
    assert ok.json()["history"][0]["status"] == "withdrawn"
    again = await client.post(
        url, json={"version": opened["version"] + 1}, headers=actors.h("f_owner")
    )
    assert again.json()["code"] == "verification_state_changed"
    # A withdrawal is not an event: nothing allocated.
    assert (await org_row(db_session, actors)).verification_seq == 0


async def test_another_orgs_request_is_404(client, actors):
    await ready(client, actors, "g")
    opened = (await submit(client, actors, "g")).json()["open_request"]
    r = await client.post(
        f"{vbase(actors)}/requests/{opened['id']}/withdraw",
        json={"version": 1},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 404


# ───────────────────────── the full cycle ─────────────────────────


async def test_full_cycle_submit_changes_resubmit_approve_edit_revoke(
    client, db_session, actors
):
    org_id = actors.orgs["f"]
    await ready(client, actors)
    first = (await submit(client, actors)).json()["open_request"]
    req = await staff_read(client, actors, first["id"])
    bad = req["documents"][0]
    flagged = await client.post(
        f"{ADMIN}/requests/{first['id']}/documents/{bad['file_id']}/review",
        json={
            "version": req["version"],
            "status": "needs_changes",
            "reason": "document_expired",
        },
        headers=actors.h("staff_member"),
    )
    assert flagged.status_code == 200, flagged.text
    changes = await client.post(
        f"{ADMIN}/requests/{first['id']}/request-changes",
        json={
            "version": flagged.json()["version"],
            "reasons": ["document_expired"],
            "staff_note": "The register extract has expired.",
            "internal_note": "Checked against the registry site.",
        },
        headers=actors.h("staff_member"),
    )
    assert changes.status_code == 200, changes.text
    seen = await state(client, actors)
    assert seen["state"] == "action_needed"
    assert seen["history"][0]["reasons"] == ["document_expired"]
    assert seen["history"][0]["staff_note"] == "The register extract has expired."
    assert "Checked against" not in str(seen)
    assert not (await org_row(db_session, actors)).verified

    # The flagged file cannot be reused; a new upload can.
    reuse = [
        {"file_id": d["file_id"], "document_type": d["document_type"]}
        for d in req["documents"]
    ]
    refused = await submit(client, actors, docs=reuse)
    assert refused.json()["code"] == "verification_document_needs_replacement"
    reuse[0]["file_id"] = await upload(client, actors, name="new.pdf")
    second = await submit(client, actors, docs=reuse)
    assert second.status_code == 201, second.text
    second_id = second.json()["open_request"]["id"]

    early = await approve(client, actors, second_id)
    assert early.json()["code"] == "verification_documents_not_accepted"
    await accept_all(client, actors, second_id)
    ok = await approve(client, actors, second_id, staff_note="Welcome.")
    assert ok.status_code == 200, ok.text
    org = await org_row(db_session, actors)
    assert org.verified and org.verification_grant_id is not None
    assert (await state(client, actors))["state"] == "verified"

    # T7: a locked-field edit by the owner saves and opens a re-review.
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    edit = await client.put(
        base(actors),
        json=body(
            name="Nile Pack Industries",
            version=profile["version"],
            wa_phone=profile["wa_phone"],
        ),
        headers=actors.h("f_owner"),
    )
    assert edit.status_code == 200, edit.text
    seen = await state(client, actors)
    assert seen["state"] == "verified_re_review"
    assert seen["open_request"]["kind"] == "re_review"
    assert len(seen["open_request"]["documents"]) == 3  # carried, pending
    assert (await org_row(db_session, actors)).verified  # badge kept

    # T10 withdraws the open re-review (system) and revokes.
    revoked = await client.post(
        f"{ADMIN}/organizations/{org_id}/revoke",
        json={"reason": "fraud"},
        headers=actors.h("staff_member"),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["state"] == "revoked"
    org = await org_row(db_session, actors)
    assert not org.verified and org.verification_grant_id is None
    seen = await state(client, actors)
    assert seen["state"] == "revoked" and seen["revocations"][0]["reason"] == "fraud"
    assert seen["history"][0]["status"] == "withdrawn"
    system = await db_session.scalar(
        select(AuditEvents).where(
            AuditEvents.action == "verification.withdrawn",
            AuditEvents.organization_id == org_id,
        )
    )
    assert system.actor_type == "system"
    assert system.event_metadata == {"kind": "re_review", "source": "system"}
    # Events: T5, the T4 decision and its grant, T10 → 4; withdrawals and
    # T1/T7 are not events.
    assert org.verification_seq == 4


# ───────────────────────── staff decisions ─────────────────────────


async def test_reject_review_and_reason_rules(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    url = f"{ADMIN}/requests/{opened['id']}/reject"
    v = (await staff_read(client, actors, opened["id"]))["version"]
    unknown = await client.post(
        url, json={"version": v, "reasons": ["bad"]}, headers=actors.h("staff_member")
    )
    assert unknown.status_code == 422
    other = await client.post(
        url, json={"version": v, "reasons": ["other"]}, headers=actors.h("staff_member")
    )
    assert other.json()["code"] == "verification_explanation_required"
    viewer = await client.post(
        url,
        json={"version": v, "reasons": ["duplicate_account"]},
        headers=actors.h("staff_viewer"),
    )
    assert viewer.status_code == 403
    ok = await client.post(
        url,
        json={"version": v, "reasons": ["duplicate_account"]},
        headers=actors.h("staff_member"),
    )
    assert ok.status_code == 200 and ok.json()["status"] == "rejected"
    assert (await state(client, actors))["state"] == "rejected"
    late = await client.post(
        url,
        json={"version": ok.json()["version"], "reasons": ["duplicate_account"]},
        headers=actors.h("staff_member"),
    )
    assert late.json()["code"] == "verification_state_changed"


async def test_change_request_needs_a_flag(client, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    v = (await staff_read(client, actors, opened["id"]))["version"]
    r = await client.post(
        f"{ADMIN}/requests/{opened['id']}/request-changes",
        json={"version": v, "reasons": ["document_expired"]},
        headers=actors.h("staff_member"),
    )
    assert r.json()["code"] == "verification_flag_required"
    profile_reason = await client.post(
        f"{ADMIN}/requests/{opened['id']}/request-changes",
        json={"version": v, "reasons": ["profile_incomplete"]},
        headers=actors.h("staff_member"),
    )
    assert profile_reason.status_code == 200


async def test_re_review_approval_keeps_and_rejection_revokes(
    client, db_session, actors
):
    await verified_org(client, actors)
    grant_id = (await org_row(db_session, actors)).verification_grant_id
    docs = await documents(client, actors, types=["tax_card"])
    rr = await submit(client, actors, docs=docs)  # T1 re_review
    assert rr.status_code == 201 and rr.json()["open_request"]["kind"] == "re_review"
    rr_id = rr.json()["open_request"]["id"]
    v = (await staff_read(client, actors, rr_id))["version"]
    no_changes = await client.post(
        f"{ADMIN}/requests/{rr_id}/request-changes",
        json={"version": v, "reasons": ["profile_incomplete"]},
        headers=actors.h("staff_member"),
    )
    assert no_changes.json()["code"] == "verification_state_changed"  # PD-7
    withdraw = await client.post(
        f"{vbase(actors)}/requests/{rr_id}/withdraw",
        json={"version": rr.json()["open_request"]["version"]},
        headers=actors.h("f_owner"),
    )
    assert withdraw.json()["code"] == "verification_state_changed"
    await accept_all(client, actors, rr_id)
    assert (await approve(client, actors, rr_id)).status_code == 200  # T8
    org = await org_row(db_session, actors)
    assert org.verified and org.verification_grant_id == grant_id

    rr2 = await submit(
        client, actors, docs=await documents(client, actors, types=["tax_card"])
    )
    rr2_id = rr2.json()["open_request"]["id"]
    v = (await staff_read(client, actors, rr2_id))["version"]
    rejected = await client.post(
        f"{ADMIN}/requests/{rr2_id}/reject",
        json={"version": v, "reasons": ["fraudulent_documents"]},
        headers=actors.h("staff_member"),
    )
    assert rejected.status_code == 200, rejected.text  # T9
    org = await org_row(db_session, actors)
    assert not org.verified and org.verification_grant_id is None
    grant = await db_session.get(VerificationGrant, grant_id, populate_existing=True)
    assert not grant.active and grant.revoke_reason == "re_review_rejected"
    assert (
        grant.revoked_by_request_id == uuid.UUID(rr2_id) and grant.revoked_seq is None
    )
    # T9 is one event: the rejection is the latest, so the state is rejected.
    assert (await state(client, actors))["state"] == "rejected"


async def test_override_is_staff_owner_only_and_needs_a_note(
    client, db_session, actors
):
    url = f"{ADMIN}/organizations/{actors.orgs['f']}/override"
    member = await client.post(
        url, json={"note": "Known partner"}, headers=actors.h("staff_member")
    )
    assert member.status_code == 403
    empty = await client.post(url, json={}, headers=actors.h("staff_owner"))
    assert empty.status_code == 422
    ok = await client.post(
        url, json={"note": "Known partner"}, headers=actors.h("staff_owner")
    )
    assert ok.status_code == 200 and ok.json()["state"] == "verified"
    assert ok.json()["grants"][0]["kind"] == "override"
    assert (await org_row(db_session, actors)).verified
    again = await client.post(
        url, json={"note": "Again"}, headers=actors.h("staff_owner")
    )
    assert again.json()["code"] == "verification_state_changed"
    buyer = await client.post(
        f"{ADMIN}/organizations/{actors.orgs['b']}/override",
        json={"note": "x"},
        headers=actors.h("staff_owner"),
    )
    assert buyer.status_code == 404


async def test_override_re_review_needs_the_full_set_or_an_exception(
    client, db_session, actors
):
    """PD-22: migrated and override grants provide the evidence at the next
    review, or staff record an evidence exception with a note."""
    await ready(client, actors)
    await client.post(
        f"{ADMIN}/organizations/{actors.orgs['f']}/override",
        json={"note": "Known partner"},
        headers=actors.h("staff_owner"),
    )
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    edit = await client.put(
        base(actors),
        json=body(
            name="New Name", version=profile["version"], wa_phone=profile["wa_phone"]
        ),
        headers=actors.h("f_owner"),
    )
    assert edit.status_code == 200, edit.text
    opened = (await state(client, actors))["open_request"]
    assert opened["kind"] == "re_review" and opened["documents"] == []
    refused = await approve(client, actors, opened["id"])
    assert refused.json()["code"] == "verification_documents_not_accepted"
    no_note = await approve(client, actors, opened["id"], evidence_exception=True)
    assert no_note.json()["code"] == "verification_exception_note_required"
    ok = await approve(
        client,
        actors,
        opened["id"],
        evidence_exception=True,
        internal_note="Registry checked by phone.",
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["reasons"] == ["evidence_exception"]
    factory_view = await state(client, actors)
    assert factory_view["history"][0]["reasons"] == []  # not shown to the factory
    event = await db_session.scalar(
        select(AuditEvents).where(
            AuditEvents.action == "verification.approved",
            AuditEvents.organization_id == actors.orgs["f"],
        )
    )
    assert event.event_metadata == {
        "kind": "re_review",
        "reasons": ["evidence_exception"],
    }


async def test_owner_adds_documents_to_an_open_re_review(client, actors):
    await ready(client, actors)
    await client.post(
        f"{ADMIN}/organizations/{actors.orgs['f']}/override",
        json={"note": "Known partner"},
        headers=actors.h("staff_owner"),
    )
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    await client.put(
        base(actors),
        json=body(
            city="Giza", version=profile["version"], wa_phone=profile["wa_phone"]
        ),
        headers=actors.h("f_owner"),
    )
    opened = (await state(client, actors))["open_request"]
    url = f"{vbase(actors)}/requests/{opened['id']}/documents"
    docs = await documents(client, actors)
    member = await client.post(
        url,
        json={"version": opened["version"], "documents": docs},
        headers=actors.h("f_member"),
    )
    assert member.json()["code"] == "verification_owner_required"
    ok = await client.post(
        url,
        json={"version": opened["version"], "documents": docs},
        headers=actors.h("f_owner"),
    )
    assert ok.status_code == 200, ok.text
    await accept_all(client, actors, opened["id"])
    assert (await approve(client, actors, opened["id"])).status_code == 200


# ───────────────────────── locking (R-LOCK, PD-24) ─────────────────────────


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Other"},
        {"kind": "distributor"},
        {"governorate": "giza"},
        {"city": "Giza"},
        {"address": "2 Road"},
    ],
)
async def test_locked_fields_refused_while_a_request_is_open(client, actors, change):
    await ready(client, actors)
    await submit(client, actors)
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    r = await client.put(
        base(actors),
        json=body(version=profile["version"], wa_phone=profile["wa_phone"], **change),
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "verification_field_locked"
    assert r.json()["details"]["fields"] == sorted(change)


async def test_unlocked_fields_stay_editable_while_open(client, actors):
    await ready(client, actors)
    await submit(client, actors)
    profile = (await client.get(base(actors), headers=actors.h("f_member"))).json()
    r = await client.put(
        base(actors),
        json=body(
            version=profile["version"],
            wa_phone=profile["wa_phone"],
            description="Now with offset printing.",
        ),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text


async def test_member_locked_edit_on_a_verified_factory_is_refused(client, actors):
    await verified_org(client, actors)
    profile = (await client.get(base(actors), headers=actors.h("f_member"))).json()
    r = await client.put(
        base(actors),
        json=body(
            name="Member rename",
            version=profile["version"],
            wa_phone=profile["wa_phone"],
        ),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 403 and r.json()["code"] == "verification_owner_required"


async def test_org_name_is_locked_for_factory_orgs(client, db_session, actors):
    await ready(client, actors)
    await submit(client, actors)
    url = f"/v1/organizations/{actors.orgs['f']}"
    r = await client.patch(url, json={"name": "Renamed"}, headers=actors.h("f_owner"))
    assert r.status_code == 409 and r.json()["code"] == "verification_field_locked"
    address = await client.patch(
        url, json={"address": "Elsewhere"}, headers=actors.h("f_owner")
    )
    assert address.status_code == 200


async def test_org_rename_of_a_verified_factory_opens_a_re_review(client, actors):
    await verified_org(client, actors)
    r = await client.patch(
        f"/v1/organizations/{actors.orgs['f']}",
        json={"name": "Renamed Org"},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200, r.text
    assert (await state(client, actors))["state"] == "verified_re_review"


async def test_staff_cannot_edit_identity_of_a_verified_factory(
    client, db_session, actors
):
    """PD-24 (T-17): 409 on staff routes while verified or under review."""
    await verified_org(client, actors)
    factory = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    url = f"/v1/admin/factories/{factory['id']}"
    locked = await client.patch(
        url, json={"name": "Staff rename"}, headers=actors.h("staff_member")
    )
    assert (
        locked.status_code == 409
        and locked.json()["code"] == "verification_field_locked"
    )
    unlink = await client.patch(
        url, json={"org_id": None}, headers=actors.h("staff_member")
    )
    assert unlink.status_code == 409
    fine = await client.patch(
        url,
        json={"response_rate": 0.9},
        headers=actors.h("staff_member"),
    )
    assert fine.status_code == 200, fine.text


async def test_evidence_files_cannot_be_deleted(client, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    file_id = opened["documents"][0]["file_id"]
    r = await client.delete(
        f"/v1/organizations/{actors.orgs['f']}/files/{file_id}",
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "file_in_use"


# ───────────────────────── legacy switch (R-LEGACY) ─────────────────────────


async def test_legacy_switch_refuses_factories_and_keeps_buyers(
    client, db_session, actors
):
    factory = await client.put(
        f"/v1/admin/organizations/{actors.orgs['f']}/verification",
        json={"verified": True},
        headers=actors.h("staff_member"),
    )
    assert factory.status_code == 409
    assert factory.json()["code"] == "verification_workflow_required"
    assert not (await org_row(db_session, actors)).verified
    buyer = await client.put(
        f"/v1/admin/organizations/{actors.orgs['b']}/verification",
        json={"verified": True},
        headers=actors.h("staff_member"),
    )
    assert buyer.status_code == 200 and buyer.json()["verified"] is True


# ───────────────────────── conflict of interest (T-12) ─────────────────────────


async def _make_staff_member_of_f(db, actors) -> None:
    db.add(
        Memberships(
            user_id=actors.users["staff_member"],
            organization_id=actors.orgs["f"],
            role=MembershipType.viewer,
        )
    )
    await db.commit()


async def test_conflicted_staff_cannot_act(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    await _make_staff_member_of_f(db_session, actors)
    detail = await staff_read(client, actors, opened["id"])
    assert detail["conflict_of_interest"] is True
    file_id = detail["documents"][0]["file_id"]
    v = detail["version"]
    attempts = [
        (
            f"{ADMIN}/requests/{opened['id']}/documents/{file_id}/review",
            {"version": v, "status": "accepted"},
        ),
        (f"{ADMIN}/requests/{opened['id']}/approve", {"version": v}),
        (
            f"{ADMIN}/requests/{opened['id']}/request-changes",
            {"version": v, "reasons": ["profile_incomplete"]},
        ),
        (
            f"{ADMIN}/requests/{opened['id']}/reject",
            {"version": v, "reasons": ["duplicate_account"]},
        ),
        (f"{ADMIN}/organizations/{actors.orgs['f']}/revoke", {"reason": "fraud"}),
    ]
    for url, payload in attempts:
        r = await client.post(url, json=payload, headers=actors.h("staff_member"))
        assert (r.status_code, r.json()["code"]) == (403, "conflict_of_interest"), url
    after = await staff_read(client, actors, opened["id"], "staff_viewer")
    assert after["version"] == v and after["status"] == "submitted"


async def test_former_member_conflict_blocks_override(client, db_session, actors):
    from packly.core import audit

    audit.record(
        db_session,
        action="membership.left",
        target_type="membership",
        target_id=uuid.uuid4(),
        actor_user_id=actors.users["staff_owner"],
        organization_id=actors.orgs["f"],
        target_user_id=actors.users["staff_owner"],
        metadata={"role": "member"},
    )
    await db_session.commit()
    r = await client.post(
        f"{ADMIN}/organizations/{actors.orgs['f']}/override",
        json={"note": "x"},
        headers=actors.h("staff_owner"),
    )
    assert (r.status_code, r.json()["code"]) == (403, "conflict_of_interest")
    assert not (await org_row(db_session, actors)).verified


# ───────────────────────── staff reads and download ─────────────────────────


async def test_queue_and_request_scoped_download_is_audited(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    queue = await client.get(f"{ADMIN}/requests", headers=actors.h("staff_viewer"))
    assert opened["id"] in {i["id"] for i in queue.json()["items"]}
    tenant = await client.get(f"{ADMIN}/requests", headers=actors.h("f_owner"))
    assert tenant.status_code == 403
    file_id = opened["documents"][0]["file_id"]
    url = f"{ADMIN}/requests/{opened['id']}/documents/{file_id}/content"
    r = await client.get(url, headers=actors.h("staff_viewer"))
    assert r.status_code == 200 and r.content == PDF
    assert (
        await audit_count(db_session, "verification.document_viewed", actors.orgs["f"])
        == 1
    )
    other = await upload(client, actors)  # not attached to the request
    outside = await client.get(
        f"{ADMIN}/requests/{opened['id']}/documents/{other}/content",
        headers=actors.h("staff_viewer"),
    )
    assert outside.status_code == 404


async def test_cooldown_applies_when_configured(client, actors, monkeypatch):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    v = (await staff_read(client, actors, opened["id"]))["version"]
    await client.post(
        f"{ADMIN}/requests/{opened['id']}/reject",
        json={"version": v, "reasons": ["duplicate_account"]},
        headers=actors.h("staff_member"),
    )
    monkeypatch.setattr(get_settings(), "verification_resubmit_cooldown_hours", 24)
    r = await submit(client, actors)
    assert r.status_code == 409 and r.json()["code"] == "verification_cooldown"
    monkeypatch.setattr(get_settings(), "verification_resubmit_cooldown_hours", 0)
    assert (await submit(client, actors)).status_code == 201


async def test_a_refused_decision_leaves_nothing(client, db_session, actors):
    """S8: no event value, no audit row, no request change."""
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    before = await staff_read(client, actors, opened["id"])
    for payload in (
        {"version": before["version"], "reasons": ["other"]},  # no explanation
        {"version": before["version"] + 5, "reasons": ["duplicate_account"]},
    ):
        r = await client.post(
            f"{ADMIN}/requests/{opened['id']}/reject",
            json=payload,
            headers=actors.h("staff_member"),
        )
        assert r.status_code in (409, 422)
    org = await org_row(db_session, actors)
    assert org.verification_seq == 0
    assert await audit_count(db_session, "verification.rejected", org.id) == 0
    after = await staff_read(client, actors, opened["id"])
    assert (after["status"], after["version"]) == ("submitted", before["version"])
