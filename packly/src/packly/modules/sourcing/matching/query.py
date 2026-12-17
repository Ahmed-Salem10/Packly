"""Phase 6A.4: the SQL matcher, one read-only statement.

It computes exactly what the oracle (``matching/rules.py``) computes, from the
database. Rows DT-01 to DT-31 are those of plan v2 section 3.6; the founder
decisions are A-7 and A-8 in ``docs/phase-6/phase-6a-decisions.md``.

Two statements share one builder:

* ``suggestions``: the included factories, best first, at most ``limit``
  (DT-28 to DT-31). The eligibility filters (I1 to I4) are applied to the
  factory set before any capability is evaluated, and I5 after aggregation.
* ``evaluations``: every factory organization with a profile, with its
  exclusion codes, for the parity tests. Same expressions, no filter.

Each row carries the per-item results (every RFQ item in position order,
unmatched items included), the counts and the exclusion codes. Nothing that
identifies the chosen capability leaves the statement.

How each input of the oracle is computed here:

* **Listing (I1):** ``eligibility.listed_conditions()``, the directory's rule.
* **Delivery (I2):** own governorate, ``coverage_all``, or a ``factory_values``
  governorate row, as the directory filters (A-8.4: kept local, not shared).
* **Active invitation (I3) and conflict of interest (I4):** the shared
  builders in ``eligibility.py``, given a subquery of organization IDs
  (A-8.3).
* **Legacy MOQ (DT-14, A-8.1):** the capability has a ``product_type``
  archive row. The migration that created the archive (``b3c9e5a1d7f2``)
  archived a ``product_type`` value for every capability that existed (its
  guard refuses otherwise), and nothing else writes capability archive rows.
  So this equals DT-14's "any archive row"; the parity tests prove it on
  worlds built under those invariants. A later re-confirmation mechanism
  (O-2) is a separate scope.
* **Material awaiting mapping (D12b, A-8.2):** an unmatched ``materials``
  archive row with no staff mapping. A factory re-saving its materials does
  not close it (R-3); only a mapping does.
* **Name order (DT-31, A-8.5):** ``organizations.name`` in the database's
  default collation, then the organization ID. ``name_rank`` is the dense rank
  of the name over every factory organization with a profile.

NULL handling (plan 3.7.2): every comparison of a nullable column has an
explicit ``IS [NOT] NULL`` branch, so no flag or status is ever NULL.
Quantities compare as ``numeric >= integer``: exact, no float (plan 3.7.3).
"""

import uuid
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    String,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    not_,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    aggregate_order_by,
    array,
    distinct_on,
)

from packly.modules.catalog.models import (
    Capability,
    CapabilityValue,
    Factory,
    FactoryValue,
)
from packly.modules.catalog.vocabulary.models import LegacyMapping, LegacyValue
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import eligibility
from packly.modules.sourcing.matching import constants as c
from packly.modules.sourcing.models import Rfq, RfqItem

# The archive's vocabulary (migration b3c9e5a1d7f2). Matcher-local (A-8.4).
ARCHIVE_SOURCE_TABLE = "capabilities"
ARCHIVE_PRODUCT_TYPE = "product_type"
ARCHIVE_MATERIALS = "materials"
ARCHIVE_UNMATCHED = "unmatched"
LIST_MATERIAL = "material"
LIST_GOVERNORATE = "governorate"


def _text(value: str) -> ColumnElement[str]:
    return literal(value, String)


def _int(value: int) -> ColumnElement[int]:
    return literal(value, Integer)


def _legacy_moq(capability_id: Any) -> ColumnElement[bool]:
    """DT-14 under A-8.1: the capability's ``product_type`` archive row."""
    return exists().where(
        LegacyValue.source_table == ARCHIVE_SOURCE_TABLE,
        LegacyValue.source_column == ARCHIVE_PRODUCT_TYPE,
        LegacyValue.row_id == capability_id,
    )


