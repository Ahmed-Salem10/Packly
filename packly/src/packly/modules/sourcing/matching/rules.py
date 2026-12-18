"""Phase 6A.3: the matching oracle, in plain Python.

The reference definition of factory suggestions for an RFQ. The SQL matcher
(6A.4) must give exactly the same results. Rows DT-01 to DT-31 are those of
plan v2 section 3.6. Founder decisions (``docs/phase-6/phase-6a-decisions.md``
A-7): D1, D5, D7, D12b, D13a, D14a + D14d, D4a (P-1 final), E2.

Contract
--------
Inputs are frozen dataclasses holding facts the caller has already read.
The oracle never reads a database and never modifies its inputs.

* **Listing (I1)** arrives as ``Factory.listed``, computed by the caller with
  the shared eligibility rules (``sourcing/eligibility.py``). It is not
  re-derived here, so there is one definition of "listed".
* **Active invitation (I3)** and **conflict of interest (I4)** arrive as
  booleans from the shared builders in ``eligibility.py``.
* **Legacy MOQ (D7)** arrives as ``Capability.legacy_moq``. Under O-2 (A-7.8)
  a factory's explicit re-save with an explicit unit will clear it. That needs
  a provenance mechanism (a migration) outside 6A.3. The oracle only reads the
  flag, so the later change alters how the flag is computed, not these rules.
* **Material awaiting mapping (D12b)** arrives as
  ``Capability.material_mapping_pending``.
* **Name order.** The final tie-break is the organization name, then the ID
  (DT-31). The oracle does not reproduce a collation (plan 3.7.5). A-8.5
  approved option A (resolving E12 and O-12): the database's default
  collation orders names, then the organization ID. O-4 stays open until the
  production collation provider, name, character type and library version are
  recorded before pilot. The caller passes ``Factory.name_rank``: the
  organization's position in the authoritative name order (equal names get
  equal ranks).
* **Not inputs:** lead time and size (D1: informational only), and any
  "active" flag on vocabulary values (D13a: values compare by ID, so a retired
  value matches exactly like an active one).

Output: ``suggest`` returns the included factories, best first, at most
``limit`` of them. Each carries per-item statuses of the capability chosen
for that item, but nothing that identifies the capability.

Quantities are ``Decimal`` and MOQs are ``int``. No float is used, so the
MOQ comparison is exact.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from packly.modules.sourcing.matching import constants as c

# ───────────────────────────── inputs ─────────────────────────────


@dataclass(frozen=True, slots=True)
class Item:
    """One RFQ line. ``position`` is unique within the RFQ."""

    position: int
    packaging_type_id: UUID
    product_type_id: UUID | None
    material_id: UUID
    quantity: Decimal
    unit: str

    def __post_init__(self) -> None:
        if not isinstance(self.quantity, Decimal):
            raise TypeError("Item.quantity must be a Decimal (no float)")
        if not self.quantity.is_finite() or self.quantity <= 0:
            raise ValueError("Item.quantity must be a finite Decimal above zero")


@dataclass(frozen=True, slots=True)
class Capability:
    """One factory capability.

    ``legacy_moq``: the MOQ came from before the unit field existed (D7).
    ``material_mapping_pending``: the capability's legacy material text is
    still waiting for staff mapping (D12b).
    """

    id: UUID
    offering: str
    packaging_type_id: UUID | None
    product_type_id: UUID | None
    material_ids: frozenset[UUID]
    moq: int
    moq_unit: str
    sort_order: int
    legacy_moq: bool
    material_mapping_pending: bool

    def __post_init__(self) -> None:
        if not isinstance(self.material_ids, frozenset):
            raise TypeError("Capability.material_ids must be a frozenset")
        for name in ("moq", "sort_order"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"Capability.{name} must be an int")


@dataclass(frozen=True, slots=True)
class Factory:
    """One candidate factory (one per organization, DT-29)."""

    organization_id: UUID
    name_rank: int
    listed: bool
    governorate_id: UUID | None
    coverage_all: bool
    coverage_governorate_ids: frozenset[UUID]
    has_active_invitation: bool
    conflict_of_interest: bool
    capabilities: tuple[Capability, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.capabilities, tuple):
            raise TypeError("Factory.capabilities must be a tuple")
        if not isinstance(self.coverage_governorate_ids, frozenset):
            raise TypeError("Factory.coverage_governorate_ids must be a frozenset")
        ids = [capability.id for capability in self.capabilities]
        if len(set(ids)) != len(ids):
            raise ValueError("Factory.capabilities has a repeated capability id")


@dataclass(frozen=True, slots=True)
class Rfq:
    delivery_governorate_id: UUID
    items: tuple[Item, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.items, tuple) or not self.items:
            raise ValueError("Rfq.items must be a non-empty tuple")
        positions = [item.position for item in self.items]
        if len(set(positions)) != len(positions):
            raise ValueError("Rfq.items has a repeated position")


# ───────────────────────────── outputs ─────────────────────────────


@dataclass(frozen=True, slots=True)
class PairResult:
    """Statuses and rank of one (capability, item) candidate pair."""

    product_type: str
    material: str
    moq: str
    rank: int
    unconfirmed: int  # u, 0 to 3


@dataclass(frozen=True, slots=True)
class ItemResult:
    """An item's fit for a factory, from its chosen capability.

    The statuses are ``None`` when no capability is a candidate (DT-22).
    """

    position: int
    fit: str
    rank: int | None
    product_type: str | None
    material: str | None
    moq: str | None


@dataclass(frozen=True, slots=True)
class FactoryEvaluation:
    organization_id: UUID
    name_rank: int
    items: tuple[ItemResult, ...]  # in item position order
    covered: int
    confirmed: int  # C
    below_minimum: int
    not_matched: int
    k1: int
    u: int
    b: int
    excluded: tuple[str, ...]  # DT-28 codes; empty when included

    @property
    def keys(self) -> tuple[int, int, int, int]:
        """The four ranking keys of DT-31, all compared descending."""
        return (
            self.k1,
            self.k1 + self.u,
            self.k1 + self.u + self.b,
            self.confirmed,
        )

    @property
    def included(self) -> bool:
        return not self.excluded


# ───────────────────────────── rules ─────────────────────────────


def product_type_status(item: Item, capability: Capability) -> str | None:
    """DT-04 to DT-08 (C3, D1). ``None``: not a candidate."""
    if item.product_type_id is None:
        return c.PRODUCT_TYPE_NOT_APPLICABLE  # DT-07, DT-08
    if capability.product_type_id is None:
        return c.PRODUCT_TYPE_NOT_STATED  # DT-06
    if capability.product_type_id == item.product_type_id:
        return c.PRODUCT_TYPE_CONFIRMED  # DT-05
    return None  # DT-04: a different product type excludes the capability


def material_status(item: Item, capability: Capability) -> str:
    """DT-11 to DT-13 with D12b. A material not listed never excludes (D1)."""
    if not capability.material_ids:
        return c.MATERIAL_NOT_STATED  # DT-11
    if item.material_id in capability.material_ids:
        return c.MATERIAL_CONFIRMED  # DT-12
    if capability.material_mapping_pending:
        return c.MATERIAL_NOT_STATED  # D12b
    return c.MATERIAL_NOT_LISTED  # DT-13


def moq_status(item: Item, capability: Capability) -> str:
    """DT-14 to DT-17, top-down; exact decimal comparison, equal meets."""
    if capability.legacy_moq:
        return c.MOQ_UNVERIFIED  # DT-14 (D7)
    if item.unit != capability.moq_unit:
        return c.MOQ_UNVERIFIED  # DT-15: no conversion
    if item.quantity >= Decimal(capability.moq):
        return c.MOQ_MEETS  # DT-16
    return c.MOQ_BELOW  # DT-17


def is_candidate_packaging(item: Item, capability: Capability) -> bool:
    """DT-01 to DT-03 (C1, C2). DT-09: ``needs_mapping`` is not an input;
    a capability awaiting mapping takes part whenever its packaging is set."""
    return (
        capability.offering == c.OFFERING_PRODUCT
        and capability.packaging_type_id is not None
        and capability.packaging_type_id == item.packaging_type_id
    )


def pair_rank(product_type: str, material: str, moq: str) -> int:
    """DT-18 to DT-21, top-down."""
    if moq == c.MOQ_BELOW:
        return c.RANK_BELOW_MINIMUM  # DT-18
    if (
        moq == c.MOQ_MEETS
        and product_type in (c.PRODUCT_TYPE_CONFIRMED, c.PRODUCT_TYPE_NOT_APPLICABLE)
        and material == c.MATERIAL_CONFIRMED
    ):
        return c.RANK_CONFIRMED  # DT-19
    if product_type == c.PRODUCT_TYPE_CONFIRMED:
        return c.RANK_POSSIBLE_TYPE_CONFIRMED  # DT-20
    return c.RANK_POSSIBLE_OTHER  # DT-21


def unconfirmed_count(product_type: str, material: str, moq: str) -> int:
    """u: one each for an unstated product type, a material not confirmed,
    and an unverified MOQ (0 to 3)."""
    return (
        int(product_type == c.PRODUCT_TYPE_NOT_STATED)
        + int(material in (c.MATERIAL_NOT_LISTED, c.MATERIAL_NOT_STATED))
        + int(moq == c.MOQ_UNVERIFIED)
    )


def evaluate_pair(item: Item, capability: Capability) -> PairResult | None:
    """The statuses and rank of one pair; ``None`` if not a candidate."""
    if not is_candidate_packaging(item, capability):
        return None
    product_type = product_type_status(item, capability)
    if product_type is None:
        return None
    material = material_status(item, capability)
    moq = moq_status(item, capability)
    return PairResult(
        product_type=product_type,
        material=material,
        moq=moq,
        rank=pair_rank(product_type, material, moq),
        unconfirmed=unconfirmed_count(product_type, material, moq),
    )


_FIT_BY_RANK = {
    c.RANK_CONFIRMED: c.FIT_CONFIRMED,
    c.RANK_POSSIBLE_TYPE_CONFIRMED: c.FIT_POSSIBLE,
    c.RANK_POSSIBLE_OTHER: c.FIT_POSSIBLE,
    c.RANK_BELOW_MINIMUM: c.FIT_BELOW_MINIMUM,
}


def best_for_item(item: Item, capabilities: Iterable[Capability]) -> ItemResult:
    """D14a: the single best capability for the item, by the total order
    (r, u, ``sort_order``, id). Duplicates are never merged."""
    best: tuple[tuple[int, int, int, UUID], PairResult] | None = None
    for capability in capabilities:
        pair = evaluate_pair(item, capability)
        if pair is None:
            continue
        order = (pair.rank, pair.unconfirmed, capability.sort_order, capability.id)
        if best is None or order < best[0]:
            best = (order, pair)
    if best is None:
        return ItemResult(item.position, c.FIT_NONE, None, None, None, None)  # DT-22
    pair = best[1]
    return ItemResult(
        position=item.position,
        fit=_FIT_BY_RANK[pair.rank],
        rank=pair.rank,
        product_type=pair.product_type,
        material=pair.material,
        moq=pair.moq,
    )


def serves_delivery(rfq: Rfq, factory: Factory) -> bool:
    """I2, as the directory's governorate filter (``directory_service``):
    own governorate, ``coverage_all``, or a covered governorate."""
    target = rfq.delivery_governorate_id
    return (
        factory.governorate_id == target
        or factory.coverage_all
        or target in factory.coverage_governorate_ids
    )


def evaluate_factory(rfq: Rfq, factory: Factory) -> FactoryEvaluation:
    """Per-item fits, counts (DT-22 to DT-27) and exclusions (DT-28)."""
    items = tuple(
        best_for_item(item, factory.capabilities)
        for item in sorted(rfq.items, key=lambda item: item.position)
    )
    covered = [r for r in items if r.rank in c.COVERED_RANKS]  # D14d: each line
    k1 = sum(r.product_type == c.PRODUCT_TYPE_CONFIRMED for r in covered)
    u = sum(r.product_type == c.PRODUCT_TYPE_NOT_APPLICABLE for r in covered)
    b = sum(r.product_type == c.PRODUCT_TYPE_NOT_STATED for r in covered)
    below = sum(r.rank == c.RANK_BELOW_MINIMUM for r in items)

    excluded: list[str] = []
    if not factory.listed:
        excluded.append(c.EXCLUDED_NOT_LISTED)
    if not serves_delivery(rfq, factory):
        excluded.append(c.EXCLUDED_OUTSIDE_DELIVERY_AREA)
    if factory.has_active_invitation:
        excluded.append(c.EXCLUDED_INVITATION_EXISTS)
    if factory.conflict_of_interest:
        excluded.append(c.EXCLUDED_CONFLICT_OF_INTEREST)
    if not covered:
        excluded.append(c.EXCLUDED_NO_COVERED_ITEM)  # I5 (D5)

    return FactoryEvaluation(
        organization_id=factory.organization_id,
        name_rank=factory.name_rank,
        items=items,
        covered=len(covered),
        confirmed=sum(r.rank == c.RANK_CONFIRMED for r in items),
        below_minimum=below,
        not_matched=sum(r.rank is None for r in items),
        k1=k1,
        u=u,
        b=b,
        excluded=tuple(excluded),
    )


def ranking_key(evaluation: FactoryEvaluation) -> tuple[int, int, int, int, int, UUID]:
    """DT-31 (D4a, P-1 final): keys descending, then name, then ID."""
    k1, k1u, k1ub, confirmed = evaluation.keys
    return (
        -k1,
        -k1u,
        -k1ub,
        -confirmed,
        evaluation.name_rank,
        evaluation.organization_id,
    )


def suggest(
    rfq: Rfq, factories: Sequence[Factory], *, limit: int
) -> tuple[FactoryEvaluation, ...]:
    """The included factories, best first, at most ``limit`` (DT-28 to DT-31)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive int")
    org_ids = [factory.organization_id for factory in factories]
    if len(set(org_ids)) != len(org_ids):
        raise ValueError("one factory per organization (DT-29)")
    evaluations = [evaluate_factory(rfq, factory) for factory in factories]
    included = sorted(
        (evaluation for evaluation in evaluations if evaluation.included),
        key=ranking_key,
    )
    return tuple(included[:limit])  # DT-30
