"""Step 2.5.2: request-processing precedence and the members flood limit
(design 13.1, 13.3, 13.4; tests P1–P14 in 15.3).

"Zero statements" is proven with two instruments: a ``before_cursor_execute``
listener on the test engine and a ``get_db`` override that records whether it
was entered. The limit is forced to refuse by enabling it with a stubbed
storage, restored afterwards; P14 alone uses the real test Redis with a
dedicated client address whose key is deleted afterwards.
"""

import time
import uuid
from contextlib import contextmanager

import pytest
from fastapi.routing import APIRoute
from limits import WindowStats
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import event, func, select
from starlette.requests import Request

from packly.core.audit import AuditEvents
from packly.core.db import get_db
from packly.core.errors import AppError
from packly.core.ratelimit import MEMBERS_FLOOD_LIMIT, limiter, members_flood_limit
from packly.main import app
from packly.modules.identity.models import Memberships, MembershipType
from packly.modules.identity.sessions import SessionService
from tests.test_organizations import World, _headers, world  # noqa: F401

ORG = "/v1/organizations/{org}"
MEMBER = ORG + "/members/{user}"
TRANSFER = ORG + "/ownership-transfers"


@pytest.fixture
async def team(db_session, world: World, make_user) -> World:  # noqa: F811
    m2 = await make_user()
    db_session.add(
        Memberships(
            user_id=m2.id, organization_id=world.org_a, role=MembershipType.member
        )
    )
    await db_session.commit()
    world.users["m2"] = m2.id
    world.tokens["m2"] = (await SessionService(db_session).login(m2.id)).access_token
    return world


async def _state(db, org_id):
    members = {
        (r.user_id, MembershipType(r.role).value)
        for r in await db.execute(
            select(Memberships.user_id, Memberships.role).where(
                Memberships.organization_id == org_id
            )
        )
    }
    events = await db.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(AuditEvents.organization_id == org_id)
    )
    return members, events


@contextmanager
def _db_instruments(db_session):
    """Counts statements on the test connection and records ``get_db`` entry
    (the override replaces the client fixture's and fails closed)."""
    counts = {"statements": 0, "get_db": 0}
    engine = db_session.bind.sync_engine

    def _count(*args):
        counts["statements"] += 1

    previous = app.dependency_overrides.get(get_db)

    async def _guarded():
        counts["get_db"] += 1
        raise AssertionError("get_db must not be entered")
        yield  # pragma: no cover

    event.listen(engine, "before_cursor_execute", _count)
    app.dependency_overrides[get_db] = _guarded
    try:
        yield counts
    finally:
        event.remove(engine, "before_cursor_execute", _count)
        if previous is not None:
            app.dependency_overrides[get_db] = previous


@contextmanager
def _limit(monkeypatch, *, allowed: bool = True, raises: Exception | None = None):
    """Enable the limiter with a stubbed storage strategy recording hits."""
    calls: list[tuple] = []

    def hit(item, *identifiers, cost=1):
        calls.append(identifiers)
        if raises is not None:
            raise raises
        return allowed

    def stats(item, *identifiers):
        return WindowStats(reset_time=time.time() + 42, remaining=0)

    strategy = limiter.limiter
    monkeypatch.setattr(strategy, "hit", hit)
    monkeypatch.setattr(strategy, "get_window_stats", stats)
    monkeypatch.setattr(limiter, "enabled", True)
    yield calls


def _requests(team: World):
    org = team.org_a
    return [
        ("PATCH", MEMBER.format(org=org, user=team.users["m2"]), {"role": "viewer"}),
        ("DELETE", MEMBER.format(org=org, user=team.users["m2"]), None),
        (
            "POST",
            TRANSFER.format(org=org),
            {"target_user_id": str(team.users["m2"]), "previous_owner": "member"},
        ),
    ]


def _code(r):
    return r.json().get("code")


