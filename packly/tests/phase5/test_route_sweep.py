"""Phase 5, Step 5.5 hardening: route sweeps over the route inventory
(test plan S-01, S-02, S-05). Every Phase 5 organization route, filled with
the REAL ids of an awarded RFQ (its quotation, revision, invitation, order
and a file), is called:

* on the parties' own organization paths by every non-member: another buyer,
  the losing factory, a factory that was never invited, and every staff role
  → 404 ``not_found`` for every method;
* on the caller's own organization path with the parties' resource ids
  (reads) → 404 ``not_found``.

A positive control first proves the same ids are readable by the parties,
so a 404 here is the access rule, not a wrong id. The list of routes comes
from ``ROUTES`` (characterization), so a new Phase 5 route is swept
automatically.
"""

import uuid

import pytest

from packly.modules.identity.models import Memberships, MembershipType, OrgType
from packly.modules.identity.sessions import SessionService
from tests.characterization.test_char_routes import ROUTES
from tests.phase4.conftest import org
from tests.phase5.test_staff_support import staffed, world  # noqa: F401 (fixture)

# Every swept request sends this request id; the server echoes a valid client
# id into the error body (core/middleware.py), so the whole-body secrets check
# below is deterministic. A server-generated id is 32 random hex characters:
# it contains a given four-digit order number with probability about 4.4e-4
# per response, so over ~420 swept responses the check failed ~17% of runs
# with no leak (root cause captured 2026-12-15: the number appeared only in
# ``request_id``). The id has no digits and is not part of any secret.
SWEEP_REQUEST_ID = "route-sweep"
PHASE5_CLASSES = ("buyer_org_", "factory_org_", "party_org_")
# Phase 5 resources (factory_org_ also covers Phase 4 profile routes).
PHASE5_PATHS = (
    "/rfqs",
    "/rfq-invitations",
    "/orders",
    "/buyer-dashboard",
    "/factory-directory",
    "/rfq-listing",
)
SWEPT = sorted(
    (method, path)
    for (method, path), access in ROUTES.items()
    if access.startswith(PHASE5_CLASSES) and any(p in path for p in PHASE5_PATHS)
)


def _not_found(path: str, body: dict) -> bool:
    """The not-found body. File content routes answer with the download
    code ``file_not_found`` (one query for every missing combination, as the
    Phase 3 files routes do); every other route with ``not_found``."""
    allowed = (
        {"not_found", "file_not_found"} if path.endswith("/content") else {"not_found"}
    )
    return body.get("code") in allowed


def _side(path: str, access: str) -> tuple[str, ...]:
    """The organizations (actor letters) that own the route's resources."""
    if access.startswith("buyer_org_"):
        return ("b",)
    if access.startswith("factory_org_"):
        return ("f",)
    return ("b", "f")  # orders: both parties


def _fill(path: str, org_id: uuid.UUID, ids: dict[str, str]) -> str:
    out = path.replace("{org_id}", str(org_id))
    for name, value in ids.items():
        out = out.replace("{" + name + "}", value)
    assert "{" not in out, out
    return out


@pytest.fixture
async def outsider_factory(db_session, make_user, staffed):  # noqa: F811
    """``staffed`` plus ``h_owner``: owner of a factory never invited."""
    actors = staffed
    h = await org(db_session, f"Factory H {uuid.uuid4().hex[:6]}", OrgType.factory)
    user = await make_user()
    db_session.add(
        Memberships(user_id=user.id, organization_id=h, role=MembershipType.owner)
    )
    await db_session.commit()
    actors.orgs["h"] = h
    actors.users["h_owner"] = user.id
    actors.tokens["h_owner"] = (
        await SessionService(db_session).login(user.id)
    ).access_token
    return actors


