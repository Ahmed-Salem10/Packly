"""Step 2.6: real concurrency of invitation mutations (design 5, 10).

Same rig and proof as the member suite (``tests/test_members_concurrency.py``):
two real HTTP requests on their own connections to ``packly_e2e`` with real
commits; a blocker holds the organization row lock until an observer sees
both request backends waiting on the organization ``FOR UPDATE``. Every
invitation mutation takes that lock first, so the outcome must be one of the
serial outcomes, with no 5xx.

Entirely ``e2e_db`` (deselected unless ``PACKLY_RUN_E2E_DB_TESTS=1``); run
locally only with no end-to-end backend running::

    PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_invitations_concurrency.py
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits as ul
from packly.core.redis import redis_client
from packly.modules.identity.invitation_service import MAX_LIVE_PENDING
from packly.modules.identity.models import MembershipType, OrganizationInvitations
from packly.modules.identity.repository import UserRepository
from packly.modules.identity.sessions import SessionService
from tests import test_members_concurrency
from tests.identity.auth_helpers import bearer
from tests.test_members_concurrency import (
    Rig,
    _assert_waiting_on_the_organization_lock,
    _outcome,
    _setup,
    _wait_for_both_on_the_lock,
)

rig = test_members_concurrency.rig  # the shared module fixture

pytestmark = pytest.mark.e2e_db

OWNER = MembershipType.owner
LIST = "/v1/organizations/{org}/invitations"


async def _user(rig: Rig, email: str) -> tuple[uuid.UUID, dict[str, str]]:
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        n = uuid.uuid4().int % 10**8
        user = await UserRepository(db).create_user(
            phone=f"+2012{n:08d}",
            name="Conc invitee",
            email=email,
            email_verified_at=datetime.now(UTC),
        )
        await db.commit()
        token = (await SessionService(db).login(user.id)).access_token
    return user.id, bearer(token)


async def _invite_row(rig: Rig, org_id, email: str, **values) -> uuid.UUID:
    async with AsyncSession(rig.req, expire_on_commit=False) as db:
        row = OrganizationInvitations(
            organization_id=org_id,
            email=email,
            role="member",
            expires_at=datetime.now(UTC) + timedelta(days=7),
            **values,
        )
        db.add(row)
        await db.commit()
        return row.id


async def _race(rig: Rig, org_id, first, second) -> tuple:
    """``first`` and ``second`` are (method, url, json, headers)."""
    async with rig.blocker.connect() as block:
        await block.begin()
        blocker_pid = await block.scalar(sa.text("SELECT pg_backend_pid()"))
        await block.execute(
            sa.text("SELECT id FROM organizations WHERE id = :o FOR UPDATE"),
            {"o": org_id},
        )

        async def _send(call):
            method, url, body, headers = call
            return await rig.client.request(method, url, json=body, headers=headers)

        tasks = [asyncio.create_task(_send(first)), asyncio.create_task(_send(second))]
        try:
            rows = await _wait_for_both_on_the_lock(rig, blocker_pid)
            _assert_waiting_on_the_organization_lock(rows, blocker_pid)
        finally:
            await block.rollback()
        responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)
    for r in responses:
        assert r.status_code < 500, r.text
    return tuple(sorted((_outcome(r) for r in responses), key=str))


async def _count(rig: Rig, sql: str, **params) -> int:
    async with rig.observer.connect() as conn:
        return await conn.scalar(sa.text(sql), params)


async def _cleanup_limits(org_id) -> None:
    await redis_client.delete(
        *ul.keys_for(ul.INVITATION_CREATE_ACTION, org_id, ul.INVITATION_CREATE)
    )


async def test_i1_double_accept_creates_one_membership(rig):
    org_id, _, _ = await _setup(rig, {"O": OWNER})
    email = f"conc{uuid.uuid4().hex[:10]}@example.com"
    user_id, headers = await _user(rig, email)
    inv = await _invite_row(rig, org_id, email)
    call = ("POST", f"/v1/me/invitations/{inv}/accept", None, headers)
    pair = await _race(rig, org_id, call, call)
    assert pair == ((404, "invitation_not_found"), 200) or pair == (
        200,
        (404, "invitation_not_found"),
    ), pair
    assert (
        await _count(
            rig,
            "SELECT count(*) FROM memberships WHERE organization_id = :o AND user_id = :u",
            o=org_id,
            u=user_id,
        )
        == 1
    )
    assert (
        await _count(
            rig,
            "SELECT count(*) FROM audit_events WHERE organization_id = :o"
            " AND action = 'invitation.accepted'",
            o=org_id,
        )
        == 1
    )


async def test_i2_accept_against_cancel_has_one_winner(rig):
    org_id, _, tokens = await _setup(rig, {"O": OWNER})
    email = f"conc{uuid.uuid4().hex[:10]}@example.com"
    user_id, headers = await _user(rig, email)
    inv = await _invite_row(rig, org_id, email)
    accept = ("POST", f"/v1/me/invitations/{inv}/accept", None, headers)
    cancel = (
        "DELETE",
        f"/v1/organizations/{org_id}/invitations/{inv}",
        None,
        bearer(tokens["O"]),
    )
    pair = await _race(rig, org_id, accept, cancel)
    joined = await _count(
        rig,
        "SELECT count(*) FROM memberships WHERE organization_id = :o AND user_id = :u",
        o=org_id,
        u=user_id,
    )
    status = await _count(
        rig,
        "SELECT CASE status WHEN 'accepted' THEN 1 WHEN 'revoked' THEN 2 END"
        " FROM organization_invitations WHERE id = :i",
        i=inv,
    )
    valid = {
        # accept first: the cancel finds nothing pending
        (((404, "invitation_not_found"), 200), 1, 1),
        # cancel first: the accept finds nothing
        (((404, "invitation_not_found"), 204), 0, 2),
    }
    assert (pair, joined, status) in valid, (pair, joined, status)


async def test_i3_two_creations_for_one_address_leave_one_pending(rig):
    org_id, _, tokens = await _setup(rig, {"O": OWNER})
    try:
        body = {"email": f"conc{uuid.uuid4().hex[:10]}@example.com", "role": "member"}
        call = ("POST", LIST.format(org=org_id), body, bearer(tokens["O"]))
        pair = await _race(rig, org_id, call, call)
        assert pair == ((409, "invitation_pending"), 201), pair
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM organization_invitations"
                " WHERE organization_id = :o AND status = 'pending'",
                o=org_id,
            )
            == 1
        )
    finally:
        await _cleanup_limits(org_id)


async def test_i4_the_pending_cap_holds_under_concurrency(rig):
    org_id, _, tokens = await _setup(rig, {"O": OWNER})
    try:
        async with AsyncSession(rig.req) as db:
            now = datetime.now(UTC)
            db.add_all(
                OrganizationInvitations(
                    organization_id=org_id,
                    email=f"cap{i}-{uuid.uuid4().hex[:6]}@example.com",
                    role="member",
                    expires_at=now + timedelta(days=1),
                )
                for i in range(MAX_LIVE_PENDING - 1)
            )
            await db.commit()
        calls = [
            (
                "POST",
                LIST.format(org=org_id),
                {"email": f"conc{uuid.uuid4().hex[:10]}@example.com", "role": "viewer"},
                bearer(tokens["O"]),
            )
            for _ in range(2)
        ]
        pair = await _race(rig, org_id, calls[0], calls[1])
        assert pair == ((409, "pending_invitation_limit"), 201), pair
        assert (
            await _count(
                rig,
                "SELECT count(*) FROM organization_invitations"
                " WHERE organization_id = :o AND status = 'pending'",
                o=org_id,
            )
            == MAX_LIVE_PENDING
        )
    finally:
        await _cleanup_limits(org_id)
