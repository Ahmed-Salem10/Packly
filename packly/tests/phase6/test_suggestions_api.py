"""Phase 6A.5, Tier 1: the suggestions route up to its snapshot transaction.

Decision record A-9. Everything that happens before the transaction runs in
the ordinary suite: the flag (E1), access, the limit bounds, the busy
refusal and the quota (E5, E3, E7), the error mapping, the E11 guard, the
batched directory entries and the response field set (D2).

The transaction itself (E6′) begins with a rollback and ``SET TRANSACTION``,
which the ordinary suite's shared savepoint session cannot host (its outer
transaction has already run queries, so PostgreSQL refuses ``SET
TRANSACTION`` with 25001). The successful path, the RFQ states, read-only
proof, the snapshot (T-SNAP), the lifecycle (T-LIFE L1 to L6) and
concurrency run with real sessions in ``test_suggestions_lifecycle.py``
(``e2e_db``).
"""

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import event, insert, select
from sqlalchemy import exc as sa_exc
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.config import get_settings
from packly.core.db import get_db
from packly.core.redis import redis_client
from packly.main import app
from packly.modules.catalog.models import Factory, FactoryValue
from packly.modules.catalog.vocabulary.models import VocabularyValue
from packly.modules.identity.models import Organizations, OrgType
from packly.modules.sourcing import directory_service
from packly.modules.sourcing.matching import service
from packly.modules.sourcing.schemas import (
    DirectoryEntry,
    Suggestion,
    SuggestionItem,
    SuggestionPage,
    SuggestionSummary,
)
from tests.phase5.conftest import base, published_rfq
from tests.phase6.test_matching_sql import (
    ALEX,
    BAG,
    CAKE,
    FOIL,
    GIZA,
    KRAFT,
    LEGACY,
    PET,
    SHOE,
    cap,
    factory,
    item,
    org_of,
    world,
    write_world,
)
from tests.test_config import make_from_dotenv

ZERO = (user_limits.Window("hour", 0, 3600),)


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "factory_suggestions_enabled", True)


@pytest.fixture(autouse=True)
def _no_slot_leak() -> Any:
    assert service.SLOTS.in_use == 0
    yield
    assert service.SLOTS.in_use == 0, "a request left its slot taken"


def url(actors, rfq_id: Any, org: str = "b") -> str:
    return f"{base(actors, org)}/{rfq_id}/factory-suggestions"


def _body(r) -> dict:
    body = r.json()
    body.pop("request_id", None)
    return body


async def _quota_count(user_id: uuid.UUID) -> int:
    (key,) = user_limits.keys_for(service.QUOTA_ACTION, user_id, service.QUOTA)
    return int(await redis_client.get(key) or 0)


# ───────────────────────── E1: the flag ─────────────────────────


def test_the_flag_is_off_by_default_and_read_only_from_its_variable(
    monkeypatch, tmp_path
):
    env = tmp_path / "empty.env"
    env.write_text("", encoding="utf-8")
    monkeypatch.delenv("PACKLY_FACTORY_SUGGESTIONS_ENABLED", raising=False)
    monkeypatch.delenv("FACTORY_SUGGESTIONS_ENABLED", raising=False)
    assert make_from_dotenv(env).factory_suggestions_enabled is False
    monkeypatch.setenv("FACTORY_SUGGESTIONS_ENABLED", "true")  # wrong name
    assert make_from_dotenv(env).factory_suggestions_enabled is False
    monkeypatch.setenv("PACKLY_FACTORY_SUGGESTIONS_ENABLED", "true")
    assert make_from_dotenv(env).factory_suggestions_enabled is True
    monkeypatch.delenv("PACKLY_FACTORY_SUGGESTIONS_ENABLED")
    env.write_text("PACKLY_FACTORY_SUGGESTIONS_ENABLED=true\n", encoding="utf-8")
    assert make_from_dotenv(env).factory_suggestions_enabled is True
    assert get_settings().factory_suggestions_enabled is False  # the test app