def _material_pending(capability_id: Any) -> ColumnElement[bool]:
    """D12b (A-8.2): an unmatched ``materials`` archive row not yet mapped."""
    return exists().where(
        LegacyValue.source_table == ARCHIVE_SOURCE_TABLE,
        LegacyValue.source_column == ARCHIVE_MATERIALS,
        LegacyValue.row_id == capability_id,
        LegacyValue.result == ARCHIVE_UNMATCHED,
        ~exists().where(LegacyMapping.archive_id == LegacyValue.id),
    )


def _statement(
    rfq_id: uuid.UUID,
    buyer_org_id: uuid.UUID,
    *,
    included_only: bool,
    limit: int | None,
) -> Select[Any]:
    target = (
        select(Rfq.delivery_governorate_id)
        .where(Rfq.id == rfq_id, Rfq.buyer_org_id == buyer_org_id)
        .scalar_subquery()
    )

    # The organization IDs handed to the shared builders (A-8.3, T1): the
    # fixed, uncorrelated profile-organization subquery (the enclosing query
    # selects from the same tables).
    profile_org_ids = eligibility.ProfileOrganizationIds()

    listed = and_(*eligibility.listed_conditions())
    serves = or_(
        and_(Factory.governorate_id.is_not(None), Factory.governorate_id == target),
        Factory.coverage_all.is_(True),
        exists().where(
            FactoryValue.factory_id == Factory.id,
            FactoryValue.list_name == LIST_GOVERNORATE,
            FactoryValue.value_id == target,
        ),
    )
    invited = Organizations.id.in_(
        eligibility.active_invitations(rfq_id, profile_org_ids)
    )
    conflicted = Organizations.id.in_(
        eligibility.conflicted_organizations(buyer_org_id, profile_org_ids)
    )

    # The serves expression compares with a scalar subquery that is NULL when
    # the RFQ has no delivery governorate; coalesce keeps every flag boolean.
    universe_query = select(
        Organizations.id.label("org_id"),
        Organizations.name.label("org_name"),
        Factory.id.label("factory_id"),
        func.coalesce(listed, false()).label("listed"),
        func.coalesce(serves, false()).label("serves"),
        func.coalesce(invited, false()).label("invited"),
        func.coalesce(conflicted, false()).label("conflicted"),
    ).join(Factory, Factory.org_id == Organizations.id)
    if included_only:
        universe_query = universe_query.where(listed, serves, ~invited, ~conflicted)
    universe = universe_query.cte("universe")

    # Every factory organization's name position (DT-31), before filtering.
    names = (
        select(
            Organizations.id.label("org_id"),
            func.dense_rank().over(order_by=Organizations.name).label("name_rank"),
        )
        .join(Factory, Factory.org_id == Organizations.id)
        .cte("names")
    )

    items = (
        select(
            RfqItem.position,
            RfqItem.packaging_type_id,
            RfqItem.product_type_id,
            RfqItem.material_id,
            RfqItem.quantity,
            RfqItem.unit,
        )
        .where(RfqItem.rfq_id == rfq_id, RfqItem.buyer_org_id == buyer_org_id)
        .cte("items")
    )

    # Candidate pairs (DT-01 to DT-09): product offering, packaging set and
    # equal, product types compatible (C3). Vocabulary values compare by ID
    # only, whatever their ``active`` flag (DT-10, D13a).
    cap = Capability
    product_type = case(
        (items.c.product_type_id.is_(None), _text(c.PRODUCT_TYPE_NOT_APPLICABLE)),
        (cap.product_type_id.is_(None), _text(c.PRODUCT_TYPE_NOT_STATED)),
        else_=_text(c.PRODUCT_TYPE_CONFIRMED),
    )
    has_materials = exists().where(
        CapabilityValue.capability_id == cap.id,
        CapabilityValue.list_name == LIST_MATERIAL,
    )
    material_listed = exists().where(
        CapabilityValue.capability_id == cap.id,
        CapabilityValue.list_name == LIST_MATERIAL,
        CapabilityValue.value_id == items.c.material_id,
    )
    material = case(
        (~has_materials, _text(c.MATERIAL_NOT_STATED)),  # DT-11
        (material_listed, _text(c.MATERIAL_CONFIRMED)),  # DT-12
        (_material_pending(cap.id), _text(c.MATERIAL_NOT_STATED)),  # D12b
        else_=_text(c.MATERIAL_NOT_LISTED),  # DT-13
    )
    moq = case(
        (_legacy_moq(cap.id), _text(c.MOQ_UNVERIFIED)),  # DT-14
        (items.c.unit != cap.moq_unit, _text(c.MOQ_UNVERIFIED)),  # DT-15
        (items.c.quantity >= cap.moq, _text(c.MOQ_MEETS)),  # DT-16, exact
        else_=_text(c.MOQ_BELOW),  # DT-17
    )
    statuses = (
        select(
            universe.c.factory_id,
            items.c.position,
            cap.id.label("capability_id"),
            cap.sort_order,
            product_type.label("product_type"),
            material.label("material"),
            moq.label("moq"),
        )
        .select_from(universe)
        .join(cap, cap.factory_id == universe.c.factory_id)
        .join(
            items,
            and_(
                cap.offering == c.OFFERING_PRODUCT,  # DT-01
                cap.packaging_type_id.is_not(None),  # DT-02
                cap.packaging_type_id == items.c.packaging_type_id,  # DT-03
                or_(  # DT-04 to DT-08
                    items.c.product_type_id.is_(None),
                    cap.product_type_id.is_(None),
                    cap.product_type_id == items.c.product_type_id,
                ),
            ),
        )
        .cte("statuses")
    )

    s = statuses.c
    rank = case(  # DT-18 to DT-21
        (s.moq == c.MOQ_BELOW, _int(c.RANK_BELOW_MINIMUM)),
        (
            and_(
                s.moq == c.MOQ_MEETS,
                s.product_type.in_(
                    (c.PRODUCT_TYPE_CONFIRMED, c.PRODUCT_TYPE_NOT_APPLICABLE)
                ),
                s.material == c.MATERIAL_CONFIRMED,
            ),
            _int(c.RANK_CONFIRMED),
        ),
        (
            s.product_type == c.PRODUCT_TYPE_CONFIRMED,
            _int(c.RANK_POSSIBLE_TYPE_CONFIRMED),
        ),
        else_=_int(c.RANK_POSSIBLE_OTHER),
    )
    unconfirmed = (
        case((s.product_type == c.PRODUCT_TYPE_NOT_STATED, 1), else_=0)
        + case(
            (s.material.in_((c.MATERIAL_NOT_LISTED, c.MATERIAL_NOT_STATED)), 1),
            else_=0,
        )
        + case((s.moq == c.MOQ_UNVERIFIED, 1), else_=0)
    )
    pairs = select(
        s.factory_id,
        s.position,
        s.capability_id,
        s.sort_order,
        s.product_type,
        s.material,
        s.moq,
        rank.label("rank"),
        unconfirmed.label("u"),
    ).cte("pairs")

    # D14a: one capability per (factory, item), by the total order
    # (rank, u, sort_order, id). Duplicates are never merged.
    p = pairs.c
    best = (
        select(p.factory_id, p.position, p.rank, p.product_type, p.material, p.moq)
        .ext(distinct_on(p.factory_id, p.position))
        .order_by(p.factory_id, p.position, p.rank, p.u, p.sort_order, p.capability_id)
        .cte("best")
    )

    # Every (factory, item) cell, matched or not (DT-22); D14d: each line.
    b = best.c
    fit = case(
        (b.rank == c.RANK_CONFIRMED, _text(c.FIT_CONFIRMED)),
        (
            b.rank.in_((c.RANK_POSSIBLE_TYPE_CONFIRMED, c.RANK_POSSIBLE_OTHER)),
            _text(c.FIT_POSSIBLE),
        ),
        (b.rank == c.RANK_BELOW_MINIMUM, _text(c.FIT_BELOW_MINIMUM)),
        else_=_text(c.FIT_NONE),
    )
    covered_item = b.rank.in_(sorted(c.COVERED_RANKS))
    position = items.c.position

    def ordered(column: Any, type_: Any) -> Any:
        return func.array_agg(aggregate_order_by(column, position), type_=ARRAY(type_))

    k1 = func.count().filter(
        and_(covered_item, b.product_type == c.PRODUCT_TYPE_CONFIRMED)
    )
    u = func.count().filter(
        and_(covered_item, b.product_type == c.PRODUCT_TYPE_NOT_APPLICABLE)
    )
    b_count = func.count().filter(
        and_(covered_item, b.product_type == c.PRODUCT_TYPE_NOT_STATED)
    )
    covered = func.count().filter(covered_item)
    confirmed = func.count().filter(b.rank == c.RANK_CONFIRMED)
    v = universe.c
    excluded = func.array_remove(
        array(
            [  # DT-28 order, as the oracle lists them
                case((not_(v.listed), _text(c.EXCLUDED_NOT_LISTED))),
                case((not_(v.serves), _text(c.EXCLUDED_OUTSIDE_DELIVERY_AREA))),
                case((v.invited, _text(c.EXCLUDED_INVITATION_EXISTS))),
                case((v.conflicted, _text(c.EXCLUDED_CONFLICT_OF_INTEREST))),
                case((covered == 0, _text(c.EXCLUDED_NO_COVERED_ITEM))),  # I5
            ]
        ),
        None,
    )

    statement = (
        select(
            v.org_id.label("organization_id"),
            names.c.name_rank,
            ordered(position, Integer).label("positions"),
            ordered(fit, String).label("fits"),
            ordered(b.rank, Integer).label("ranks"),
            ordered(b.product_type, String).label("product_types"),
            ordered(b.material, String).label("materials"),
            ordered(b.moq, String).label("moqs"),
            covered.label("covered"),
            confirmed.label("confirmed"),
            func.count().filter(b.rank == c.RANK_BELOW_MINIMUM).label("below_minimum"),
            func.count().filter(b.rank.is_(None)).label("not_matched"),
            k1.label("k1"),
            u.label("u"),
            b_count.label("b"),
            excluded.label("excluded"),
        )
        .select_from(universe)
        .join(names, names.c.org_id == v.org_id)
        .join(items, literal(True))
        .outerjoin(
            best,
            and_(b.factory_id == v.factory_id, b.position == position),
        )
        .group_by(
            v.org_id,
            v.org_name,
            v.factory_id,
            v.listed,
            v.serves,
            v.invited,
            v.conflicted,
            names.c.name_rank,
        )
    )
    if included_only:
        statement = statement.having(covered > 0)  # I5 (D5)
    statement = statement.order_by(  # DT-31 (D4a, P-1 final; A-8.5)
        k1.desc(),
        (k1 + u).desc(),
        (k1 + u + b_count).desc(),
        confirmed.desc(),
        v.org_name.asc(),
        v.org_id.asc(),
    )
    if limit is not None:
        statement = statement.limit(limit)  # DT-30
    return statement


def suggestions(
    rfq_id: uuid.UUID, buyer_org_id: uuid.UUID, *, limit: int
) -> Select[Any]:
    """The included factories, best first, at most ``limit``."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive int")
    return _statement(rfq_id, buyer_org_id, included_only=True, limit=limit)


def evaluations(rfq_id: uuid.UUID, buyer_org_id: uuid.UUID) -> Select[Any]:
    """Every factory organization with a profile, excluded ones included."""
    return _statement(rfq_id, buyer_org_id, included_only=False, limit=None)