# ───────────── P1–P3: no database before S3 ─────────────
async def test_p1_malformed_json_is_422_before_anything(
    client, db_session, team, monkeypatch
):
    with _limit(monkeypatch) as hits, _db_instruments(db_session) as counts:
        r = await client.request(
            "PATCH",
            MEMBER.format(org=team.org_a, user=team.users["m2"]),
            content=b'{"role": ',
            headers={**_headers(team, "outsider"), "Content-Type": "application/json"},
        )
    assert (r.status_code, _code(r)) == (422, "validation_error")
    assert counts == {"statements": 0, "get_db": 0}
    assert hits == []


@pytest.mark.parametrize("actor", ["owner", "outsider", "anonymous"])
async def test_p2_rate_limited_is_429_before_anything(
    client, db_session, team, monkeypatch, actor
):
    before = await _state(db_session, team.org_a)
    with (
        _limit(monkeypatch, allowed=False) as hits,
        _db_instruments(db_session) as counts,
    ):
        for method, url, body in _requests(team):
            r = await client.request(
                method, url, json=body, headers=_headers(team, actor)
            )
            assert (r.status_code, _code(r)) == (429, "rate_limited")
            assert 40 <= int(r.headers["Retry-After"]) <= 42
    assert counts == {"statements": 0, "get_db": 0}
    assert len(hits) == 3
    assert all(scope == "members" for scope, _ip in hits)
    assert await _state(db_session, team.org_a) == before


async def test_p3_limit_store_failure_is_503_before_anything(
    client, db_session, team, monkeypatch
):
    with (
        _limit(monkeypatch, raises=RedisConnectionError("down")),
        _db_instruments(db_session) as counts,
    ):
        for method, url, body in _requests(team):
            r = await client.request(
                method, url, json=body, headers=_headers(team, "owner")
            )
            assert (r.status_code, _code(r)) == (503, "service_unavailable")
    assert counts == {"statements": 0, "get_db": 0}


# ───────────── P4–P13: order after the limit (limiter off) ─────────────
async def test_p4_malformed_org_id_anonymous_is_401(client, team):
    r = await client.patch(
        MEMBER.format(org="not-a-uuid", user=team.users["m2"]), json={"role": "viewer"}
    )
    assert (r.status_code, _code(r)) == (401, "unauthorized")


async def test_p5_malformed_org_id_outsider_is_422(client, team):
    r = await client.patch(
        MEMBER.format(org="not-a-uuid", user=team.users["m2"]),
        json={"role": "viewer"},
        headers=_headers(team, "outsider"),
    )
    assert (r.status_code, _code(r)) == (422, "validation_error")


@pytest.mark.parametrize(
    ("actor", "expected"),
    [
        ("outsider", (404, "not_found")),
        ("member", (403, "forbidden")),
        ("owner", (422, "validation_error")),
    ],
)
async def test_p6_p7_p8_unknown_body_field(client, db_session, team, actor, expected):
    before = await _state(db_session, team.org_a)
    r = await client.patch(
        MEMBER.format(org=team.org_a, user=team.users["m2"]),
        json={"role": "viewer", "surprise": True},
        headers=_headers(team, actor),
    )
    assert (r.status_code, _code(r)) == expected
    assert await _state(db_session, team.org_a) == before


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
async def test_p9_malformed_user_id_outsider_is_404(client, team, method):
    r = await client.request(
        method,
        MEMBER.format(org=team.org_a, user="not-a-uuid"),
        json={"role": "viewer"} if method == "PATCH" else None,
        headers=_headers(team, "outsider"),
    )
    assert (r.status_code, _code(r)) == (404, "not_found")


async def test_p10_malformed_user_id_owner_patch_and_member_delete_are_422(
    client, team
):
    patch = await client.patch(
        MEMBER.format(org=team.org_a, user="not-a-uuid"),
        json={"role": "viewer"},
        headers=_headers(team, "owner"),
    )
    delete = await client.delete(
        MEMBER.format(org=team.org_a, user="not-a-uuid"),
        headers=_headers(team, "member"),
    )
    for r in (patch, delete):
        assert (r.status_code, _code(r)) == (422, "validation_error")


