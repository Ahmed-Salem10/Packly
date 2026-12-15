"""Step 2.5.4: ``scripts/e2e_server.py seed-membership`` (design 15.6, U1).

A test-only command that adds ONE member or viewer to an existing buyer or
factory organization in ``packly_e2e``, for the browser tests that need a
second member before invitations exist (Step 2.6). Every guard fails closed
with exit status 3 and changes nothing:

* pure argument checks (no I/O): only ``member``/``viewer``, a UUID, an ASCII
  email address;
* the test guard refuses unsafe TEST targets before any I/O (subprocess with
  fabricated targets);
* against ``packly_e2e`` only (``e2e_db``): unknown, staff or owner-less
  organization, unknown or unverified user, existing member, database not at
  the migration head. Success inserts exactly one membership and no audit
  event.

Nothing under ``src/packly`` imports the command (static check).
"""

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.test_e2e_lifecycle import (
    E2E_URL,
    FAB_PASSWORD,
    FAB_TEST_DB,
    PROJECT_ROOT,
    _guard_env,
    _head,
    _prepare,
    _run,
    e2e,
)

SRC = PROJECT_ROOT / "src" / "packly"


# ───────────────────────── pure argument checks ─────────────────────────
@pytest.mark.parametrize(
    ("org_id", "email", "role", "message"),
    [
        (str(uuid.uuid4()), "a@example.com", "owner", "role"),
        (str(uuid.uuid4()), "a@example.com", "staff", "role"),
        (str(uuid.uuid4()), "a@example.com", "", "role"),
        ("not-a-uuid", "a@example.com", "member", "org"),
        ("", "a@example.com", "member", "org"),
        (str(uuid.uuid4()), "ä@example.com", "member", "email"),
        (str(uuid.uuid4()), "not-an-email", "member", "email"),
    ],
)
def test_seed_arguments_are_refused(org_id, email, role, message):
    with pytest.raises(e2e.E2ERefused, match=message):
        e2e.seed_arguments(org_id, email, role)


def test_seed_arguments_normalize_the_email():
    org = uuid.uuid4()
    assert e2e.seed_arguments(str(org), "  Someone@Example.COM ", "viewer") == (
        org,
        "someone@example.com",
        "viewer",
    )


def test_nothing_in_the_application_imports_the_seed_command():
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "seed_membership" not in text, path
        assert "seed_staff" not in text, path
        assert "seed_unmapped" not in text, path
        assert "seed_verified_factory" not in text, path
        assert "e2e_server" not in text, path


# ───────────────── test guard refusals (subprocess, no I/O) ─────────────────
@pytest.mark.parametrize(
    "overrides",
    [
        {
            "TEST_DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@127.0.0.1:5999/packly"
        },
        {
            "TEST_DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@db.example.invalid:5432/x_test"
        },
        {
            "DATABASE_URL": f"postgresql+asyncpg://u:{FAB_PASSWORD}@127.0.0.1:5999/packly"
        },
        {"APP_ENV": "production"},
    ],
)
@pytest.mark.parametrize(
    "command",
    [
        [
            "seed-membership",
            "--org-id",
            str(uuid.uuid4()),
            "--email",
            "a@example.com",
            "--role",
            "member",
        ],
        ["seed-staff", "--email", "a@example.com", "--role", "member"],
        ["seed-staff-owner", "--email", "a@example.com"],
        ["seed-unmapped", "--text", "x"],
        ["seed-verified-factory", "--org-id", str(uuid.uuid4())],
    ],
    ids=["membership", "staff", "staff-owner", "unmapped", "verified-factory"],
)
def test_seed_refuses_when_the_test_guard_fails(tmp_path, overrides, command):
    env = {k: v for k, v in _guard_env().items() if not k.startswith("TEST_")}
    env.update(
        TEST_DATABASE_URL=FAB_TEST_DB,
        TEST_REDIS_URL="redis://127.0.0.1:6999/0",
        JWT_SECRET_KEY="fake-jwt-not-a-secret-0123456789",
        OTP_SECRET_KEY="fake-otp-not-a-secret-0123456789",
    )
    env.update(overrides)
    result = _run(command, env, tmp_path)
    assert result.returncode == 3
    assert (
        result.stderr == "e2e_server: refused by the test guard (UnsafeTestConfig).\n"
    )
    assert result.stdout == ""
    assert FAB_PASSWORD not in result.stdout + result.stderr


