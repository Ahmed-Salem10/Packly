"""Factory eligibility shared by the directory and invite (Phase 6A, Step 6A.2).

One ordered rule table, so that the directory's SQL filter and invite's
per-factory refusal codes cannot drift apart. Each rule pairs a SQL condition
(over ``organizations`` joined to ``factories``) with the same test in
Python. The first rule that fails gives invite's code:

1. ``unknown``: not a factory organization with a profile;
2. ``not_verified``: the organization is not verified;
3. ``not_listed``: the profile is not opted in, or not active;
4. ``suspended``, ``rfq_blocked``: closed by staff (``modules/accounts``);
5. ``subscription_ended``: its last period ended. A factory with no recorded
   period passes.

A factory passes every rule exactly when a buyer may invite it. The directory
shows more: every rule except ``not_verified`` (``visible_conditions``,
2026-12-30), so an unverified factory is seen, marked as such, and not
invited. The conflict-of-interest (PD5-35) and active-invitation queries
that invite runs are built here too.

The conditions, their order, the refusal codes and the queries are the ones
invite applied inline in Phase 5
(``tests/phase6/test_eligibility_characterization.py`` and
``tests/phase6/test_eligibility.py``).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, final

from sqlalchemy import ColumnElement, Select, func, or_, select

# Internal SQLAlchemy API (not exported publicly, no stability guarantee):
# see ProfileOrganizationIds and tests/phase6/test_eligibility_typing.py.
from sqlalchemy.sql.roles import InElementRole

from packly.modules.catalog.models import Factory
from packly.modules.identity.models import Memberships, Organizations, OrgType
from packly.modules.sourcing.models import RfqInvitation

ACTIVE_INVITATION_STATUSES = ("pending", "accepted")


@final
class ProfileOrganizationIds(InElementRole):
    """The IDs of organizations that have a factory profile, as a subquery.

    The only subquery the two builders below accept besides a list (Step
    6A.4, T1). The constructor takes no argument and the query is fixed
    here, so a caller cannot substitute another column (even another UUID
    column) or a raw ``Select``. A typed ``Select[UUID]`` parameter could
    not promise that: under an expected-type context, mypy resolves an
    inline ``select(<any column>)`` to SQLAlchemy's untyped overload.

    The subquery is uncorrelated, so it can sit inside a query over the same
    tables (the matcher's). SQLAlchemy renders the object through
    ``__clause_element__``; nothing else happens at runtime.

    ``InElementRole`` is an internal SQLAlchemy class (``sqlalchemy.sql.roles``,
    an empty marker). It is needed only because SQLAlchemy's annotation of
    ``in_()`` accepts ``Iterable | BindParameter | InElementRole``, and no
    public type covers this object. It is not a stable API:
    ``tests/phase6/test_eligibility_typing.py`` and the mypy gate fail if a
    SQLAlchemy release moves it or stops accepting it.

    A value typed ``Any`` still passes the type check; static typing cannot
    prevent that.
    """

    __slots__ = ("_statement",)

    def __init__(self) -> None:
        self._statement: Final[Select[uuid.UUID]] = (
            select(Organizations.id)
            .join(Factory, Factory.org_id == Organizations.id)
            .correlate(None)
        )

    def __clause_element__(self) -> Select[uuid.UUID]:
        return self._statement


@dataclass(frozen=True)
class Rule:
    code: str
    # Conditions ANDed in the directory query (the join supplies the profile).
    sql: Callable[[], tuple[ColumnElement[bool], ...]]
    holds: Callable[[Organizations | None, Factory | None], bool]


RULES: tuple[Rule, ...] = (
    Rule(
        "unknown",
        lambda: (Organizations.type == OrgType.factory.value,),
        lambda org, factory: (
            org is not None
            and OrgType(org.type) == OrgType.factory
            and factory is not None
        ),
    ),
    Rule(
        "not_verified",
        lambda: (Organizations.verified.is_(True),),
        lambda org, factory: org is not None and bool(org.verified),
    ),
    Rule(
        "not_listed",
        lambda: (Factory.rfq_listing.is_(True), Factory.active.is_(True)),
        lambda org, factory: (
            factory is not None and bool(factory.rfq_listing) and bool(factory.active)
        ),
    ),
    Rule(
        "suspended",
        lambda: (Organizations.suspended_at.is_(None),),
        lambda org, factory: org is not None and org.suspended_at is None,
    ),
    Rule(
        "rfq_blocked",
        lambda: (Organizations.rfq_blocked_at.is_(None),),
        lambda org, factory: org is not None and org.rfq_blocked_at is None,
    ),
    Rule(
        "subscription_ended",
        lambda: (
            or_(
                Organizations.subscription_ends_at.is_(None),
                Organizations.subscription_ends_at > func.now(),
            ),
        ),
        lambda org, factory: (
            org is not None
            and (
                org.subscription_ends_at is None
                or org.subscription_ends_at > datetime.now(UTC)
            )
        ),
    ),
)


def listed_conditions() -> list[ColumnElement[bool]]:
    """The factories a buyer may invite, for a query joining
    ``organizations`` to ``factories``: every rule's conditions, in order."""
    return [condition for rule in RULES for condition in rule.sql()]


def visible_conditions() -> list[ColumnElement[bool]]:
    """The factories the directory shows, for the same join: verified or not."""
    return [
        condition
        for rule in RULES
        if rule.code != "not_verified"
        for condition in rule.sql()
    ]


def refusal_reason(org: Organizations | None, factory: Factory | None) -> str | None:
    """Invite's code for one factory: the first rule that fails, else ``None``."""
    for rule in RULES:
        if not rule.holds(org, factory):
            return rule.code
    return None


def conflicted_organizations(
    buyer_org_id: uuid.UUID, factory_org_ids: list[uuid.UUID] | ProfileOrganizationIds
) -> Select[uuid.UUID]:
    """PD5-35: the factory organizations sharing a current member (any role)
    with the buyer organization.

    ``factory_org_ids`` is a list (invite) or the profile-organization
    subquery (the matcher, Step 6A.4, A-8.3, T1); the query is otherwise
    the same."""
    buyer_members = select(Memberships.user_id).where(
        Memberships.organization_id == buyer_org_id
    )
    return (
        select(Memberships.organization_id)
        .where(
            Memberships.organization_id.in_(factory_org_ids),
            Memberships.user_id.in_(buyer_members),
        )
        .distinct()
    )


def active_invitations(
    rfq_id: uuid.UUID, factory_org_ids: list[uuid.UUID] | ProfileOrganizationIds
) -> Select[uuid.UUID]:
    """The factory organizations already holding an active (pending or
    accepted) invitation to the RFQ. ``factory_org_ids`` as above."""
    return select(RfqInvitation.factory_org_id).where(
        RfqInvitation.rfq_id == rfq_id,
        RfqInvitation.factory_org_id.in_(factory_org_ids),
        RfqInvitation.status.in_(ACTIVE_INVITATION_STATUSES),
    )
