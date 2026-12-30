"""Step 6A.2 characterization: directory eligibility and invite refusals.

Written before the shared eligibility module exists, to be run first
against the unchanged Phase 5 code. The refactor must then keep every
assertion here true without editing it:

- the per-factory refusal codes and their precedence
  (``unknown`` → ``not_verified`` → ``not_listed``);
- the precedence of whole-request refusals (eligibility → conflict of
  interest → existing invitation → limit), and that a refusal writes nothing;
- which organizations the directory lists, for every combination of
  verified, listed and active, plus non-factory and profile-less ones.
"""

import itertools
import uuid

from sqlalchemy import func, select

from packly.modules.identity.models import Memberships, MembershipType, OrgType
from packly.modules.sourcing import invitation_service
from packly.modules.sourcing.models import RfqInvitation
from tests.phase4.conftest import org
from tests.phase5.conftest import inv_base, invite, make_factory, published_rfq

FLAGS = list(itertools.product((True, False), repeat=3))  # verified, listed, active


def expected_reason(verified: bool, listed: bool, active: bool) -> str | None:
    if not verified:
        return "not_verified"
    if not listed or not active:
        return "not_listed"
    return None


async def matrix(db, vocab) -> tuple[str, dict[tuple[bool, bool, bool], uuid.UUID]]:
    """One factory organization per (verified, listed, active) combination."""
    tag = f"Elig {uuid.uuid4().hex[:8]}"
    made = {}
    for v, li, a in FLAGS:
        oid = await org(db, f"{tag} {int(v)}{int(li)}{int(a)}", OrgType.factory)
        await make_factory(db, oid, vocab, verified=v, listed=li, active=a)
        made[(v, li, a)] = oid
    return tag, made


async def invitations(db, rfq_id: str) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(RfqInvitation)
            .where(RfqInvitation.rfq_id == uuid.UUID(rfq_id))
        )
        or 0
    )


async def post_invite(client, actors, rfq, ids):
    return await client.post(
        inv_base(actors, rfq["id"]),
        json={"factory_org_ids": [str(i) for i in ids]},
        headers=actors.key("b_member"),
    )


# ───────────────────────── per-factory refusal codes ─────────────────────────


async def test_invite_refusal_codes_for_every_combination(
    client, db_session, actors, vocab
):
    _, made = await matrix(db_session, vocab)
    no_profile = await org(db_session, "Elig no profile", OrgType.factory)
    await db_session.commit()
    missing = uuid.uuid4()
    rfq = await published_rfq(client, actors, vocab)
    ids = [*made.values(), no_profile, actors.orgs["c"], missing]

    r = await post_invite(client, actors, rfq, ids)

    assert r.status_code == 409
    assert r.json()["code"] == "factory_not_eligible"
    expected = {
        str(oid): reason
        for flags, oid in made.items()
        if (reason := expected_reason(*flags)) is not None
    }
    # A factory organization without a profile, a buyer organization and an
    # id that is not an organization at all are all "unknown".
    expected |= {str(no_profile): "unknown", str(actors.orgs["c"]): "unknown"}
    expected[str(missing)] = "unknown"
    assert r.json()["details"]["factories"] == expected
    assert await invitations(db_session, rfq["id"]) == 0

    # The only eligible combination is invitable on its own.
    r = await post_invite(client, actors, rfq, [made[(True, True, True)]])
    assert r.status_code == 201, r.text


# ───────────────────────── whole-request precedence ─────────────────────────


async def conflicted(db, actors, org_id: uuid.UUID) -> None:
    """A buyer member (any role counts) who is also a member of ``org_id``."""
    db.add(
        Memberships(
            user_id=actors.users["b_viewer"],
            organization_id=org_id,
            role=MembershipType.viewer,
        )
    )
    await db.commit()


