"""Shared actors and helpers for the Phase 5 tests.

Buyer organization ``b`` (owner, member, viewer), a second buyer ``c``
(owner), factory organizations ``f`` (owner, member, viewer) and ``g``
(owner), a user without membership and a staff owner. Everything lives in
the test's rolled-back transaction; the per-user Redis quota keys the tests
create are deleted afterwards.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import pytest
from sqlalchemy import select, text

from packly.core.redis import redis_client
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.catalog.vocabulary.models import VocabularyValue
from packly.modules.identity.models import Memberships, MembershipType, OrgType
from packly.modules.identity.sessions import SessionService
from tests.identity.auth_helpers import bearer
from tests.phase4.conftest import org

PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


@dataclass
class Actors:
    users: dict[str, uuid.UUID]
    tokens: dict[str, str]
    orgs: dict[str, uuid.UUID]

    def h(self, who: str, **extra: str) -> dict[str, str]:
        base = {} if who == "anonymous" else bearer(self.tokens[who])
        return base | extra

    def key(self, who: str) -> dict[str, str]:
        """Auth plus a fresh Idempotency-Key."""
        return self.h(who) | {"Idempotency-Key": uuid.uuid4().hex}


PLACEMENT: dict[str, tuple[str, MembershipType] | None] = {
    "b_owner": ("b", MembershipType.owner),
    "b_member": ("b", MembershipType.member),
    "b_viewer": ("b", MembershipType.viewer),
    "c_owner": ("c", MembershipType.owner),
    "f_owner": ("f", MembershipType.owner),
    "f_member": ("f", MembershipType.member),
    "f_viewer": ("f", MembershipType.viewer),
    "g_owner": ("g", MembershipType.owner),
    "staff_owner": ("staff", MembershipType.owner),
    "nobody": None,
}


@pytest.fixture
async def actors(db_session, make_user) -> AsyncIterator[Actors]:
    suffix = uuid.uuid4().hex[:6]
    orgs = {
        "b": await org(db_session, f"Buyer B {suffix}", OrgType.buyer),
        "c": await org(db_session, f"Buyer C {suffix}", OrgType.buyer),
        "f": await org(db_session, f"Factory F {suffix}", OrgType.factory),
        "g": await org(db_session, f"Factory G {suffix}", OrgType.factory),
        "staff": await org(db_session, "Packly staff", OrgType.staff),
    }
    users: dict[str, uuid.UUID] = {}
    for name, place in PLACEMENT.items():
        user = await make_user()
        users[name] = user.id
        if place is not None:
            db_session.add(
                Memberships(
                    user_id=user.id, organization_id=orgs[place[0]], role=place[1]
                )
            )
    await db_session.commit()
    tokens = {
        name: (await SessionService(db_session).login(uid)).access_token
        for name, uid in users.items()
    }
    actors = Actors(users, tokens, orgs)
    yield actors
    keys = []
    for uid in list(users.values()) + list(orgs.values()):
        async for k in redis_client.scan_iter(match=f"ul:*:{uid}:*"):
            keys.append(k)
    if keys:
        await redis_client.delete(*keys)


@pytest.fixture
async def vocab(db_session) -> dict[str, uuid.UUID]:
    """``list:code`` → value id for the seeded vocabulary."""
    rows = await db_session.execute(
        select(VocabularyValue.list_name, VocabularyValue.code, VocabularyValue.id)
    )
    return {f"{lst}:{code}": vid for lst, code, vid in rows}


@pytest.fixture
def storage(tmp_path):
    backend = LocalFileStorage(tmp_path / "files")
    set_storage(backend)
    yield backend
    set_storage(None)


def item_body(vocab, **overrides) -> dict:
    data = {
        "name": "Pizza box 30 cm",
        "packaging_type_id": str(vocab["packaging_type:box"]),
        "product_type_id": str(vocab["product_type:pizza_box"]),
        "quantity": "1000",
        "unit": "piece",
        "length_mm": 300,
        "width_mm": 300,
        "height_mm": 40,
        "material_id": str(vocab["material:corrugated"]),
        "printing_method_id": str(vocab["printing_method:flexo"]),
        "colors_count": 2,
        "finish_ids": [str(vocab["finish:foil_stamping"])],
        "quality_requirements": "Food safe",
        "notes": None,
        "attributes": [{"name": "Flute", "value": "E"}],
    }
    data.update(overrides)
    return data


def future(hours: float = 48) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def rfq_body(vocab, **overrides) -> dict:
    deadline = datetime.now(UTC) + timedelta(days=3)
    data = {
        "title": "Pizza boxes for spring",
        "description": "Three sizes",
        "packaging_type_id": str(vocab["packaging_type:box"]),
        "delivery_governorate_id": str(vocab["governorate:cairo"]),
        "delivery_address": "Nasr City",
        "target_delivery_date": (deadline + timedelta(days=20)).date().isoformat(),
        "quote_deadline": deadline.isoformat(),
        "items": [item_body(vocab)],
        "attachments": [],
    }
    data.update(overrides)
    return data


def base(actors, org="b") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/rfqs"


async def create_rfq(client, actors, vocab, who="b_member", org="b", **overrides):
    r = await client.post(
        base(actors, org), json=rfq_body(vocab, **overrides), headers=actors.key(who)
    )
    assert r.status_code == 201, r.text
    return r.json()


async def publish_rfq(client, actors, rfq, who="b_owner", org="b") -> dict:
    r = await client.post(
        f"{base(actors, org)}/{rfq['id']}/publish",
        json={"version": rfq["version"]},
        headers=actors.h(who),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def published_rfq(client, actors, vocab, **overrides) -> dict:
    return await publish_rfq(
        client, actors, await create_rfq(client, actors, vocab, **overrides)
    )


async def upload(client, actors, *, who="b_member", org="b", purpose="rfq", body=PDF):
    headers = actors.h(who) | {
        "Content-Type": "application/octet-stream",
        "X-File-Name": quote("spec.pdf", safe=""),
    }
    if purpose:
        headers["X-File-Purpose"] = purpose
    r = await client.post(
        f"/v1/organizations/{actors.orgs[org]}/files", content=body, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()


async def make_due(db, rfq_id: str, seconds_ago: int = 60) -> None:
    """Move a published RFQ's deadline into the past, bypassing the freeze
    trigger the only legitimate way a test can: as the table owner with the
    trigger disabled inside the test's own transaction (never in services).
    The CHECK ``quote_deadline > published_at`` still holds."""
    await db.execute(text("ALTER TABLE rfqs DISABLE TRIGGER rfqs_freeze"))
    await db.execute(
        text(
            "UPDATE rfqs SET published_at = clock_timestamp() - interval '2 hours',"
            " quote_deadline = clock_timestamp() - make_interval(secs => :s)"
            " WHERE id = :i"
        ),
        {"i": uuid.UUID(rfq_id), "s": seconds_ago},
    )
    await db.execute(text("ALTER TABLE rfqs ENABLE TRIGGER rfqs_freeze"))
    # Release the savepoint: a refused request rolls back to the last one.
    await db.commit()


# ───────────────────────── Step 5.2 helpers ─────────────────────────


async def make_factory(
    db, org_id: uuid.UUID, vocab, *, verified=True, listed=True, active=True
) -> uuid.UUID:
    """A factory profile for ``org_id``; ``verified`` points the organization
    at an active grant (the only way the CHECK allows it, Phase 4)."""
    from packly.modules.catalog.models import Factory, FactoryKind

    factory = Factory(
        org_id=org_id,
        name=f"Profile {org_id.hex[:6]}",
        wa_phone="+2010" + str(uuid.uuid4().int)[:8],
        kind=FactoryKind.factory,
        governorate_id=vocab["governorate:cairo"],
        active=active,
        rfq_listing=listed,
    )
    db.add(factory)
    await db.flush()
    if verified:
        grant_id = uuid.uuid4()
        await db.execute(
            text(
                "INSERT INTO verification_grants (id, organization_id, kind,"
                " granted_seq, active) VALUES (:g, :o, 'migrated', 1, true)"
            ),
            {"g": grant_id, "o": org_id},
        )
        await db.execute(
            text(
                "UPDATE organizations SET verified = true,"
                " verification_grant_id = :g WHERE id = :o"
            ),
            {"g": grant_id, "o": org_id},
        )
    await db.commit()
    return factory.id


def inv_base(actors, rfq_id: str, org="b") -> str:
    return f"{base(actors, org)}/{rfq_id}/invitations"


def fac(actors, org="f") -> str:
    return f"/v1/organizations/{actors.orgs[org]}/rfq-invitations"


async def invite(client, actors, rfq, orgs=("f",), who="b_member") -> list[dict]:
    r = await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(actors.orgs[o]) for o in orgs]},
        headers=actors.key(who),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def accept(client, actors, invitation_id: str, who="f_member", org="f") -> dict:
    r = await client.get(f"{fac(actors, org)}/{invitation_id}", headers=actors.h(who))
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{fac(actors, org)}/{invitation_id}/accept",
        json={"version": r.json()["version"]},
        headers=actors.h(who),
    )
    assert r.status_code == 200, r.text
    return r.json()


def draft_body(rfq: dict, **overrides) -> dict:
    item = rfq["items"][0]
    data = {
        "version": None,
        "currency": "EGP",
        "valid_until": (datetime.now(UTC) + timedelta(days=30)).date().isoformat(),
        "payment_terms": "advance",
        "deposit_percent": None,
        "net_days": None,
        "payment_note": None,
        "delivery_method": "delivered",
        "delivery_days": 14,
        "vat_treatment": "vat_added",
        "tax_rate_percent": "14.00",
        "commercial_notes": "",
        "lines": [
            {
                "rfq_item_id": item["id"],
                "offered_quantity": item["quantity"],
                "unit": item["unit"],
                "unit_price": "2.50",
                "moq": None,
                "lead_days": 10,
                "deviates": False,
                "deviation_note": None,
                "notes": None,
            }
        ],
        "charges": [],
        "attachments": [],
    }
    data.update(overrides)
    return data


async def quoted(client, actors, vocab, db, *, submit=True):
    """A published RFQ of ``b``, ``f`` invited and accepted, a draft saved
    and (by default) submitted by ``f_owner``. Returns (rfq, invitation id,
    quotation read)."""
    await make_factory(db, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    await accept(client, actors, inv["id"])
    r = await client.put(
        f"{fac(actors)}/{inv['id']}/quotation/draft",
        json=draft_body(rfq),
        headers=actors.h("f_member"),
    )
    assert r.status_code == 200, r.text
    q = r.json()
    if submit:
        r = await client.post(
            f"{fac(actors)}/{inv['id']}/quotation/submit",
            json={"version": q["version"]},
            headers=actors.key("f_owner"),
        )
        assert r.status_code == 200, r.text
        q = r.json()
    return rfq, inv["id"], q


# ───────────────────────── Step 5.3 helpers ─────────────────────────


def line(item: dict, price: str = "2.50", **overrides) -> dict:
    data = {
        "rfq_item_id": item["id"],
        "offered_quantity": item["quantity"],
        "unit": item["unit"],
        "unit_price": price,
        "moq": None,
        "lead_days": 10,
        "deviates": False,
        "deviation_note": None,
        "notes": None,
    }
    data.update(overrides)
    return data


async def submit_quote(
    client, actors, inv_id: str, body: dict, org="f", member="f_member", owner="f_owner"
) -> dict:
    """Save ``body`` as the draft (member) and submit it (owner)."""
    url = f"{fac(actors, org)}/{inv_id}/quotation"
    r = await client.get(url, headers=actors.h(member))
    version = r.json()["version"] if r.status_code == 200 else None
    r = await client.put(
        f"{url}/draft", json=body | {"version": version}, headers=actors.h(member)
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{url}/submit",
        json={"version": r.json()["version"]},
        headers=actors.key(owner),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def close_rfq(client, actors, rfq_id: str) -> dict:
    r = await client.get(f"{base(actors)}/{rfq_id}", headers=actors.h("b_owner"))
    r = await client.post(
        f"{base(actors)}/{rfq_id}/close",
        json={"version": r.json()["version"]},
        headers=actors.h("b_owner"),
    )
    assert r.status_code == 200, r.text
    return r.json()


def award_url(actors, rfq_id: str) -> str:
    return f"{base(actors)}/{rfq_id}/award"


async def award(
    client,
    actors,
    rfq_id: str,
    quotation: dict,
    *,
    who="b_owner",
    key=None,
    version=None,
):
    if version is None:
        r = await client.get(f"{base(actors)}/{rfq_id}", headers=actors.h("b_owner"))
        version = r.json()["version"]
    headers = actors.h(who) | {"Idempotency-Key": key or uuid.uuid4().hex}
    return await client.post(
        award_url(actors, rfq_id),
        json={
            "quotation_id": quotation["id"],
            "revision_id": quotation["current_revision"]["id"],
            "version": version,
        },
        headers=headers,
    )


async def two_quotes(client, actors, vocab, db):
    """A published two-item RFQ of ``b``; ``f`` quotes both items with a
    setup charge (VAT 14 %), ``g`` quotes the first item only, with a
    different quantity and a zero price, without VAT (PD5-20, PD5-42).
    Returns (rfq, {org: invitation id}, {org: quotation read})."""
    await make_factory(db, actors.orgs["f"], vocab)
    await make_factory(db, actors.orgs["g"], vocab)
    rfq = await published_rfq(
        client,
        actors,
        vocab,
        items=[item_body(vocab), item_body(vocab, name="Lid", quantity="500")],
    )
    invitations = {
        o: inv["id"]
        for o, inv in zip(
            ("f", "g"), await invite(client, actors, rfq, orgs=("f", "g")), strict=True
        )
    }
    await accept(client, actors, invitations["f"])
    await accept(client, actors, invitations["g"], who="g_owner", org="g")
    a, b = rfq["items"]
    quotes = {
        "f": await submit_quote(
            client,
            actors,
            invitations["f"],
            draft_body(
                rfq,
                lines=[line(a, "2.50"), line(b, "1.00")],
                charges=[{"kind": "setup", "description": None, "amount": "100.00"}],
            ),
        ),
        "g": await submit_quote(
            client,
            actors,
            invitations["g"],
            draft_body(
                rfq,
                vat_treatment="no_vat",
                tax_rate_percent="0",
                delivery_days=7,
                lines=[
                    line(
                        a,
                        "0",
                        offered_quantity="900",
                        deviates=True,
                        deviation_note="Pallet multiple",
                        lead_days=5,
                    )
                ],
            ),
            org="g",
            member="g_owner",
            owner="g_owner",
        ),
    }
    return rfq, invitations, quotes