# ───────────────────────── packly_e2e (destructive) ─────────────────────────
@pytest.fixture(scope="module")
def prepared_e2e():
    """``packly_e2e`` recreated once for this module (explicit opt-in)."""
    result = _prepare()
    assert result.returncode == 0, result.stderr
    return E2E_URL


async def _exec(sql: str, **params):
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(sql), params)
            return result.scalar() if result.returns_rows else None
    finally:
        await engine.dispose()


async def _user(*, verified: bool = True) -> tuple[uuid.UUID, str]:
    email = f"seed{uuid.uuid4().hex[:10]}@example.com"
    user_id = uuid.uuid4()
    await _exec(
        "INSERT INTO users (id, phone, name, email, email_verified_at,"
        " created_at, updated_at) VALUES (:i, NULL, 'Seed', :e, :v, now(), now())",
        i=user_id,
        e=email,
        v=datetime.now(UTC) if verified else None,
    )
    return user_id, email


async def _org(org_type: str = "buyer", *, owner: uuid.UUID | None = None) -> uuid.UUID:
    if org_type == "staff":
        existing = await _exec("SELECT id FROM organizations WHERE type = 'staff'")
        if existing is not None:
            return existing
    org_id = uuid.uuid4()
    await _exec(
        "INSERT INTO organizations (id, name, type, verified, created_at, updated_at)"
        " VALUES (:i, 'Seed org', :t, false, now(), now())",
        i=org_id,
        t=org_type,
    )
    if owner is not None:
        await _member(org_id, owner, "owner")
    return org_id


async def _member(org_id, user_id, role: str) -> None:
    await _exec(
        "INSERT INTO memberships (id, user_id, organization_id, role, created_at,"
        " updated_at) VALUES (:i, :u, :o, :r, now(), now())",
        i=uuid.uuid4(),
        u=user_id,
        o=org_id,
        r=role,
    )


async def _snapshot() -> tuple:
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    sa.text(
                        "SELECT user_id, organization_id, role FROM memberships"
                        " ORDER BY user_id, organization_id"
                    )
                )
            ).all()
            events = await conn.scalar(sa.text("SELECT count(*) FROM audit_events"))
            return tuple(map(tuple, rows)), events
    finally:
        await engine.dispose()


def _seed(org_id, email: str, role: str = "member"):
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be written: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(
        [
            "seed-membership",
            "--org-id",
            str(org_id),
            "--email",
            email,
            "--role",
            role,
        ],
        _guard_env(),
        PROJECT_ROOT,
    )


def _where() -> str:
    url = sa.engine.make_url(E2E_URL)
    return f"{url.host}:{url.port}/packly_e2e"


@pytest.mark.e2e_db
@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_seed_adds_exactly_one_membership_and_no_audit_event(prepared_e2e, role):
    owner, _ = await _user()
    org = await _org(owner=owner)
    user, email = await _user()
    before_rows, before_events = await _snapshot()

    result = _seed(org, email.upper(), role)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == (
        f"e2e_server: seed-membership on {_where()}\ne2e_server: 1 membership seeded\n"
    )
    assert email not in result.stderr and str(user) not in result.stderr
    after_rows, after_events = await _snapshot()
    assert set(after_rows) - set(before_rows) == {(user, org, role)}
    assert len(after_rows) == len(before_rows) + 1
    assert after_events == before_events


@pytest.mark.e2e_db
async def test_seed_refusals_change_nothing(prepared_e2e):
    owner, owner_email = await _user()
    org = await _org(owner=owner)
    staff_owner, _ = await _user()
    staff = await _org("staff")
    await _member(staff, staff_owner, "owner")
    ownerless = await _org()
    _, unverified_email = await _user(verified=False)
    member, member_email = await _user()
    await _member(org, member, "member")
    _, fresh_email = await _user()

    cases = [
        (uuid.uuid4(), fresh_email, "organization not found"),
        (staff, fresh_email, "not a buyer or factory"),
        (ownerless, fresh_email, "no owner"),
        (org, "nobody-" + uuid.uuid4().hex[:8] + "@example.com", "no verified user"),
        (org, unverified_email, "no verified user"),
        (org, member_email, "already a member"),
        (org, owner_email, "already a member"),
    ]
    before = await _snapshot()
    for org_id, email, message in cases:
        result = _seed(org_id, email)
        assert result.returncode == 3, (message, result.stderr)
        assert message in result.stderr, result.stderr
        assert email not in result.stderr
        assert "seeded" not in result.stderr
        assert await _snapshot() == before