async def test_flag_off_answers_like_an_unknown_path_before_authentication(
    client, actors, vocab, db_session
):
    rfq = await published_rfq(client, actors, vocab)
    unknown = await client.get(
        f"{base(actors)}/{rfq['id']}/no-such-route", headers=actors.h("b_member")
    )
    assert unknown.status_code == 404
    sessions: list[str] = []

    async def counting():
        sessions.append("get_db")
        yield db_session

    app.dependency_overrides[get_db] = counting
    for who, rfq_id in (
        ("anonymous", rfq["id"]),
        ("b_member", rfq["id"]),
        ("b_owner", rfq["id"]),
        ("c_owner", rfq["id"]),
        ("b_member", "not-a-uuid"),
    ):
        r = await client.get(url(actors, rfq_id), headers=actors.h(who))
        assert r.status_code == 404, (who, r.text)
        assert _body(r) == _body(unknown), (who, r.text)
        assert "WWW-Authenticate" not in r.headers
    assert sessions == [], "the flag check opened a database session"
    assert await _quota_count(actors.users["b_member"]) == 0


# ───────────────────────── access (flag on) ─────────────────────────


@pytest.mark.usefixtures("flag_on")
async def test_access_matrix_matches_buyer_member(client, actors, vocab):
    rfq = await published_rfq(client, actors, vocab)
    expected = {
        "anonymous": (401, "unauthorized"),
        "b_viewer": (403, "forbidden"),
        "c_owner": (404, "not_found"),
        "f_owner": (404, "not_found"),
        "nobody": (404, "not_found"),
        "staff_owner": (404, "not_found"),
    }
    for who, (status, code) in expected.items():
        r = await client.get(url(actors, rfq["id"]), headers=actors.h(who))
        assert (r.status_code, r.json()["code"]) == (status, code), (who, r.text)
    # A factory organization's own path: BuyerMember refuses it as 404.
    r = await client.get(url(actors, rfq["id"], org="f"), headers=actors.h("f_owner"))
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    for who in expected:
        if who != "anonymous":
            assert await _quota_count(actors.users[who]) == 0, who


@pytest.mark.usefixtures("flag_on")
@pytest.mark.parametrize("limit", ["0", "31", "-1", "x"])
async def test_limit_outside_1_to_30_is_a_validation_error(client, actors, limit):
    r = await client.get(
        url(actors, uuid.uuid4()) + f"?limit={limit}", headers=actors.h("b_member")
    )
    assert (r.status_code, r.json()["code"]) == (422, "validation_error")
    assert await _quota_count(actors.users["b_member"]) == 0


# ───────────────────────── E5 / E7: busy ─────────────────────────


@pytest.mark.usefixtures("flag_on")
async def test_a_full_process_refuses_at_once_without_using_quota(
    client, actors, vocab, monkeypatch
):
    rfq = await published_rfq(client, actors, vocab)
    monkeypatch.setattr(service.SLOTS, "in_use", service.SLOT_LIMIT)
    r = await client.get(url(actors, rfq["id"]), headers=actors.h("b_member"))
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "2"
    assert _body(r) == {
        "code": "suggestions_unavailable",
        "message": "Suggestions are temporarily unavailable. Try again shortly.",
        "details": None,
    }
    assert service.SLOTS.in_use == service.SLOT_LIMIT  # nothing taken or freed
    assert await _quota_count(actors.users["b_member"]) == 0
    monkeypatch.setattr(service.SLOTS, "in_use", 0)


def test_slots_admit_exactly_the_limit_and_refuse_a_double_release():
    slots = service.Slots(2)
    assert [slots.try_take() for _ in range(3)] == [True, True, False]
    slots.release()
    assert slots.try_take() is True
    slots.release()
    slots.release()
    with pytest.raises(RuntimeError, match="released twice"):
        slots.release()
    assert service.SLOT_LIMIT == 2  # E5 (A-9.6)


# ───────────────────────── E3: quota ─────────────────────────


