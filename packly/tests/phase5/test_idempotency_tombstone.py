"""Step 5.5: seven-day idempotency retention with a permanent tombstone
(PD5-31, PD5-55; TM-32).

OP-06 the cleanup purges the response body of completed keys older than 7
days, in batches, keeps the minimal tombstone and never deletes a row or
touches an in-flight key. OP-08 a late retry with a purged key answers 409
``idempotency_key_expired`` and creates nothing, for E02, E11,
``POST /v1/admin/factories`` and the capability create; the same key with
another body still answers 422 ``idempotency_key_reuse``.
"""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from packly.core.idempotency import IdempotencyKey
from packly.runtime.jobs import maintenance
from tests.characterization.test_char_catalog import _factory_body
from tests.phase4.test_factory_capabilities import cap_body, profile
from tests.phase5.conftest import base, rfq_body


class _Ctx:
    def __init__(self, sessions):
        self.sessions = sessions


async def cleanup(db) -> int:
    sessions = async_sessionmaker(bind=await db.connection(), expire_on_commit=False)
    result = await maintenance.idempotency_cleanup(
        _Ctx(sessions),  # type: ignore[arg-type]
        maintenance.NoPayload(),
    )
    db.expire_all()
    assert result is not None
    return result["purged"]


async def age(db, key: str, days: int = 8) -> None:
    await db.execute(
        sa.text(
            "UPDATE idempotency_keys SET created_at = now() - make_interval(days => :d)"
            " WHERE key = :k"
        ),
        {"d": days, "k": key},
    )


async def row(db, key: str) -> IdempotencyKey:
    found = await db.scalar(
        sa.select(IdempotencyKey)
        .where(IdempotencyKey.key == key)
        .execution_options(populate_existing=True)
    )
    assert found is not None
    return found


# ───────────────────────── OP-06 ─────────────────────────


async def test_cleanup_keeps_a_minimal_tombstone(client, db_session, actors, vocab):
    old, recent = uuid.uuid4().hex, uuid.uuid4().hex
    for key in (old, recent):
        r = await client.post(
            base(actors),
            json=rfq_body(vocab),
            headers=actors.h("b_member") | {"Idempotency-Key": key},
        )
        assert r.status_code == 201
    # An in-flight key: inserted by a request still inside its transaction
    # (status_code NULL), even if old, is never touched.
    flight = uuid.uuid4().hex
    db_session.add(
        IdempotencyKey(
            scope=str(actors.users["b_member"]), key=flight, request_hash="0" * 64
        )
    )
    await db_session.flush()
    await age(db_session, old)
    await age(db_session, flight)
    before = await row(db_session, old)
    kept = (before.id, before.scope, before.request_hash, before.status_code)
    count = await db_session.scalar(sa.select(sa.func.count(IdempotencyKey.id)))

    assert await cleanup(db_session) >= 1
    purged = await row(db_session, old)
    assert purged.response_body is None and purged.response_purged_at is not None
    assert (purged.id, purged.scope, purged.request_hash, purged.status_code) == kept
    fresh = await row(db_session, recent)
    assert fresh.response_body is not None and fresh.response_purged_at is None
    pending = await row(db_session, flight)
    assert pending.status_code is None and pending.response_purged_at is None
    # Rows are never deleted.
    assert await db_session.scalar(sa.select(sa.func.count(IdempotencyKey.id))) == count
    # A second run finds nothing more to purge for this key.
    stamp = purged.response_purged_at
    await cleanup(db_session)
    assert (await row(db_session, old)).response_purged_at == stamp


async def test_cleanup_runs_in_batches(client, db_session, actors, vocab, monkeypatch):
    monkeypatch.setattr(maintenance, "IDEMPOTENCY_BATCH", 2)
    keys = [uuid.uuid4().hex for _ in range(5)]
    for key in keys:
        r = await client.post(
            base(actors),
            json=rfq_body(vocab),
            headers=actors.h("b_member") | {"Idempotency-Key": key},
        )
        assert r.status_code == 201
        await age(db_session, key)
    assert await cleanup(db_session) >= 5
    for key in keys:
        assert (await row(db_session, key)).response_purged_at is not None


# ───────────────────────── OP-08 ─────────────────────────


async def _expired_retry(client, db, key, url, body, headers, count_sql, other_body):
    """The key is purged; a retry is 409 and creates nothing; another body
    with the same key is still 422 idempotency_key_reuse."""
    await age(db, key)
    await cleanup(db)
    count = await db.scalar(sa.text(count_sql))
    r = await client.post(url, json=body, headers=headers | {"Idempotency-Key": key})
    assert r.status_code == 409 and r.json()["code"] == "idempotency_key_expired"
    assert "Idempotent-Replayed" not in r.headers
    assert await db.scalar(sa.text(count_sql)) == count
    r = await client.post(
        url, json=other_body, headers=headers | {"Idempotency-Key": key}
    )
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_reuse"
    assert await db.scalar(sa.text(count_sql)) == count


async def test_late_rfq_create_and_duplicate(client, db_session, actors, vocab):
    url, body, key = base(actors), rfq_body(vocab), uuid.uuid4().hex
    headers = actors.h("b_member")
    r = await client.post(url, json=body, headers=headers | {"Idempotency-Key": key})
    assert r.status_code == 201
    rfq_id = r.json()["id"]
    r = await client.post(url, json=body, headers=headers | {"Idempotency-Key": key})
    assert r.status_code == 201 and r.headers["Idempotent-Replayed"] == "true"
    org = actors.orgs["b"]
    await _expired_retry(
        client,
        db_session,
        key,
        url,
        body,
        headers,
        f"SELECT count(*) FROM rfqs WHERE buyer_org_id = '{org}'",
        rfq_body(vocab, title="Another"),
    )
    # E11: duplicate.
    dup_key = uuid.uuid4().hex
    r = await client.post(
        f"{url}/{rfq_id}/duplicate",
        json={},
        headers=headers | {"Idempotency-Key": dup_key},
    )
    assert r.status_code == 201
    await age(db_session, dup_key)
    await cleanup(db_session)
    count_sql = f"SELECT count(*) FROM rfqs WHERE buyer_org_id = '{org}'"
    count = await db_session.scalar(sa.text(count_sql))
    r = await client.post(
        f"{url}/{rfq_id}/duplicate",
        json={},
        headers=headers | {"Idempotency-Key": dup_key},
    )
    assert r.status_code == 409 and r.json()["code"] == "idempotency_key_expired"
    assert await db_session.scalar(sa.text(count_sql)) == count


async def test_late_factory_create(client, db_session, actors):
    url, body, key = "/v1/admin/factories", _factory_body(), uuid.uuid4().hex
    headers = actors.h("staff_owner")
    r = await client.post(url, json=body, headers=headers | {"Idempotency-Key": key})
    assert r.status_code == 201, r.text
    await _expired_retry(
        client,
        db_session,
        key,
        url,
        body,
        headers,
        "SELECT count(*) FROM factories",
        _factory_body(),
    )


@pytest.mark.parametrize("who", ["f_owner"])
async def test_late_capability_create(client, db_session, actors, who):
    await profile(client, actors)
    url = f"/v1/organizations/{actors.orgs['f']}/factory/capabilities"
    body, key = cap_body(), uuid.uuid4().hex
    headers = actors.h(who)
    r = await client.post(url, json=body, headers=headers | {"Idempotency-Key": key})
    assert r.status_code == 201, r.text
    await _expired_retry(
        client,
        db_session,
        key,
        url,
        body,
        headers,
        "SELECT count(*) FROM capabilities",
        cap_body(summary="Other boxes"),
    )