@pytest.mark.e2e_db
async def test_seed_refuses_a_database_not_at_head(prepared_e2e):
    owner, _ = await _user()
    org = await _org(owner=owner)
    _, email = await _user()
    head = _head()
    before = await _snapshot()
    await _exec("UPDATE alembic_version SET version_num = 'not_the_head'")
    try:
        result = _seed(org, email)
    finally:
        await _exec("UPDATE alembic_version SET version_num = :h", h=head)
    assert result.returncode == 3
    assert "migration head" in result.stderr
    assert await _snapshot() == before
    assert await _exec("SELECT version_num FROM alembic_version") == head


# ───────────────────── seed-staff (Step 2.7, S8) ─────────────────────
def _seed_staff(email: str, role: str = "member"):
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be written: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(
        ["seed-staff", "--email", email, "--role", role], _guard_env(), PROJECT_ROOT
    )


async def _staff_rows(user) -> list[tuple]:
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                sa.text(
                    "SELECT o.type, m.role FROM memberships m"
                    " JOIN organizations o ON o.id = m.organization_id"
                    " WHERE m.user_id = :u"
                ),
                {"u": user},
            )
            return [tuple(r) for r in rows.all()]
    finally:
        await engine.dispose()


@pytest.mark.e2e_db
@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_seed_staff_adds_one_staff_membership(prepared_e2e, role):
    user, email = await _user()
    before_rows, before_events = await _snapshot()

    result = _seed_staff(email, role)

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        f"e2e_server: seed-staff on {_where()}\ne2e_server: 1 staff membership seeded\n"
    )
    assert email not in result.stderr
    assert await _staff_rows(user) == [("staff", role)]
    after_rows, after_events = await _snapshot()
    assert len(after_rows) == len(before_rows) + 1
    assert after_events == before_events
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            staff_orgs = await conn.scalar(
                sa.text("SELECT count(*) FROM organizations WHERE type = 'staff'")
            )
    finally:
        await engine.dispose()
    assert staff_orgs == 1


@pytest.mark.e2e_db
async def test_seed_staff_refusals_change_nothing(prepared_e2e):
    _, unverified_email = await _user(verified=False)
    _, staff_email = await _user()
    assert _seed_staff(staff_email).returncode == 0
    _, fresh_email = await _user()
    cases = [
        (
            "nobody-" + uuid.uuid4().hex[:8] + "@example.com",
            "member",
            "no verified user",
        ),
        (unverified_email, "member", "no verified user"),
        (staff_email, "viewer", "already staff"),
        (fresh_email, "owner", "role"),
    ]
    before = await _snapshot()
    for email, role, message in cases:
        result = _seed_staff(email, role)
        assert result.returncode == 3, (message, result.stderr)
        assert message in result.stderr, result.stderr
        assert "seeded" not in result.stderr
        assert await _snapshot() == before


# ─────────── seed-staff-owner (Step 4.7: owner-only staff screens) ───────────
def _seed_staff_owner(email: str):
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be written: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(["seed-staff-owner", "--email", email], _guard_env(), PROJECT_ROOT)


@pytest.mark.e2e_db
async def test_seed_staff_owner_adds_one_staff_owner(prepared_e2e):
    user, email = await _user()
    before_rows, before_events = await _snapshot()

    result = _seed_staff_owner(email)

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        f"e2e_server: seed-staff-owner on {_where()}\ne2e_server: 1 staff owner seeded\n"
    )
    assert email not in result.stderr
    assert await _staff_rows(user) == [("staff", "owner")]
    after_rows, after_events = await _snapshot()
    assert len(after_rows) == len(before_rows) + 1
    assert after_events == before_events


@pytest.mark.e2e_db
async def test_seed_staff_owner_refusals_change_nothing(prepared_e2e):
    _, unverified_email = await _user(verified=False)
    _, staff_email = await _user()
    assert _seed_staff(staff_email).returncode == 0
    cases = [
        ("nobody-" + uuid.uuid4().hex[:8] + "@example.com", "no verified user"),
        (unverified_email, "no verified user"),
        (staff_email, "already staff"),
        ("ä@example.com", "email"),
    ]
    before = await _snapshot()
    for email, message in cases:
        result = _seed_staff_owner(email)
        assert result.returncode == 3, (message, result.stderr)
        assert message in result.stderr, result.stderr
        assert "seeded" not in result.stderr
        assert await _snapshot() == before


def test_cli_lives_only_in_scripts():
    script = Path(e2e.__file__)
    assert script.parent.name == "scripts"
    assert "seed-membership" in script.read_text(encoding="utf-8")