@pytest.mark.usefixtures("flag_on")
async def test_each_admitted_request_counts_once_and_an_exhausted_quota_is_429(
    client, actors, vocab, monkeypatch
):
    rfq = await published_rfq(client, actors, vocab)
    assert service.QUOTA == (user_limits.Window("hour", 60, 3600),)  # A-9.5
    calls: list[uuid.UUID] = []

    async def compute(db, ctx, rfq_id, limit):  # stands in for the snapshot
        calls.append(rfq_id)
        return SuggestionPage(
            rfq_version=1, generated_at="2026-12-16T00:00:00Z", suggestions=[]
        )

    monkeypatch.setattr(service, "_compute", compute)
    member = actors.users["b_member"]
    for n in (1, 2):
        r = await client.get(url(actors, rfq["id"]), headers=actors.h("b_member"))
        assert r.status_code == 200, r.text
        assert await _quota_count(member) == n
    monkeypatch.setattr(service, "QUOTA", ZERO)
    r = await client.get(url(actors, rfq["id"]), headers=actors.h("b_member"))
    assert (r.status_code, r.json()["code"]) == (429, "quota_exceeded")
    assert int(r.headers["Retry-After"]) > 0
    assert len(calls) == 2  # the refused request never reached the database


# ───────────────────────── E7: error mapping ─────────────────────────


class _Orig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _dbapi(sqlstate: str) -> sa_exc.DBAPIError:
    return sa_exc.DBAPIError("SELECT 1", {}, _Orig(sqlstate))


@pytest.mark.usefixtures("flag_on")
@pytest.mark.parametrize(
    ("raised", "status", "code", "retry_after"),
    [
        (_dbapi("57014"), 503, "suggestions_unavailable", "2"),  # statement timeout
        (_dbapi("55P03"), 503, "service_unavailable", None),  # lock timeout
        (OSError("connection reset"), 503, "service_unavailable", None),
        (sa_exc.TimeoutError("pool"), 503, "service_unavailable", None),
        (_dbapi("22012"), 500, "internal_error", None),  # a bug stays a 500
        (RuntimeError("bug"), 500, "internal_error", None),
    ],
    ids=["57014", "55P03", "oserror", "pool-timeout", "other-sqlstate", "bug"],
)
async def test_failures_map_to_the_documented_responses_and_free_the_slot(
    internal_client, actors, vocab, monkeypatch, raised, status, code, retry_after
):
    rfq = await published_rfq(internal_client, actors, vocab)

    async def compute(db, ctx, rfq_id, limit):
        assert service.SLOTS.in_use == 1
        raise raised

    monkeypatch.setattr(service, "_compute", compute)
    r = await internal_client.get(url(actors, rfq["id"]), headers=actors.h("b_member"))
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    assert r.headers.get("Retry-After") == retry_after
    if code == "suggestions_unavailable":
        assert _body(r)["message"] == (
            "Suggestions are temporarily unavailable. Try again shortly."
        )


# ───────────────────────── E11: the guard ─────────────────────────


async def test_the_guard_refuses_a_transaction_that_wrote_and_keeps_its_write(
    db_session: AsyncSession,
):
    org = Organizations(name=f"Guard {uuid.uuid4().hex[:6]}", type=OrgType.buyer)
    db_session.add(org)
    await db_session.flush()  # a write: PostgreSQL assigns a transaction id
    with pytest.raises(service.SnapshotGuardError, match="wrote"):
        await service.begin_snapshot(db_session)
    # Not rolled back: the write is still there.
    assert await db_session.scalar(
        select(Organizations.name).where(Organizations.id == org.id)
    ) == (org.name)


async def test_the_guard_refuses_pending_orm_changes_before_any_query(
    db_session: AsyncSession,
):
    statements: list[str] = []
    sync = db_session.sync_session

    def record(*args: Any) -> None:
        statements.append("sql")

    pending = Organizations(name="Pending", type=OrgType.buyer)
    db_session.add(pending)
    conn = await db_session.connection()
    event.listen(conn.sync_connection, "before_cursor_execute", record)
    try:
        with pytest.raises(service.SnapshotGuardError, match="pending"):
            await service.begin_snapshot(db_session)
    finally:
        event.remove(conn.sync_connection, "before_cursor_execute", record)
    assert statements == []
    assert pending in sync.new
    db_session.expunge(pending)


# ───────────────────────── batched directory entries ─────────────────────────


