"""Phase 4, Step 4.4: the database proves the grant invariant (T-3) and the
request rules, against direct SQL; and M4 migrates verified factories.

Technical design 3.3, "Why this holds, including against direct SQL": every
row of that table is one test here. M4's own downgrade() and upgrade() run
inside the test's rolled-back transaction, as in the M1 tests.
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from packly.core.audit import ALLOWED_METADATA
from packly.modules.verification import requirements as req

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "d5e1a7c3f9b4_verification.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("m4_for_test", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m4 = _load()


async def _run(db_session, fn):
    conn = await db_session.connection()

    def go(sync_conn):
        with Operations.context(MigrationContext.configure(connection=sync_conn)):
            fn()

    await conn.run_sync(go)


async def _org(db, org_type="factory", verified=False) -> uuid.UUID:
    org_id = uuid.uuid4()
    await db.execute(
        sa.text(
            "INSERT INTO organizations (id, name, type, verified, created_at, updated_at)"
            " VALUES (:i, :n, :t, :v, now(), now())"
        ),
        {"i": org_id, "n": f"Org {org_id.hex[:6]}", "t": org_type, "v": verified},
    )
    return org_id


async def _grant(db, org_id, *, seq=1, active=True) -> uuid.UUID:
    grant_id = uuid.uuid4()
    await db.execute(
        sa.text(
            "INSERT INTO verification_grants (id, organization_id, kind, granted_seq,"
            " active, revoked_at, revoke_reason, revoked_seq)"
            " VALUES (:g, :o, 'migrated', :s, :a,"
            "  CASE WHEN :a THEN NULL ELSE now() END,"
            "  CASE WHEN :a THEN NULL ELSE 'fraud' END,"
            "  CASE WHEN :a THEN NULL ELSE :s + 1 END)"
        ),
        {"g": grant_id, "o": org_id, "s": seq, "a": active},
    )
    return grant_id


async def _verified(db) -> tuple[uuid.UUID, uuid.UUID]:
    org_id = await _org(db)
    grant_id = await _grant(db, org_id)
    await db.execute(
        sa.text(
            "UPDATE organizations SET verified = true, verification_grant_id = :g"
            " WHERE id = :o"
        ),
        {"g": grant_id, "o": org_id},
    )
    return org_id, grant_id


async def _refused(db, sql: str, params: dict, match: str) -> None:
    async with db.begin_nested() as nested:
        with pytest.raises(sa.exc.DBAPIError, match=match):
            await db.execute(sa.text(sql), params)
        await nested.rollback()


# ───────────────────────── the grant invariant ─────────────────────────


async def test_a_bare_flag_cannot_verify_a_factory(db_session):
    org_id = await _org(db_session)
    await _refused(
        db_session,
        "UPDATE organizations SET verified = true WHERE id = :o",
        {"o": org_id},
        "factory_verified_iff_grant",
    )


async def test_a_pointer_without_the_flag_is_refused(db_session):
    org_id = await _org(db_session)
    grant_id = await _grant(db_session, org_id)
    await _refused(
        db_session,
        "UPDATE organizations SET verification_grant_id = :g WHERE id = :o",
        {"g": grant_id, "o": org_id},
        "factory_verified_iff_grant",
    )


async def test_another_orgs_grant_cannot_be_used(db_session):
    _, theirs = await _verified(db_session)
    mine = await _org(db_session)
    await _refused(
        db_session,
        "UPDATE organizations SET verified = true, verification_grant_id = :g"
        " WHERE id = :o",
        {"g": theirs, "o": mine},
        "fk_organizations_verification_grant",
    )


async def test_a_revoked_grant_cannot_be_pointed_at(db_session):
    org_id = await _org(db_session)
    revoked = await _grant(db_session, org_id, active=False)
    await _refused(
        db_session,
        "UPDATE organizations SET verified = true, verification_grant_id = :g"
        " WHERE id = :o",
        {"g": revoked, "o": org_id},
        "fk_organizations_verification_grant",
    )


async def test_a_grant_in_use_cannot_be_revoked_or_deleted(db_session):
    _, grant_id = await _verified(db_session)
    await _refused(
        db_session,
        "UPDATE verification_grants SET active = false, revoked_at = now(),"
        " revoke_reason = 'fraud', revoked_seq = 2 WHERE id = :g",
        {"g": grant_id},
        "fk_organizations_verification_grant",
    )
    await _refused(
        db_session,
        "DELETE FROM verification_grants WHERE id = :g",
        {"g": grant_id},
        "fk_organizations_verification_grant",
    )


@pytest.mark.parametrize(
    ("sql", "match"),
    [
        (
            "UPDATE verification_grants SET revoked_at = now() WHERE id = :g",
            "active_iff_not_revoked",
        ),
        (
            "UPDATE verification_grants SET active = false WHERE id = :g",
            "ck_verification_grants",
        ),
        (
            "UPDATE verification_grants SET revoke_reason = 'nope' WHERE id = :g",
            "revoke_reason_known",
        ),
    ],
)
async def test_grant_rows_stay_consistent(db_session, sql, match):
    org_id = await _org(db_session)
    grant_id = await _grant(db_session, org_id)
    await _refused(db_session, sql, {"g": grant_id}, match)


async def test_two_active_grants_are_refused(db_session):
    org_id = await _org(db_session)
    await _grant(db_session, org_id, seq=1)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="one_active"):
            await _grant(db_session, org_id, seq=2)
        await nested.rollback()


async def test_buyers_keep_the_flag_and_cannot_point(db_session):
    buyer = await _org(db_session, "buyer")
    await db_session.execute(
        sa.text("UPDATE organizations SET verified = true WHERE id = :o"), {"o": buyer}
    )
    _, grant_id = await _verified(db_session)
    await _refused(
        db_session,
        "UPDATE organizations SET verification_grant_id = :g WHERE id = :o",
        {"g": grant_id, "o": buyer},
        "grant_only_for_factories|fk_organizations",
    )


async def test_override_needs_a_note_and_review_a_request(db_session):
    org_id = await _org(db_session)
    await _refused(
        db_session,
        "INSERT INTO verification_grants (id, organization_id, kind, granted_seq)"
        " VALUES (gen_random_uuid(), :o, 'override', 1)",
        {"o": org_id},
        "override_noted",
    )
    await _refused(
        db_session,
        "INSERT INTO verification_grants (id, organization_id, kind, granted_seq)"
        " VALUES (gen_random_uuid(), :o, 'review', 1)",
        {"o": org_id},
        "review_has_request",
    )


# ───────────────────────── requests ─────────────────────────


async def _request(db, org_id, **cols) -> uuid.UUID:
    request_id = uuid.uuid4()
    values = {
        "kind": "review",
        "status": "submitted",
        "reason_codes": [],
        "staff_note": None,
        "internal_note": None,
        "decided": False,
        "seq": None,
    } | cols
    await db.execute(
        sa.text(
            "INSERT INTO verification_requests (id, organization_id, kind, status,"
            " reason_codes, staff_note, internal_note, profile_snapshot, decided_at,"
            " event_seq) VALUES (:i, :o, :kind, :status, CAST(:reason_codes AS"
            " varchar[]), :staff_note, :internal_note, '{}'::jsonb,"
            " CASE WHEN :decided THEN now() ELSE NULL END, :seq)"
        ),
        {"i": request_id, "o": org_id, **values},
    )
    return request_id


@pytest.mark.parametrize(
    ("cols", "match"),
    [
        (
            {
                "kind": "re_review",
                "status": "changes_requested",
                "decided": True,
                "seq": 1,
                "reason_codes": ["missing_page"],
            },
            "re_review_no_changes",
        ),
        ({"status": "rejected", "decided": True, "seq": 1}, "reason_required"),
        (
            {
                "status": "rejected",
                "decided": True,
                "seq": 1,
                "reason_codes": ["document_expired"],
            },
            "reject_reasons_known",
        ),
        (
            {
                "status": "rejected",
                "decided": True,
                "seq": 1,
                "reason_codes": ["other"],
            },
            "other_explained",
        ),
        (
            {
                "status": "approved",
                "decided": True,
                "seq": 1,
                "reason_codes": ["evidence_exception"],
            },
            "exception_noted",
        ),
        ({"status": "approved", "decided": False, "seq": 1}, "decided_when_decided"),
        ({"status": "approved", "decided": True, "seq": None}, "event_when_decided"),
        ({"reason_codes": ["fraud"]}, "reasons_only_when_decided"),
    ],
)
async def test_request_rows_follow_the_rules(db_session, cols, match):
    org_id = await _org(db_session)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match=match):
            await _request(db_session, org_id, **cols)
        await nested.rollback()


async def test_one_open_request_and_unique_event_values(db_session):
    org_id = await _org(db_session)
    await _request(db_session, org_id)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="one_open"):
            await _request(db_session, org_id)
        await nested.rollback()
    other = await _org(db_session)
    kw = {
        "status": "changes_requested",
        "decided": True,
        "seq": 1,
        "reason_codes": ["missing_page"],
    }
    await _request(db_session, other, **kw)
    async with db_session.begin_nested() as nested:
        with pytest.raises(sa.exc.IntegrityError, match="event_seq"):
            await _request(db_session, other, **kw)
        await nested.rollback()


async def test_documents_are_bound_to_the_requests_org(db_session, make_user):
    mine = await _org(db_session)
    theirs = await _org(db_session)
    request_id = await _request(db_session, mine)
    user = await make_user()
    file_id = uuid.uuid4()
    await db_session.execute(
        sa.text(
            "INSERT INTO files (id, organization_id, uploaded_by, filename,"
            " content_type, size_bytes, sha256, status, purpose)"
            " VALUES (:f, :o, :u, 'x.pdf', 'application/pdf', 10, :h, 'active',"
            " 'verification')"
        ),
        {"f": file_id, "o": theirs, "u": user.id, "h": "0" * 64},
    )
    for org in (mine, theirs):
        async with db_session.begin_nested() as nested:
            with pytest.raises(sa.exc.IntegrityError, match="fk_verification_request"):
                await db_session.execute(
                    sa.text(
                        "INSERT INTO verification_request_documents (request_id,"
                        " organization_id, file_id, document_type)"
                        " VALUES (:r, :o, :f, 'tax_card')"
                    ),
                    {"r": request_id, "o": org, "f": file_id},
                )
            await nested.rollback()


# ───────────────────────── code and migration agree ─────────────────────────


def test_code_lists_match_the_migration():
    assert req.DOCUMENT_TYPES == m4.DOCUMENT_TYPES
    assert req.CHANGE_REASONS == m4.CHANGE_REASONS
    assert req.REJECT_REASONS == m4.REJECT_REASONS
    assert req.REVOKE_REASONS == m4.REVOKE_REASONS
    assert (req.RE_REVIEW_REJECTED,) == m4.SYSTEM_REVOKE_REASONS
    assert (req.EVIDENCE_EXCEPTION,) == m4.APPROVE_REASONS
    for action, keys in m4.AUDIT_METADATA.items():
        assert ALLOWED_METADATA[action] == frozenset(keys)


# ───────────────────────── M4 on existing data ─────────────────────────


async def test_m4_gives_verified_factories_a_migrated_grant(db_session):
    existing = await db_session.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM verification_requests)"
            " OR EXISTS (SELECT 1 FROM verification_grants"
            "   WHERE kind <> 'migrated' OR NOT active)"
        )
    )
    if existing:
        pytest.skip("test DB holds committed verification data; downgrade refuses")
    await _run(db_session, m4.downgrade)
    verified_factory = await _org(db_session, "factory", verified=True)
    plain_factory = await _org(db_session, "factory", verified=False)
    verified_buyer = await _org(db_session, "buyer", verified=True)
    await _run(db_session, m4.upgrade)

    rows = {
        r.id: r
        for r in (
            await db_session.execute(
                sa.text(
                    "SELECT o.id, o.verified, o.verification_seq, g.kind,"
                    " g.granted_seq, g.active FROM organizations o"
                    " LEFT JOIN verification_grants g ON g.id = o.verification_grant_id"
                    " WHERE o.id IN (:a, :b, :c)"
                ),
                {"a": verified_factory, "b": plain_factory, "c": verified_buyer},
            )
        ).all()
    }
    vf = rows[verified_factory]
    assert (vf.verified, vf.kind, vf.granted_seq, vf.active, vf.verification_seq) == (
        True,
        "migrated",
        1,
        True,
        1,
    )
    pf = rows[plain_factory]
    assert (pf.verified, pf.kind, pf.verification_seq) == (False, None, 0)
    vb = rows[verified_buyer]
    assert (vb.verified, vb.kind, vb.verification_seq) == (True, None, 0)


async def test_m4_downgrade_refuses_once_history_exists(db_session):
    org_id = await _org(db_session)
    await _request(db_session, org_id)
    with pytest.raises(m4.MigrationBlockedError):
        await _run(db_session, m4.downgrade)
