"""Phase 4, Step 4.4: verification transitions under real concurrency (T-4).

The member and invitation rig: two real HTTP requests on their own
connections to ``packly_e2e`` with real commits; a blocker holds the
organization row lock until an observer sees both request backends waiting
on it. Every transition takes that lock first, so the two are serialized and
the second sees the first's committed result.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``)::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/phase4/test_verification_concurrency.py
"""

import uuid
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits as ul
from packly.core.redis import redis_client
from packly.modules.catalog.models import Capability, Factory, FactoryKind
from packly.modules.files.models import Files
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
)
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from packly.modules.verification.models import (
    VerificationGrant,
    VerificationRequest,
)
from packly.modules.verification.router import VERIFICATION_WRITE
from tests import test_members_concurrency
from tests.identity.auth_helpers import bearer
from tests.test_invitations_concurrency import _count, _race

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db

ADMIN = "/v1/admin/verification"


async def _user(db: AsyncSession, org_id: uuid.UUID, role: MembershipType):
    n = uuid.uuid4().int % 10**8
    user = await UserRepository(db).create_user(
        phone=f"+2015{n:08d}",
        name="Conc verification",
        email=f"concv{uuid.uuid4().hex[:10]}@example.com",
        email_verified_at=datetime.now(UTC),
    )
    db.add(Memberships(user_id=user.id, organization_id=org_id, role=role))
    await db.flush()
    return user.id


async def _staff_org(db: AsyncSession) -> uuid.UUID:
    existing = await db.scalar(
        select(Organizations.id).where(Organizations.type == OrgType.staff)
    )
    if existing is not None:
        return existing
    org = Organizations(name="Packly staff", type=OrgType.staff)
    db.add(org)
    await db.flush()
    return org.id


async def _setup(rig, *, verified: bool = False, open_kind: str | None = None):
    """A ready factory org, its owner, two staff members; optionally a
    migrated grant and an open request of ``open_kind``."""
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        org = Organizations(name=f"Conc V {uuid.uuid4().hex[:6]}", type=OrgType.factory)
        db.add(org)
        await db.flush()
        owner = await _user(db, org.id, MembershipType.owner)
        staff_org = await _staff_org(db)
        s1 = await _user(db, staff_org, MembershipType.member)
        s2 = await _user(db, staff_org, MembershipType.member)
        factory = Factory(
            org_id=org.id,
            name="Conc factory",
            wa_phone=f"+2010{uuid.uuid4().int % 10**8:08d}",
            kind=FactoryKind.distributor,
            coverage_all=True,
        )
        db.add(factory)
        await db.flush()
        db.add(
            Capability(
                factory_id=factory.id,
                summary="race",
                moq=1,
                lead_days=7,
            )
        )
        files = []
        for _ in range(2):
            f = Files(
                organization_id=org.id,
                uploaded_by=owner,
                filename="doc.pdf",
                content_type="application/pdf",
                size_bytes=10,
                sha256="0" * 64,
                status="active",
                purpose="verification",
            )
            db.add(f)
            files.append(f)
        await db.flush()
        if verified:
            grant = VerificationGrant(
                organization_id=org.id, kind="migrated", granted_seq=1
            )
            db.add(grant)
            await db.flush()
            await db.execute(
                sa.update(Organizations)
                .where(Organizations.id == org.id)
                .values(
                    verified=True, verification_grant_id=grant.id, verification_seq=1
                )
            )
        request_id = None
        if open_kind is not None:
            request = VerificationRequest(
                organization_id=org.id,
                kind=open_kind,
                status="submitted",
                submitted_by=owner,
                profile_snapshot={},
            )
            db.add(request)
            await db.flush()
            request_id = request.id
        await db.commit()
        tokens = {
            name: bearer((await SessionService(db).login(uid)).access_token)
            for name, uid in (("owner", owner), ("s1", s1), ("s2", s2))
        }
        users = {"owner": owner, "s1": s1, "s2": s2}
    docs = [
        {"file_id": str(f.id), "document_type": t}
        for f, t in zip(files, ("commercial_register", "tax_card"), strict=True)
    ]
    return org.id, request_id, tokens, users, docs


async def _clean(users) -> None:
    await redis_client.delete(
        *ul.keys_for("verification_write", users["owner"], VERIFICATION_WRITE)
    )


def _reject(request_id, headers, reason="duplicate_account"):
    return (
        "POST",
        f"{ADMIN}/requests/{request_id}/reject",
        {"version": 1, "reasons": [reason]},
        headers,
    )


async def test_two_staff_decisions_one_wins(rig):
    org_id, request_id, h, _, _ = await _setup(rig, open_kind="review")
    pair = await _race(
        rig,
        org_id,
        _reject(request_id, h["s1"]),
        (
            "POST",
            f"{ADMIN}/requests/{request_id}/request-changes",
            {"version": 1, "reasons": ["profile_incomplete"]},
            h["s2"],
        ),
    )
    assert sorted(pair, key=str) == sorted(
        [200, (409, "verification_state_changed")], key=str
    ), pair
    decided = await _count(
        rig,
        "SELECT count(*) FROM audit_events WHERE organization_id = :o"
        " AND action IN ('verification.rejected', 'verification.changes_requested')",
        o=org_id,
    )
    assert decided == 1
    seq = await _count(
        rig, "SELECT verification_seq FROM organizations WHERE id = :o", o=org_id
    )
    assert seq == 1  # the loser allocated nothing