# ───────────────── seed-unmapped (Step 4.7: staff unmapped screen) ─────────────────
def _seed_unmapped(text: str):
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be written: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(["seed-unmapped", "--text", text], _guard_env(), PROJECT_ROOT)


async def _unmapped_rows(text: str) -> list[tuple]:
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                sa.text(
                    "SELECT l.source_table, l.source_column, l.result,"
                    " f.org_id, f.governorate_id"
                    " FROM catalog_legacy_values l JOIN factories f ON f.id = l.row_id"
                    " WHERE l.original_text = :t"
                ),
                {"t": text},
            )
            return [tuple(r) for r in rows.all()]
    finally:
        await engine.dispose()


@pytest.mark.e2e_db
async def test_seed_unmapped_adds_one_unclaimed_legacy_value(prepared_e2e):
    text = "محافظة قديمة " + uuid.uuid4().hex[:6]
    _, before_events = await _snapshot()

    result = _seed_unmapped(text)

    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        f"e2e_server: seed-unmapped on {_where()}\ne2e_server: 1 unmapped value seeded\n"
    )
    # An unclaimed factory without a governorate: the M2 migration's shape.
    assert await _unmapped_rows(text) == [
        ("factories", "governorate", "unmatched", None, None)
    ]
    _, after_events = await _snapshot()
    assert after_events == before_events
    # Repeatable within one database (each seed gets its own factory phone).
    again = _seed_unmapped(text + " 2")
    assert again.returncode == 0, again.stderr


@pytest.mark.e2e_db
async def test_seed_unmapped_refuses_empty_text(prepared_e2e):
    before = await _snapshot()
    result = _seed_unmapped("   ")
    assert result.returncode == 3, result.stderr
    assert "--text" in result.stderr
    assert "seeded" not in result.stderr
    assert await _snapshot() == before


# ───────── seed-verified-factory (Phase 5, Step 5.2: invite a verified factory) ─────────
def _seed_verified(org_id: str):
    if os.environ.get("PACKLY_RUN_E2E_DB_TESTS") != "1":
        pytest.fail("packly_e2e would be written: set PACKLY_RUN_E2E_DB_TESTS=1")
    return _run(
        ["seed-verified-factory", "--org-id", org_id], _guard_env(), PROJECT_ROOT
    )


async def _vf_sql(statement: str, **params):
    engine = create_async_engine(E2E_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(sa.text(statement), params)
            return result.first() if result.returns_rows else None
    finally:
        await engine.dispose()


async def _vf_org(kind: str, *, profile: bool) -> uuid.UUID:
    org_id = uuid.uuid4()
    await _vf_sql(
        "INSERT INTO organizations (id, name, type) VALUES (:i, :n, :t)",
        i=org_id,
        n=f"Seed {org_id.hex[:6]}",
        t=kind,
    )
    if profile:
        await _vf_sql(
            "INSERT INTO factories (id, org_id, name, wa_phone, kind)"
            " VALUES (gen_random_uuid(), :o, 'Seeded', :p, 'factory')",
            o=org_id,
            p=f"+2010{org_id.int % 10**8:08d}",
        )
    return org_id


@pytest.mark.e2e_db
async def test_seed_verified_factory(prepared_e2e):
    org_id = await _vf_org("factory", profile=True)
    result = _seed_verified(str(org_id))
    assert result.returncode == 0, result.stderr
    assert result.stderr == (
        f"e2e_server: seed-verified-factory on {_where()}\n"
        "e2e_server: 1 factory verified\n"
    )
    row = await _vf_sql(
        "SELECT o.verified, g.kind, g.active, f.rfq_listing FROM organizations o"
        " JOIN verification_grants g ON g.id = o.verification_grant_id"
        " JOIN factories f ON f.org_id = o.id WHERE o.id = :o",
        o=org_id,
    )
    assert tuple(row) == (True, "migrated", True, True)
    again = _seed_verified(str(org_id))
    assert again.returncode == 3 and "already verified" in again.stderr


@pytest.mark.e2e_db
@pytest.mark.parametrize(("kind", "profile"), [("buyer", False), ("factory", False)])
async def test_seed_verified_factory_refuses(prepared_e2e, kind, profile):
    org_id = await _vf_org(kind, profile=profile)
    result = _seed_verified(str(org_id))
    assert result.returncode == 3, result.stderr
    assert "not a factory with a profile" in result.stderr
    assert "verified\n" not in result.stderr
    result = _seed_verified("not-a-uuid")
    assert result.returncode == 3 and "--org-id" in result.stderr
