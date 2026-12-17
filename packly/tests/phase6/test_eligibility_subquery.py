"""Step 6A.4, T1 (A-8.3): the shared builders also take a subquery.

``eligibility.conflicted_organizations`` and ``active_invitations`` accept
``list[UUID] | ProfileOrganizationIds``: a list (invite) or the fixed
profile-organization subquery (the matcher). The builder bodies are
unchanged, so:

* the invitation path (a list) compiles to exactly the SQL captured before
  the change, byte for byte (statement text, bind names and bind values,
  with and without literal binds; the snapshot below was taken from the
  unchanged module);
* ``ProfileOrganizationIds`` renders exactly the subquery the matcher built
  inline before (pinned below, compared against an independent ``select``);
* the subquery form compiles and runs on the test database;
* both forms return the same IDs on the same data.

What mypy accepts and rejects is in ``test_eligibility_typing.py``.
"""

import typing
import uuid
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.dialects import postgresql

from packly.modules.catalog.models import Factory
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import eligibility
from tests.phase6.test_matching_sql import (
    BUYER,
    RFQ,
    cap,
    factory,
    item,
    org_of,
    world,
    write_world,
)

SNAP_BUYER = UUID("00000000-0000-0000-0000-0000000000b1")
SNAP_RFQ = UUID("00000000-0000-0000-0000-0000000000a1")
SNAP_FACTORIES = [UUID(int=0xF1), UUID(int=0xF2)]
F1, F2 = (str(u) for u in SNAP_FACTORIES)

# Captured from the module before the annotation change (Step 6A.4, T1).
BEFORE = {
    "active": {
        "sql": (
            "SELECT rfq_invitations.factory_org_id \nFROM rfq_invitations \nWHERE"
            " rfq_invitations.rfq_id = %(rfq_id_1)s::UUID AND"
            " rfq_invitations.factory_org_id IN (__[POSTCOMPILE_factory_org_id_1])"
            " AND rfq_invitations.status IN (__[POSTCOMPILE_status_1])"
        ),
        "literal": (
            "SELECT rfq_invitations.factory_org_id \nFROM rfq_invitations \nWHERE"
            f" rfq_invitations.rfq_id = '{SNAP_RFQ}' AND"
            f" rfq_invitations.factory_org_id IN ('{F1}', '{F2}')"
            " AND rfq_invitations.status IN ('pending', 'accepted')"
        ),
        "params": {
            "factory_org_id_1": [F1, F2],
            "rfq_id_1": str(SNAP_RFQ),
            "status_1": ["pending", "accepted"],
        },
    },
    "conflicted": {
        "sql": (
            "SELECT DISTINCT memberships.organization_id \nFROM memberships \nWHERE"
            " memberships.organization_id IN (__[POSTCOMPILE_organization_id_1])"
            " AND memberships.user_id IN (SELECT memberships.user_id \nFROM"
            " memberships \nWHERE memberships.organization_id ="
            " %(organization_id_2)s::UUID)"
        ),
        "literal": (
            "SELECT DISTINCT memberships.organization_id \nFROM memberships \nWHERE"
            f" memberships.organization_id IN ('{F1}', '{F2}')"
            " AND memberships.user_id IN (SELECT memberships.user_id \nFROM"
            " memberships \nWHERE memberships.organization_id ="
            f" '{SNAP_BUYER}')"
        ),
        "params": {"organization_id_1": [F1, F2], "organization_id_2": str(SNAP_BUYER)},
    },
}


def _compiled(statement: Select[UUID]) -> dict:
    dialect = postgresql.dialect()
    compiled = statement.compile(dialect=dialect)
    return {
        "sql": str(compiled),
        "literal": str(
            statement.compile(dialect=dialect, compile_kwargs={"literal_binds": True})
        ),
        "params": {
            k: [str(x) for x in v] if isinstance(v, list) else str(v)
            for k, v in compiled.params.items()
        },
    }


def test_list_callers_compile_byte_identical_to_before_the_change() -> None:
    now = {
        "active": _compiled(eligibility.active_invitations(SNAP_RFQ, SNAP_FACTORIES)),
        "conflicted": _compiled(
            eligibility.conflicted_organizations(SNAP_BUYER, SNAP_FACTORIES)
        ),
    }
    assert now == BEFORE


def test_the_annotations_are_exactly_list_or_profile_organization_ids() -> None:
    expected = list[uuid.UUID] | eligibility.ProfileOrganizationIds
    for builder in (
        eligibility.active_invitations,
        eligibility.conflicted_organizations,
    ):
        hints = typing.get_type_hints(builder)
        assert hints["factory_org_ids"] == expected
        assert hints["return"] == Select[uuid.UUID]


def _profiles() -> eligibility.ProfileOrganizationIds:
    return eligibility.ProfileOrganizationIds()


# The matcher's subquery before T1's refinement, built independently.
def _inline_profiles() -> Select[UUID]:
    return (
        select(Organizations.id)
        .join(Factory, Factory.org_id == Organizations.id)
        .correlate(None)
    )


PINNED_PROFILES_SQL = (
    "SELECT organizations.id \nFROM organizations JOIN factories"
    " ON factories.org_id = organizations.id"
)


def test_the_wrapper_renders_exactly_the_former_inline_subquery() -> None:
    dialect = postgresql.dialect()
    wrapped = _profiles().__clause_element__()
    assert str(wrapped.compile(dialect=dialect)) == PINNED_PROFILES_SQL
    assert str(_inline_profiles().compile(dialect=dialect)) == PINNED_PROFILES_SQL
    for build, argument in (
        (eligibility.active_invitations, SNAP_RFQ),
        (eligibility.conflicted_organizations, SNAP_BUYER),
    ):
        assert _compiled(build(argument, _profiles())) == _compiled(
            # The former call shape, checked at runtime only: the builders no
            # longer accept a Select statically (test_eligibility_typing.py).
            build(argument, _inline_profiles())  # type: ignore[arg-type]
        )


def test_the_subquery_form_compiles_with_the_subquery_inline() -> None:
    for statement in (
        eligibility.active_invitations(SNAP_RFQ, _profiles()),
        eligibility.conflicted_organizations(SNAP_BUYER, _profiles()),
    ):
        sql = str(statement.compile(dialect=postgresql.dialect()))
        assert "IN (SELECT organizations.id \nFROM organizations JOIN factories" in sql
        assert (
            "POSTCOMPILE"
            not in sql.split("IN (SELECT organizations.id")[1].split(")")[0]
        )


async def test_list_and_subquery_forms_return_the_same_ids(db_session):
    factories = [
        factory(1, [cap(1)], invitations=("pending",)),
        factory(2, [cap(2)], invitations=("accepted",), conflict=True),
        factory(3, [cap(3)], invitations=("declined", "revoked")),
        factory(4, [cap(4)], conflict=True),
        factory(5, [cap(5)], unlisted="inactive", invitations=("pending",)),
        factory(6, [cap(6)]),
    ]
    await write_world(db_session, world([item()], factories, label="t1"))
    every = [org_of(n) for n in range(1, 7)]
    for list_form, subquery_form, expected in (
        (
            eligibility.active_invitations(RFQ, every),
            eligibility.active_invitations(RFQ, _profiles()),
            {org_of(1), org_of(2), org_of(5)},
        ),
        (
            eligibility.conflicted_organizations(BUYER, every),
            eligibility.conflicted_organizations(BUYER, _profiles()),
            {org_of(2), org_of(4)},
        ),
    ):
        listed = sorted(await db_session.scalars(list_form))
        queried = sorted(await db_session.scalars(subquery_form))
        assert listed == queried == sorted(expected)