async def test_t9_and_t10_on_one_grant_revoke_once(rig):
    org_id, request_id, h, _, _ = await _setup(
        rig, verified=True, open_kind="re_review"
    )
    pair = await _race(
        rig,
        org_id,
        _reject(request_id, h["s1"], "fraudulent_documents"),
        (
            "POST",
            f"{ADMIN}/organizations/{org_id}/revoke",
            {"reason": "fraud"},
            h["s2"],
        ),
    )
    assert sorted(pair, key=str) == sorted(
        [200, (409, "verification_state_changed")], key=str
    ), pair
    async with rig.observer.connect() as conn:
        org = (
            await conn.execute(
                sa.text(
                    "SELECT verified, verification_grant_id, verification_seq"
                    " FROM organizations WHERE id = :o"
                ),
                {"o": org_id},
            )
        ).one()
        grant = (
            await conn.execute(
                sa.text(
                    "SELECT active, revoked_seq, revoked_by_request_id"
                    " FROM verification_grants WHERE organization_id = :o"
                ),
                {"o": org_id},
            )
        ).one()
        request_status = await conn.scalar(
            sa.text("SELECT status FROM verification_requests WHERE id = :r"),
            {"r": request_id},
        )
    assert (org.verified, org.verification_grant_id) == (False, None)
    assert not grant.active
    # Exactly one revocation event, recorded one way or the other.
    assert (grant.revoked_seq is None) != (grant.revoked_by_request_id is None)
    assert org.verification_seq == 2  # the migrated grant (1) and one event
    assert request_status in ("rejected", "withdrawn")
    revoked = await _count(
        rig,
        "SELECT count(*) FROM audit_events WHERE organization_id = :o"
        " AND action = 'verification.revoked'",
        o=org_id,
    )
    assert revoked == 1


async def test_two_submissions_open_one_request(rig):
    org_id, _, h, users, docs = await _setup(rig)
    try:
        call = (
            "POST",
            f"/v1/organizations/{org_id}/factory/verification/requests",
            {"documents": docs},
            h["owner"],
        )
        pair = await _race(rig, org_id, call, call)
    finally:
        await _clean(users)
    assert sorted(pair, key=str) == sorted(
        [201, (409, "verification_already_open")], key=str
    ), pair
    opened = await _count(
        rig,
        "SELECT count(*) FROM verification_requests WHERE organization_id = :o",
        o=org_id,
    )
    assert opened == 1


async def test_withdraw_and_decision_are_serialized(rig):
    org_id, request_id, h, users, _ = await _setup(rig, open_kind="review")
    try:
        pair = await _race(
            rig,
            org_id,
            (
                "POST",
                (
                    f"/v1/organizations/{org_id}/factory/verification/requests/"
                    f"{request_id}/withdraw"
                ),
                {"version": 1},
                h["owner"],
            ),
            _reject(request_id, h["s1"]),
        )
    finally:
        await _clean(users)
    assert sorted(pair, key=str) == sorted(
        [200, (409, "verification_state_changed")], key=str
    ), pair
    status = await _count(
        rig,
        "SELECT count(*) FROM verification_requests WHERE id = :r"
        " AND status IN ('withdrawn', 'rejected')",
        r=request_id,
    )
    assert status == 1


async def test_submit_and_locked_edit_never_leave_a_stale_snapshot(rig):
    """T1 ∥ a locked-field edit: serialized by the lock. Either the edit is
    refused (submitted first) or the request snapshots the new name."""
    org_id, _, h, users, docs = await _setup(rig)
    async with AsyncSession(rig.req) as db:
        factory = await db.scalar(select(Factory).where(Factory.org_id == org_id))
        assert factory is not None
        phone, version = factory.wa_phone, factory.version
    try:
        pair = await _race(
            rig,
            org_id,
            (
                "POST",
                f"/v1/organizations/{org_id}/factory/verification/requests",
                {"documents": docs},
                h["owner"],
            ),
            (
                "PUT",
                f"/v1/organizations/{org_id}/factory",
                {
                    "version": version,
                    "name": "Renamed during submit",
                    "governorate": "cairo",
                    "wa_phone": phone,
                    "kind": "distributor",
                    "coverage_all": True,
                },
                h["owner"],
            ),
        )
    finally:
        await _clean(users)
    async with rig.observer.connect() as conn:
        name = await conn.scalar(
            sa.text("SELECT name FROM factories WHERE org_id = :o"), {"o": org_id}
        )
        snapshot = await conn.scalar(
            sa.text(
                "SELECT profile_snapshot->>'name' FROM verification_requests"
                " WHERE organization_id = :o"
            ),
            {"o": org_id},
        )
    assert pair in (
        tuple(sorted([201, (409, "verification_field_locked")], key=str)),
        tuple(sorted([200, 201], key=str)),
    ), pair
    assert snapshot == name