async def test_eligibility_is_checked_before_conflict_of_interest(
    client, db_session, actors, vocab
):
    _, made = await matrix(db_session, vocab)
    eligible, unlisted = made[(True, True, True)], made[(True, False, True)]
    await conflicted(db_session, actors, eligible)
    rfq = await published_rfq(client, actors, vocab)

    r = await post_invite(client, actors, rfq, [eligible, unlisted])

    assert r.status_code == 409 and r.json()["code"] == "factory_not_eligible"
    assert r.json()["details"]["factories"] == {str(unlisted): "not_listed"}
    assert await invitations(db_session, rfq["id"]) == 0


async def test_conflict_of_interest_is_checked_before_existing_invitations(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    await invite(client, actors, rfq, orgs=("f",))
    await conflicted(db_session, actors, actors.orgs["g"])

    r = await post_invite(client, actors, rfq, [actors.orgs["f"], actors.orgs["g"]])

    assert r.status_code == 409 and r.json()["code"] == "conflict_of_interest"
    assert r.json()["details"] == {"organization_ids": [str(actors.orgs["g"])]}
    assert await invitations(db_session, rfq["id"]) == 1


async def test_conflict_details_are_sorted_and_cover_every_conflicted_factory(
    client, db_session, actors, vocab
):
    _, made = await matrix(db_session, vocab)
    eligible = made[(True, True, True)]
    await make_factory(db_session, actors.orgs["f"], vocab)
    await conflicted(db_session, actors, eligible)
    await conflicted(db_session, actors, actors.orgs["f"])
    rfq = await published_rfq(client, actors, vocab)

    r = await post_invite(client, actors, rfq, [eligible, actors.orgs["f"]])

    assert r.status_code == 409 and r.json()["code"] == "conflict_of_interest"
    assert r.json()["details"] == {
        "organization_ids": sorted([str(eligible), str(actors.orgs["f"])])
    }


async def test_existing_invitation_is_checked_before_the_limit(
    client, db_session, actors, vocab, monkeypatch
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    await make_factory(db_session, actors.orgs["g"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    await invite(client, actors, rfq, orgs=("f",))
    monkeypatch.setattr(invitation_service, "MAX_ACTIVE", 1)

    r = await post_invite(client, actors, rfq, [actors.orgs["f"], actors.orgs["g"]])
    assert r.status_code == 409 and r.json()["code"] == "invitation_exists"
    assert r.json()["details"] == {"organization_ids": [str(actors.orgs["f"])]}

    r = await post_invite(client, actors, rfq, [actors.orgs["g"]])
    assert r.status_code == 409 and r.json()["code"] == "invitation_limit"
    assert await invitations(db_session, rfq["id"]) == 1


async def test_a_revoked_invitation_is_not_an_existing_one(
    client, db_session, actors, vocab
):
    await make_factory(db_session, actors.orgs["f"], vocab)
    rfq = await published_rfq(client, actors, vocab)
    inv = (await invite(client, actors, rfq))[0]
    r = await client.post(
        f"{inv_base(actors, rfq['id'])}/{inv['id']}/revoke",
        json={"version": 1, "reason": "invited_by_mistake"},
        headers=actors.h("b_member"),
    )
    assert r.status_code == 200

    r = await post_invite(client, actors, rfq, [actors.orgs["f"]])
    assert r.status_code == 201, r.text


# ───────────────────────── directory eligibility ─────────────────────────


async def test_directory_lists_the_eligible_and_the_unverified(
    client, db_session, actors, vocab
):
    tag, made = await matrix(db_session, vocab)
    await org(db_session, f"{tag} no profile", OrgType.factory)
    await org(db_session, f"{tag} buyer", OrgType.buyer)
    await db_session.commit()

    r = await client.get(
        f"/v1/organizations/{actors.orgs['b']}/factory-directory",
        params={"q": tag, "limit": 50},
        headers=actors.h("b_member"),
    )

    assert r.status_code == 200
    # Shown whether verified or not (2026-12-30), and marked with which it is.
    shown = {e["organization_id"]: e["verified"] for e in r.json()["items"]}
    assert shown == {
        str(oid): verified
        for (verified, listed, active), oid in made.items()
        if listed and active
    }