async def _ids(client, actors, w) -> dict[str, str]:
    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/rfqs/{w['rfq']['id']}"
        f"/quotations/{w['quotes']['f']['id']}",
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    revision = r.json()["current_revision"]["id"]
    r = await client.get(
        f"/v1/organizations/{actors.orgs['f']}/rfq-invitations",
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200, r.text
    (invitation,) = [
        i["id"] for i in r.json()["items"] if i["rfq_id"] == w["rfq"]["id"]
    ]
    return {
        "rfq_id": w["rfq"]["id"],
        "quotation_id": w["quotes"]["f"]["id"],
        "revision_id": revision,
        "invitation_id": invitation,
        "order_id": w["order_id"],
        "file_id": w["file"]["id"],
        "factory_org_id": str(actors.orgs["f"]),
    }


async def test_every_phase5_route_is_404_for_non_members(
    client, db_session, outsider_factory, vocab, storage
):
    actors = outsider_factory
    w = await world(client, actors, vocab, db_session, storage)
    ids = await _ids(client, actors, w)
    secrets = (w["rfq"]["title"], str(w["order_number"]))
    assert SWEPT, "no Phase 5 route in the inventory"

    # Positive control: the parties read these ids (content routes aside).
    for method, path in SWEPT:
        if method != "GET" or "{file_id}" in path:
            continue
        for side in _side(path, ROUTES[(method, path)]):
            needs_rfq_ids = "{" in path.replace("{org_id}", "")
            if path.endswith("/rfqs") or not needs_rfq_ids:
                continue
            url = _fill(path, actors.orgs[side], ids)
            r = await client.get(url, headers=actors.h(f"{side}_owner"))
            assert r.status_code == 200, (url, r.status_code, r.text)

    outsiders = (
        "c_owner",
        "g_owner",
        "h_owner",
        "nobody",
        "staff_owner",
        "staff_member",
        "staff_viewer",
    )
    calls = 0
    for method, path in SWEPT:
        access = ROUTES[(method, path)]
        for side in _side(path, access):
            # The other party is a non-member of this side's organization too.
            others = ("f_owner",) if side == "b" else ("b_owner",)
            for who in outsiders + others:
                url = _fill(path, actors.orgs[side], ids)
                r = await client.request(
                    method,
                    url,
                    json={},
                    headers=actors.h(
                        who,
                        **{
                            "Idempotency-Key": uuid.uuid4().hex,
                            "X-Request-ID": SWEEP_REQUEST_ID,
                        },
                    ),
                )
                calls += 1
                assert r.status_code == 404, (who, method, url, r.status_code)
                assert _not_found(path, r.json()), (who, method, url, r.text)
                # The only per-request field is the id we chose.
                assert r.json()["request_id"] == SWEEP_REQUEST_ID, (url, r.text)
                assert not any(s in r.text for s in secrets), (who, method, url, r.text)
    assert calls > 300


async def test_secrets_check_is_independent_of_the_request_id(
    client, db_session, outsider_factory, vocab, storage
):
    """Regression for the 2026-12-15 failure: a request id that happens to
    contain the order number makes a non-leaking 404 body fail a whole-body
    substring check. Shows the false positive is confined to ``request_id``
    and that the sweep's fixed id cannot produce it."""
    actors = outsider_factory
    w = await world(client, actors, vocab, db_session, storage)
    order_number = str(w["order_number"])
    url = f"/v1/organizations/{actors.orgs['b']}/orders/{w['order_id']}"

    colliding = f"rid-{order_number}-x"  # what a random hex id did by chance
    r = await client.get(
        url, headers=actors.h("c_owner", **{"X-Request-ID": colliding})
    )
    assert r.status_code == 404
    body = r.json()
    assert body["request_id"] == colliding
    assert order_number in r.text  # the false positive, reproduced on demand
    rest = {k: v for k, v in body.items() if k != "request_id"}
    assert order_number not in str(rest)  # message and details carry nothing

    assert not any(ch.isdigit() for ch in SWEEP_REQUEST_ID)
    assert SWEEP_REQUEST_ID not in w["rfq"]["title"]
    r = await client.get(
        url, headers=actors.h("c_owner", **{"X-Request-ID": SWEEP_REQUEST_ID})
    )
    assert r.json()["request_id"] == SWEEP_REQUEST_ID
    assert order_number not in r.text and w["rfq"]["title"] not in r.text


@pytest.mark.parametrize(
    ("who", "own"), [("c_owner", "c"), ("g_owner", "g"), ("h_owner", "h")]
)
async def test_own_path_never_reaches_another_partys_resources(
    client, db_session, outsider_factory, vocab, storage, who, own
):
    """S-02, S-10: the caller's own organization path with the parties'
    ids: every read that names a resource is 404."""
    actors = outsider_factory
    w = await world(client, actors, vocab, db_session, storage)
    ids = await _ids(client, actors, w)
    swept = 0
    for method, path in SWEPT:
        if method != "GET" or "{" not in path.replace("{org_id}", ""):
            continue
        url = _fill(path, actors.orgs[own], ids)
        r = await client.get(url, headers=actors.h(who))
        swept += 1
        if own == "c" and path.endswith("/factory-directory/{factory_org_id}"):
            # The directory is for every buyer: this one page is no secret.
            assert r.status_code == 200, (who, url, r.status_code)
            continue
        assert r.status_code == 404, (who, url, r.status_code)
        assert _not_found(path, r.json()), (who, url, r.text)
        if "{file_id}" in path:
            # No existence oracle: a random file id answers the same body.
            other = _fill(path, actors.orgs[own], ids | {"file_id": str(uuid.uuid4())})
            again = await client.get(other, headers=actors.h(who))

            def body(resp):  # request_id differs per request
                return {k: v for k, v in resp.json().items() if k != "request_id"}

            assert (again.status_code, body(again)) == (404, body(r)), url
    assert swept >= 12