async def _with_services(db: AsyncSession, factory_org: uuid.UUID) -> None:
    """Two service values on a factory (the directory lists them)."""
    fid = await db.scalar(select(Factory.id).where(Factory.org_id == factory_org))
    values = [uuid.uuid4(), uuid.uuid4()]
    await db.execute(
        insert(VocabularyValue),
        [
            {
                "id": v,
                "list_name": "service",
                "code": f"wsv_{v.hex}",
                "label_ar": f"خدمة {k}",
                "active": k == 0,
            }
            for k, v in enumerate(values)
        ],
    )
    await db.execute(
        insert(FactoryValue),
        [{"factory_id": fid, "value_id": v, "list_name": "service"} for v in values],
    )


async def test_batched_entries_equal_the_directory_entry_field_for_field(
    db_session: AsyncSession,
):
    factories = [
        factory(1, [cap(1), cap(2, materials=(KRAFT, PET, FOIL), sort_order=2)]),
        factory(
            2,
            [
                cap(3, packaging=BAG, product_type=SHOE, archive=LEGACY),
                cap(4, product_type=None, materials=()),
                cap(5, product_type=CAKE, sort_order=-1),
            ],
            governorate=None,
            coverage=(ALEX, GIZA),
        ),
        factory(3, [], coverage_all=True),
        factory(4, [cap(6, offering="service")], unlisted="not_opted_in"),
    ]
    await write_world(
        db_session, world([item()], factories, retired=(PET,), label="entries")
    )
    await _with_services(db_session, org_of(1))
    db_session.expire_all()
    org_ids = [org_of(n) for n in (3, 1, 4, 2)]

    statements: list[str] = []
    conn = await db_session.connection()

    def record(c, cursor, statement, *rest: Any) -> None:
        statements.append(statement)

    event.listen(conn.sync_connection, "before_cursor_execute", record)
    try:
        batched = await service._build_entries(db_session, org_ids)
        many = len(statements)
        statements.clear()
        db_session.expire_all()
        # One factory with capabilities: the eager loads all fire.
        await service._build_entries(db_session, [org_of(1)])
        one = len(statements)
    finally:
        event.remove(conn.sync_connection, "before_cursor_execute", record)
    assert many == one, (many, one)  # the query count does not grow with N

    assert set(batched) == set(org_ids)
    for org_id in org_ids:
        org, prof = (
            await db_session.execute(
                select(Organizations, Factory)
                .join(Factory, Factory.org_id == Organizations.id)
                .where(Organizations.id == org_id)
            )
        ).one()
        single = await directory_service._entry(db_session, org, prof)
        assert batched[org_id].model_dump(mode="json") == single.model_dump(
            mode="json"
        ), org_id
    assert [c.summary for c in batched[org_of(2)].capabilities]  # non-empty
    assert len(batched[org_of(1)].services) == 2
    assert await service._build_entries(db_session, []) == {}


# ───────────────────────── D2: the field set ─────────────────────────


def test_the_response_field_set_is_exactly_the_approved_one():
    assert set(SuggestionPage.model_fields) == {
        "rfq_version",
        "generated_at",
        "suggestions",
    }
    assert set(Suggestion.model_fields) == {"factory", "summary", "items"}
    assert Suggestion.model_fields["factory"].annotation is DirectoryEntry
    assert set(SuggestionSummary.model_fields) == {
        "rfq_items",
        "covered",
        "specified_coverage",
        "untyped_coverage",
        "blank_coverage",
        "confirmed",
        "below_minimum",
        "not_matched",
    }
    assert set(SuggestionItem.model_fields) == {
        "item_id",
        "fit",
        "product_type",
        "material",
        "moq",
    }
    # Nothing that identifies the chosen capability or why a factory is
    # missing (D2 / threat T6), anywhere in the schema.
    text = json.dumps(SuggestionPage.model_json_schema()).lower()
    for forbidden in (
        "offering",
        "capability_id",
        "sort_order",
        "excluded",
        "exclusion",
        "legacy",
        "reason",
        '"rank"',
        "index",
    ):
        assert forbidden not in text, forbidden