async def test_p11_missing_transfer_body(client, team):
    url = TRANSFER.format(org=team.org_a)
    outsider = await client.post(url, headers=_headers(team, "outsider"))
    owner = await client.post(url, headers=_headers(team, "owner"))
    assert (outsider.status_code, _code(outsider)) == (404, "not_found")
    assert (owner.status_code, _code(owner)) == (422, "validation_error")


@pytest.mark.parametrize("previous", ["keep_owner", "member", "viewer"])
async def test_p12_transfer_to_self_is_self_transfer(client, team, previous):
    r = await client.post(
        TRANSFER.format(org=team.org_a),
        json={"target_user_id": str(team.users["owner"]), "previous_owner": previous},
        headers=_headers(team, "owner"),
    )
    assert (r.status_code, _code(r)) == (409, "self_transfer")


async def test_p13_member_delete_of_unknown_valid_id_is_403(client, db_session, team):
    before = await _state(db_session, team.org_a)
    r = await client.delete(
        MEMBER.format(org=team.org_a, user=uuid.uuid4()),
        headers=_headers(team, "member"),
    )
    assert (r.status_code, _code(r)) == (403, "forbidden")
    assert await _state(db_session, team.org_a) == before


# ───────────── P14: registration and the real 30/minute budget ─────────────
def _api_routes(routes, prefix: str = ""):
    """Registered routes, descending into include wrappers (as the inventory
    walk in ``test_char_routes.py`` does)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif getattr(route, "original_router", None) is not None:
            extra = route.include_context.prefix or ""
            yield from _api_routes(route.original_router.routes, prefix + extra)


def _route(method: str, path: str) -> APIRoute:
    for full_path, route in _api_routes(app.routes):
        if full_path == path and method in route.methods:
            return route
    raise AssertionError(f"{method} {path} not registered")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PATCH", "/v1/organizations/{org_id}/members/{user_id}"),
        ("DELETE", "/v1/organizations/{org_id}/members/{user_id}"),
        ("POST", "/v1/organizations/{org_id}/ownership-transfers"),
    ],
)
def test_p14_flood_limit_is_the_first_dependency(method, path):
    assert _route(method, path).dependant.dependencies[0].call is members_flood_limit


def test_p14_list_has_no_flood_limit():
    route = _route("GET", "/v1/organizations/{org_id}/members")
    assert all(d.call is not members_flood_limit for d in route.dependant.dependencies)


async def test_p14_thirty_per_minute_then_429(monkeypatch):
    """Real moving window in the test Redis, under a client address that no
    other test uses; its key is cleared afterwards."""
    ip = f"198.51.100.{uuid.uuid4().int % 250 + 1}"
    key = MEMBERS_FLOOD_LIMIT.key_for("members", ip)
    monkeypatch.setattr(limiter, "enabled", True)
    storage = limiter.limiter.storage

    def _request() -> Request:
        return Request({"type": "http", "headers": [], "client": (ip, 1234)})

    try:
        storage.clear(key)
        for _ in range(30):
            assert await members_flood_limit(_request()) is None
        with pytest.raises(AppError) as info:
            await members_flood_limit(_request())
        assert info.value.status == 429 and info.value.code == "rate_limited"
        assert 1 <= int(info.value.headers["Retry-After"]) <= 60
    finally:
        storage.clear(key)
    assert storage.get_moving_window(key, 30, 60)[1] == 0


async def test_disabled_limiter_never_touches_storage(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("storage touched")

    monkeypatch.setattr(limiter.limiter, "hit", boom)
    monkeypatch.setattr(limiter, "enabled", False)
    request = Request({"type": "http", "headers": [], "client": ("192.0.2.1", 1)})
    assert await members_flood_limit(request) is None
