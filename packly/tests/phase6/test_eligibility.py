"""Step 6A.2: the shared eligibility rules (``sourcing/eligibility.py``).

The SQL conditions and the Python predicates of the one rule table must
agree on every combination: a factory passes ``listed_conditions()`` in the
database exactly when ``refusal_reason`` returns ``None``, and the Python
refusal code follows the rule order."""

import itertools
import uuid

from sqlalchemy import select, text

from packly.modules.catalog.models import Factory
from packly.modules.identity.models import Organizations, OrgType
from packly.modules.sourcing import eligibility, invitation_service
from tests.phase4.conftest import org
from tests.phase5.conftest import make_factory


async def test_sql_conditions_and_python_predicates_agree(db_session, vocab):
    tag = f"Parity {uuid.uuid4().hex[:8]}"
    ids = []
    for v, li, a in itertools.product((True, False), repeat=3):
        oid = await org(db_session, f"{tag} {int(v)}{int(li)}{int(a)}", OrgType.factory)
        await make_factory(db_session, oid, vocab, verified=v, listed=li, active=a)
        ids.append(oid)
    # Staff controls: only a subscription that has not ended still passes.
    past, later = "now() - interval '1 minute'", "now() + interval '1 day'"
    for values in (
        "suspended_at = now(), suspension_reason = 'x'",
        "rfq_blocked_at = now(), rfq_block_reason = 'x'",
        f"subscription_ends_at = {past}",
        f"subscription_ends_at = {later}",
    ):
        oid = await org(db_session, f"{tag} controls", OrgType.factory)
        await make_factory(db_session, oid, vocab)
        await db_session.execute(
            text(f"UPDATE organizations SET {values} WHERE id = :i"), {"i": oid}
        )
        ids.append(oid)
    # A factory organization without a profile and a buyer with one are both
    # outside the join's conditions.
    ids.append(await org(db_session, f"{tag} bare", OrgType.factory))
    buyer = await org(db_session, f"{tag} buyer", OrgType.buyer)
    await make_factory(db_session, buyer, vocab, verified=False, listed=True)
    ids.append(buyer)
    await db_session.commit()

    in_sql = set(
        await db_session.scalars(
            select(Organizations.id)
            .join(Factory, Factory.org_id == Organizations.id)
            .where(Organizations.id.in_(ids), *eligibility.listed_conditions())
        )
    )
    orgs = {
        o.id: o
        for o in await db_session.scalars(
            select(Organizations).where(Organizations.id.in_(ids))
        )
    }
    profiles = {
        f.org_id: f
        for f in await db_session.scalars(
            select(Factory).where(Factory.org_id.in_(ids))
        )
    }
    in_python = {
        i
        for i in ids
        if eligibility.refusal_reason(orgs.get(i), profiles.get(i)) is None
    }

    assert in_sql == in_python
    # Verified, listed and active; and the one with a current subscription.
    assert len(in_sql) == 2

    visible = set(
        await db_session.scalars(
            select(Organizations.id)
            .join(Factory, Factory.org_id == Organizations.id)
            .where(Organizations.id.in_(ids), *eligibility.visible_conditions())
        )
    )
    # The directory shows one more: listed and active, but not verified.
    assert visible - in_sql == {
        i
        for i in ids
        if i in profiles
        and eligibility.refusal_reason(orgs[i], profiles[i]) == "not_verified"
        and profiles[i].rfq_listing
        and profiles[i].active
    }
    assert in_sql < visible and len(visible) == 3


def test_rule_order_and_codes():
    assert [rule.code for rule in eligibility.RULES] == [
        "unknown",
        "not_verified",
        "not_listed",
        "suspended",
        "rfq_blocked",
        "subscription_ended",
    ]
    assert eligibility.refusal_reason(None, None) == "unknown"


def test_invite_still_uses_the_same_active_statuses():
    assert invitation_service.ACTIVE == ("pending", "accepted")
    assert eligibility.ACTIVE_INVITATION_STATUSES is invitation_service.ACTIVE
