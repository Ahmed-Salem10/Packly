"""Step 6A.3: the matching oracle (``sourcing/matching/rules.py``).

Every row DT-01 to DT-31 of plan v2 section 3.6 has a named test (checked
by ``test_every_decision_table_row_has_a_named_test``), and so do PT1 to
PT11. Founder decisions: ``docs/phase-6/phase-6a-decisions.md`` A-7.

The property tests (PT9 and the invariants) use a seeded in-house generator
(E2, A-7.9): no new dependency. Seeds are fixed and named in every failure
message, so a failure reproduces exactly.

No database, no application, no network: plain Python.
"""

import ast
import copy
import dataclasses
import random
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest

from packly.modules.sourcing.matching import constants as c
from packly.modules.sourcing.matching import rules
from packly.modules.sourcing.matching.rules import (
    Capability,
    Factory,
    FactoryEvaluation,
    Item,
    ItemResult,
    Rfq,
    evaluate_factory,
    evaluate_pair,
    suggest,
)

# ───────────────────────── decision-table coverage ─────────────────────────

ALL_ROWS = frozenset(f"DT-{n:02d}" for n in range(1, 32))
COVERED: set[str] = set()


def dt(*rows: str):
    """Record which decision-table rows a test covers."""
    unknown = set(rows) - ALL_ROWS
    assert not unknown, unknown
    COVERED.update(rows)
    return lambda test: test


# ───────────────────────────── builders ─────────────────────────────


def uid(n: int) -> UUID:
    return UUID(int=n)


BOX, BAG = uid(0x10), uid(0x11)  # packaging types
PIZZA, SHOE = uid(0x20), uid(0x21)  # product types
KRAFT, PET = uid(0x30), uid(0x31)  # materials
CAIRO, ALEX = uid(0x40), uid(0x41)  # governorates


def item(
    position=1,
    *,
    packaging=BOX,
    product_type=PIZZA,
    material=KRAFT,
    quantity="1000",
    unit="piece",
) -> Item:
    return Item(position, packaging, product_type, material, Decimal(quantity), unit)


def cap(
    n=1,
    *,
    offering="product",
    packaging=BOX,
    product_type=PIZZA,
    materials=(KRAFT,),
    moq=500,
    moq_unit="piece",
    sort_order=0,
    legacy_moq=False,
    pending=False,
) -> Capability:
    return Capability(
        id=uid(0x1000 + n),
        offering=offering,
        packaging_type_id=packaging,
        product_type_id=product_type,
        material_ids=frozenset(materials),
        moq=moq,
        moq_unit=moq_unit,
        sort_order=sort_order,
        legacy_moq=legacy_moq,
        material_mapping_pending=pending,
    )


def factory(
    n=1,
    caps=(),
    *,
    name_rank=None,
    listed=True,
    governorate=CAIRO,
    coverage_all=False,
    coverage=(),
    invited=False,
    conflict=False,
    org_id=None,
) -> Factory:
    return Factory(
        organization_id=org_id if org_id is not None else uid(0x9000 + n),
        name_rank=n if name_rank is None else name_rank,
        listed=listed,
        governorate_id=governorate,
        coverage_all=coverage_all,
        coverage_governorate_ids=frozenset(coverage),
        has_active_invitation=invited,
        conflict_of_interest=conflict,
        capabilities=tuple(caps),
    )


def rfq(*items: Item, delivery=CAIRO) -> Rfq:
    return Rfq(delivery, tuple(items) or (item(),))


def one(the_item: Item, *caps: Capability) -> ItemResult:
    """The single item's result for a factory holding ``caps``."""
    return evaluate_factory(rfq(the_item), factory(1, caps)).items[0]


def org_ids(result) -> list[UUID]:
    return [evaluation.organization_id for evaluation in result]


# ───────────────── candidates: DT-01 to DT-10 (C1–C3, D1, D12, D13) ─────────────────


@dt("DT-01")
def test_dt01_a_service_capability_is_never_a_candidate():
    assert evaluate_pair(item(), cap(offering="service")) is None
    assert one(item(), cap(offering="service")).fit == c.FIT_NONE


@dt("DT-02")
@pytest.mark.parametrize("pending", [False, True], ids=["mapped", "awaiting_mapping"])
def test_dt02_null_packaging_never_matches(pending):
    assert evaluate_pair(item(), cap(packaging=None, pending=pending)) is None


@dt("DT-03")
def test_dt03_a_different_packaging_type_is_not_a_candidate():
    assert evaluate_pair(item(packaging=BOX), cap(packaging=BAG)) is None


@dt("DT-04")
def test_dt04_a_different_product_type_excludes_the_capability_d1():
    assert evaluate_pair(item(product_type=PIZZA), cap(product_type=SHOE)) is None
    evaluation = evaluate_factory(
        rfq(item(product_type=PIZZA)), factory(1, [cap(product_type=SHOE)])
    )
    assert evaluation.items[0].fit == c.FIT_NONE
    assert evaluation.excluded == (c.EXCLUDED_NO_COVERED_ITEM,)


@dt("DT-05", "DT-06", "DT-07", "DT-08")
@pytest.mark.parametrize(
    ("item_type", "cap_type", "expected"),
    [
        (PIZZA, PIZZA, c.PRODUCT_TYPE_CONFIRMED),  # DT-05
        (PIZZA, None, c.PRODUCT_TYPE_NOT_STATED),  # DT-06
        (None, PIZZA, c.PRODUCT_TYPE_NOT_APPLICABLE),  # DT-07
        (None, None, c.PRODUCT_TYPE_NOT_APPLICABLE),  # DT-08
    ],
    ids=["DT-05", "DT-06", "DT-07", "DT-08"],
)
def test_product_type_status(item_type, cap_type, expected):
    pair = evaluate_pair(item(product_type=item_type), cap(product_type=cap_type))
    assert pair is not None
    assert pair.product_type == expected


@dt("DT-09")
def test_dt09_a_capability_awaiting_mapping_with_packaging_takes_part_normally():
    """D12: ``needs_mapping`` is not an input. A capability whose material
    text awaits mapping still matches on its set packaging."""
    pair = evaluate_pair(item(), cap(pending=True))
    assert pair is not None
    assert (pair.product_type, pair.material, pair.moq, pair.rank) == (
        c.PRODUCT_TYPE_CONFIRMED,
        c.MATERIAL_CONFIRMED,
        c.MOQ_MEETS,
        c.RANK_CONFIRMED,
    )


@dt("DT-10")
def test_dt10_retired_values_compare_by_id_d13a():
    """D13a: no input carries an "active" flag, so a retired value can only
    be compared by its ID, exactly like an active one."""
    for cls in (Item, Capability, Factory, Rfq):
        names = {field.name for field in dataclasses.fields(cls)}
        assert not {
            n for n in names if "active" in n and n != "has_active_invitation"
        }, cls
    retired_packaging, retired_type, retired_material = uid(0xA1), uid(0xA2), uid(0xA3)
    the_item = item(
        packaging=retired_packaging,
        product_type=retired_type,
        material=retired_material,
    )
    the_cap = cap(
        packaging=retired_packaging,
        product_type=retired_type,
        materials=(retired_material,),
    )
    assert one(the_item, the_cap).fit == c.FIT_CONFIRMED


def test_d1_lead_time_and_size_are_not_inputs():
    """D1: lead time and size are informational; the oracle never sees them."""
    names = {field.name for field in dataclasses.fields(Capability)}
    assert not {n for n in names if "lead" in n or "size" in n}


# ───────────────── material: DT-11 to DT-13 with D12b ─────────────────


@dt("DT-11", "DT-12", "DT-13")
@pytest.mark.parametrize(
    ("materials", "pending", "expected"),
    [
        ((), False, c.MATERIAL_NOT_STATED),  # DT-11
        ((), True, c.MATERIAL_NOT_STATED),  # DT-11
        ((KRAFT,), False, c.MATERIAL_CONFIRMED),  # DT-12
        ((KRAFT, PET), True, c.MATERIAL_CONFIRMED),  # DT-12: listed stays confirmed
        ((PET,), False, c.MATERIAL_NOT_LISTED),  # DT-13
        ((PET,), True, c.MATERIAL_NOT_STATED),  # D12b
    ],
    ids=[
        "empty",
        "empty-pending",
        "listed",
        "listed-pending",
        "not_listed",
        "not_listed-pending-d12b",
    ],
)
def test_material_matrix(materials, pending, expected):
    pair = evaluate_pair(
        item(material=KRAFT), cap(materials=materials, pending=pending)
    )
    assert pair is not None
    assert pair.material == expected


@pytest.mark.parametrize("pending", [False, True])
def test_d1_a_material_not_listed_never_excludes_and_d12b_changes_no_rank(pending):
    """D1: the factory stays covered. D12b changes the displayed status
    only: the rank and u are the same with or without it."""
    pair = evaluate_pair(item(material=KRAFT), cap(materials=(PET,), pending=pending))
    assert pair is not None
    assert (pair.rank, pair.unconfirmed) == (c.RANK_POSSIBLE_TYPE_CONFIRMED, 1)
    evaluation = evaluate_factory(
        rfq(item(material=KRAFT)), factory(1, [cap(materials=(PET,), pending=pending)])
    )
    assert evaluation.included and evaluation.covered == 1


# ───────────────── MOQ: DT-14 to DT-17 (D7) ─────────────────

MOQ_CASES = [
    # (id, quantity, unit, moq, moq_unit, legacy, expected)
    ("DT-16-equal", "1000", "piece", 1000, "piece", False, c.MOQ_MEETS),
    ("DT-16-equal-scaled", "1000.000", "piece", 1000, "piece", False, c.MOQ_MEETS),
    ("DT-16-above-by-0.001", "1000.001", "piece", 1000, "piece", False, c.MOQ_MEETS),
    ("DT-16-above", "1001", "piece", 1000, "piece", False, c.MOQ_MEETS),
    ("DT-17-below-by-0.001", "999.999", "piece", 1000, "piece", False, c.MOQ_BELOW),
    ("DT-17-below", "999", "piece", 1000, "piece", False, c.MOQ_BELOW),
    ("DT-16-fractional-kg", "2.5", "kg", 2, "kg", False, c.MOQ_MEETS),
    ("DT-17-fractional-kg", "1.999", "kg", 2, "kg", False, c.MOQ_BELOW),
    (
        "DT-16-numeric-max",
        "99999999999.999",
        "piece",
        2147483647,
        "piece",
        False,
        c.MOQ_MEETS,
    ),
    (
        "DT-17-near-int-max",
        "2147483646.999",
        "piece",
        2147483647,
        "piece",
        False,
        c.MOQ_BELOW,
    ),
    (
        "DT-15-other-unit-above",
        "5000",
        "carton",
        1000,
        "piece",
        False,
        c.MOQ_UNVERIFIED,
    ),
    ("DT-15-other-unit-below", "1", "kg", 1000, "piece", False, c.MOQ_UNVERIFIED),
    ("DT-14-legacy-meets", "5000", "piece", 1000, "piece", True, c.MOQ_UNVERIFIED),
    ("DT-14-legacy-below", "1", "piece", 1000, "piece", True, c.MOQ_UNVERIFIED),
    ("DT-14-legacy-other-unit", "1", "kg", 1000, "piece", True, c.MOQ_UNVERIFIED),
]


@dt("DT-14", "DT-15", "DT-16", "DT-17")
@pytest.mark.parametrize(
    ("quantity", "unit", "moq", "moq_unit", "legacy", "expected"),
    [case[1:] for case in MOQ_CASES],
    ids=[case[0] for case in MOQ_CASES],
)
def test_moq_matrix(quantity, unit, moq, moq_unit, legacy, expected):
    pair = evaluate_pair(
        item(quantity=quantity, unit=unit),
        cap(moq=moq, moq_unit=moq_unit, legacy_moq=legacy),
    )
    assert pair is not None
    assert pair.moq == expected


def test_quantities_must_be_decimal_and_moq_an_int():
    """No float anywhere: a float quantity or a bool MOQ is refused."""
    with pytest.raises(TypeError):
        Item(1, BOX, PIZZA, KRAFT, 1000.0, "piece")  # type: ignore[arg-type]
    for bad in ("NaN", "Infinity", "0", "-1"):
        with pytest.raises(ValueError):
            item(quantity=bad)
    with pytest.raises(TypeError):
        cap(moq=True)
    with pytest.raises(TypeError):
        cap(moq=1000.0)  # type: ignore[arg-type]


# ───────────────── fit and rank: DT-18 to DT-21 ─────────────────

STATUSES_PT = (
    c.PRODUCT_TYPE_CONFIRMED,
    c.PRODUCT_TYPE_NOT_APPLICABLE,
    c.PRODUCT_TYPE_NOT_STATED,
)
STATUSES_MAT = (c.MATERIAL_CONFIRMED, c.MATERIAL_NOT_LISTED, c.MATERIAL_NOT_STATED)


@dt("DT-18")
def test_dt18_below_minimum_whatever_the_other_statuses():
    for pt in STATUSES_PT:
        for mat in STATUSES_MAT:
            assert rules.pair_rank(pt, mat, c.MOQ_BELOW) == c.RANK_BELOW_MINIMUM, (
                pt,
                mat,
            )


@dt("DT-19", "DT-20", "DT-21")
@pytest.mark.parametrize(
    ("pt", "mat", "moq", "rank"),
    [
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_CONFIRMED, c.MOQ_MEETS, 1),  # DT-19
        (c.PRODUCT_TYPE_NOT_APPLICABLE, c.MATERIAL_CONFIRMED, c.MOQ_MEETS, 1),  # DT-19
        (
            c.PRODUCT_TYPE_NOT_STATED,
            c.MATERIAL_CONFIRMED,
            c.MOQ_MEETS,
            3,
        ),  # never Confirmed
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_NOT_LISTED, c.MOQ_MEETS, 2),  # DT-20
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_NOT_STATED, c.MOQ_MEETS, 2),  # DT-20
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_CONFIRMED, c.MOQ_UNVERIFIED, 2),  # DT-20
        (c.PRODUCT_TYPE_NOT_APPLICABLE, c.MATERIAL_NOT_LISTED, c.MOQ_MEETS, 3),  # DT-21
        (
            c.PRODUCT_TYPE_NOT_APPLICABLE,
            c.MATERIAL_CONFIRMED,
            c.MOQ_UNVERIFIED,
            3,
        ),  # DT-21
        (
            c.PRODUCT_TYPE_NOT_STATED,
            c.MATERIAL_NOT_STATED,
            c.MOQ_UNVERIFIED,
            3,
        ),  # DT-21
    ],
)
def test_fit_rank(pt, mat, moq, rank):
    assert rules.pair_rank(pt, mat, moq) == rank


@pytest.mark.parametrize(
    ("pt", "mat", "moq", "u"),
    [
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_CONFIRMED, c.MOQ_MEETS, 0),
        (c.PRODUCT_TYPE_NOT_APPLICABLE, c.MATERIAL_CONFIRMED, c.MOQ_BELOW, 0),
        (c.PRODUCT_TYPE_NOT_STATED, c.MATERIAL_CONFIRMED, c.MOQ_MEETS, 1),
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_NOT_LISTED, c.MOQ_MEETS, 1),
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_NOT_STATED, c.MOQ_MEETS, 1),
        (c.PRODUCT_TYPE_CONFIRMED, c.MATERIAL_CONFIRMED, c.MOQ_UNVERIFIED, 1),
        (c.PRODUCT_TYPE_NOT_STATED, c.MATERIAL_NOT_LISTED, c.MOQ_UNVERIFIED, 3),
    ],
)
def test_unconfirmed_count_u(pt, mat, moq, u):
    assert rules.unconfirmed_count(pt, mat, moq) == u


# ───────────────── best capability per item (D14a total order) ─────────────────


def test_best_capability_lower_rank_wins():
    confirmed = cap(1, materials=(KRAFT,))
    possible = cap(2, materials=(PET,), sort_order=-5)  # better sort_order, worse rank
    assert one(item(), possible, confirmed).fit == c.FIT_CONFIRMED


def test_best_capability_then_fewer_unconfirmed_statuses():
    one_gap = cap(1, materials=(PET,), sort_order=9)  # r = 2, u = 1
    two_gaps = cap(2, materials=(PET,), legacy_moq=True)  # r = 2, u = 2
    result = one(item(), two_gaps, one_gap)
    assert (result.rank, result.moq) == (c.RANK_POSSIBLE_TYPE_CONFIRMED, c.MOQ_MEETS)


def test_best_capability_then_sort_order_then_id():
    a = cap(1, materials=(), sort_order=1)  # material not stated
    b = cap(2, materials=(PET,), sort_order=0)  # material not listed: same r and u
    assert one(item(), a, b).material == c.MATERIAL_NOT_LISTED  # lower sort_order
    a0 = cap(2, materials=(), sort_order=0)
    b0 = cap(1, materials=(PET,), sort_order=0)  # lower id
    assert one(item(), a0, b0).material == c.MATERIAL_NOT_LISTED


def test_nothing_identifying_the_chosen_capability_is_returned():
    names = {field.name for field in dataclasses.fields(ItemResult)}
    assert names == {"position", "fit", "rank", "product_type", "material", "moq"}


# ───────────────── aggregation: DT-22 to DT-27 ─────────────────


@dt("DT-22")
def test_dt22_an_item_without_a_candidate():
    evaluation = evaluate_factory(
        rfq(item(1), item(2, packaging=BAG)), factory(1, [cap()])
    )
    assert evaluation.items[1] == ItemResult(2, c.FIT_NONE, None, None, None, None)
    assert evaluation.not_matched == 1


@dt("DT-23", "DT-24")
def test_dt23_dt24_counts():
    the_rfq = rfq(
        item(1),  # confirmed via pizza cap: K1, C
        item(2, material=PET),  # possible via pizza cap (material not listed): K1
        item(3, product_type=None),  # confirmed, not_applicable: U, C
        item(4, product_type=SHOE),  # via blank cap only: B
        item(5, quantity="1"),  # below minimum
        item(6, packaging=BAG),  # none
    )
    blank = cap(2, product_type=None, sort_order=1)
    evaluation = evaluate_factory(the_rfq, factory(1, [cap(1), blank]))
    assert [r.fit for r in evaluation.items] == [
        c.FIT_CONFIRMED,
        c.FIT_POSSIBLE,
        c.FIT_CONFIRMED,
        c.FIT_POSSIBLE,
        c.FIT_BELOW_MINIMUM,
        c.FIT_NONE,
    ]
    assert (evaluation.covered, evaluation.confirmed) == (4, 2)
    assert (evaluation.below_minimum, evaluation.not_matched) == (1, 1)
    assert (evaluation.k1, evaluation.u, evaluation.b) == (2, 1, 1)
    assert evaluation.keys == (2, 3, 4, 2)


def assert_invariants(evaluation: FactoryEvaluation, the_rfq: Rfq, context="") -> None:
    """DT-25."""
    n = len(the_rfq.items)
    e = evaluation
    assert e.k1 + e.u + e.b == e.covered, context
    assert e.confirmed <= e.covered, context
    assert e.covered + e.below_minimum + e.not_matched == n, context
    if all(i.product_type_id is None for i in the_rfq.items):
        assert e.k1 == e.b == 0, context
    if all(i.product_type_id is not None for i in the_rfq.items):
        assert e.u == 0, context
    assert [r.position for r in e.items] == sorted(i.position for i in the_rfq.items), (
        context
    )
    assert e.included == (e.excluded == ()), context
    assert (c.EXCLUDED_NO_COVERED_ITEM in e.excluded) == (e.covered == 0), context


@dt("DT-25")
def test_dt25_invariants_on_fixed_cases():
    for the_rfq in (
        rfq(item(1, product_type=None), item(2, product_type=None)),
        rfq(item(1), item(2, product_type=SHOE)),
        rfq(item(1), item(2, product_type=None), item(3, quantity="1")),
    ):
        for caps in ([], [cap(1)], [cap(1), cap(2, product_type=None)]):
            assert_invariants(evaluate_factory(the_rfq, factory(1, caps)), the_rfq)


@dt("DT-26")
def test_dt26_duplicate_capabilities_never_double_count_d14a():
    same = [cap(1), cap(2), cap(3)]  # identical attributes, different ids
    evaluation = evaluate_factory(rfq(item(1)), factory(1, same))
    assert (evaluation.covered, evaluation.k1, evaluation.confirmed) == (1, 1, 1)


def test_d14a_no_merging_one_capability_per_item():
    """14b refused: cap1 meets the MOQ but lacks the material; cap2 lists the
    material but is below the MOQ. Never Confirmed; Possible via cap1."""
    cap1 = cap(1, materials=(PET,), moq=500)
    cap2 = cap(2, materials=(KRAFT,), moq=5000)
    result = one(item(quantity="1000", material=KRAFT), cap1, cap2)
    assert (result.fit, result.rank) == (c.FIT_POSSIBLE, c.RANK_POSSIBLE_TYPE_CONFIRMED)
    assert (result.material, result.moq) == (c.MATERIAL_NOT_LISTED, c.MOQ_MEETS)


def test_d14a_different_items_may_use_different_capabilities():
    """14c refused: no capability serves both items, yet both are covered."""
    the_rfq = rfq(item(1, packaging=BOX), item(2, packaging=BAG, product_type=None))
    evaluation = evaluate_factory(
        the_rfq,
        factory(1, [cap(1, packaging=BOX), cap(2, packaging=BAG, product_type=None)]),
    )
    assert evaluation.covered == 2


@dt("DT-27")
def test_dt27_repeated_rfq_lines_each_count_d14d():
    the_rfq = rfq(item(1), item(2), item(3, product_type=None))
    evaluation = evaluate_factory(the_rfq, factory(1, [cap(1)]))
    assert (evaluation.covered, evaluation.k1, evaluation.u) == (3, 2, 1)


# ───────────────── inclusion: DT-28 (I1–I5) and DT-29 ─────────────────


@dt("DT-28")
@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"listed": False}, c.EXCLUDED_NOT_LISTED),  # I1
        ({"governorate": ALEX}, c.EXCLUDED_OUTSIDE_DELIVERY_AREA),  # I2
        ({"governorate": None}, c.EXCLUDED_OUTSIDE_DELIVERY_AREA),  # I2
        ({"invited": True}, c.EXCLUDED_INVITATION_EXISTS),  # I3
        ({"conflict": True}, c.EXCLUDED_CONFLICT_OF_INTEREST),  # I4
    ],
    ids=["I1", "I2-other", "I2-none", "I3", "I4"],
)
def test_dt28_exclusions(kwargs, code):
    the_factory = factory(1, [cap()], **kwargs)
    assert evaluate_factory(rfq(), the_factory).excluded == (code,)
    assert suggest(rfq(), [the_factory], limit=10) == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"governorate": CAIRO},
        {"governorate": ALEX, "coverage_all": True},
        {"governorate": None, "coverage": (CAIRO,)},
    ],
    ids=["own", "coverage_all", "covered_governorate"],
)
def test_i2_serves_the_delivery_governorate_like_the_directory(kwargs):
    assert org_ids(
        suggest(rfq(delivery=CAIRO), [factory(1, [cap()], **kwargs)], limit=10)
    )


I5_CASES = [
    ("all-none", [item(1, packaging=BAG)], False),
    ("all-below", [item(1, quantity="1")], False),
    ("none-and-below", [item(1, packaging=BAG), item(2, quantity="1")], False),
    ("one-possible", [item(1, material=PET), item(2, packaging=BAG)], True),
    ("one-confirmed-rest-below", [item(1), item(2, quantity="1")], True),
]


@pytest.mark.parametrize(
    ("items", "shown"),
    [case[1:] for case in I5_CASES],
    ids=[case[0] for case in I5_CASES],
)
def test_i5_matrix_hides_factories_covering_no_item_d5(items, shown):
    result = suggest(rfq(*items), [factory(1, [cap(moq=500)])], limit=10)
    assert bool(result) is shown


def test_i5_reasons_accumulate():
    evaluation = evaluate_factory(
        rfq(item(packaging=BAG)), factory(1, [cap()], listed=False, invited=True)
    )
    assert evaluation.excluded == (
        c.EXCLUDED_NOT_LISTED,
        c.EXCLUDED_INVITATION_EXISTS,
        c.EXCLUDED_NO_COVERED_ITEM,
    )


@dt("DT-29")
def test_dt29_one_factory_per_organization():
    with pytest.raises(ValueError, match="DT-29"):
        suggest(rfq(), [factory(1, [cap()]), factory(1, [cap()])], limit=10)
    result = suggest(rfq(), [factory(1, [cap()]), factory(2, [cap()])], limit=10)
    assert len(set(org_ids(result))) == 2


# ───────────────── order and limit: DT-30, DT-31 (D4a) ─────────────────


@dt("DT-30")
def test_dt30_limit_applies_after_ordering():
    factories = [factory(n, [cap()], name_rank=10 - n) for n in range(1, 6)]
    everything = suggest(rfq(), factories, limit=10)
    assert suggest(rfq(), factories, limit=2) == everything[:2]
    assert org_ids(everything[:2]) == [uid(0x9005), uid(0x9004)]
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            suggest(rfq(), factories, limit=bad)  # type: ignore[arg-type]


@dt("DT-31")
def test_dt31_key1_specified_coverage_beats_more_total_coverage():
    """A covers the typed item with an explicit type (K1 = 1). B covers all
    three items, the typed one only through a blank capability (K1 = 0), so
    B is ahead on every later key: K1 alone decides."""
    the_rfq = rfq(
        item(1),
        item(2, packaging=BAG, product_type=None),
        item(3, packaging=BAG, product_type=None),
    )
    a = factory(1, [cap(1)], name_rank=9)
    b = factory(
        2,
        [cap(2, product_type=None), cap(3, packaging=BAG, product_type=None)],
        name_rank=0,
    )
    result = suggest(the_rfq, [b, a], limit=10)
    assert [e.keys for e in result] == [(1, 1, 1, 1), (0, 2, 3, 2)]


def test_dt31_key2_untyped_coverage_beats_blank_coverage():
    """Equal K1; A is ahead on K1+U, B on K1+U+B: K1+U decides."""
    the_rfq = rfq(
        item(1),
        item(2, packaging=BAG, product_type=None),
        item(3, product_type=SHOE),
        item(4, product_type=SHOE),
    )
    a = factory(1, [cap(1), cap(2, packaging=BAG, product_type=None)], name_rank=9)
    b = factory(2, [cap(3), cap(4, product_type=None, sort_order=1)], name_rank=0)
    result = suggest(the_rfq, [b, a], limit=10)
    assert [e.keys for e in result] == [(1, 2, 2, 2), (1, 1, 3, 1)]


def test_dt31_key3_blank_coverage_beats_confirmed_count():
    """Equal K1 and K1+U; A is ahead on K1+U+B, B on C: K1+U+B decides."""
    the_rfq = rfq(item(1), item(2, product_type=SHOE))
    a = factory(1, [cap(1, materials=(PET,)), cap(2, product_type=None)], name_rank=9)
    b = factory(2, [cap(3)], name_rank=0)
    result = suggest(the_rfq, [b, a], limit=10)
    assert [e.keys for e in result] == [(1, 1, 2, 0), (1, 1, 1, 1)]


def test_dt31_key4_confirmed_count_breaks_equal_coverage():
    a = factory(1, [cap(1, materials=(PET,))], name_rank=0)  # Possible
    b = factory(2, [cap(2)], name_rank=9)  # Confirmed
    result = suggest(rfq(), [a, b], limit=10)
    assert org_ids(result) == [uid(0x9002), uid(0x9001)]


def test_dt31_then_name_order_then_id():
    """The caller supplies the name order (collation is not reproduced);
    equal names fall back to the ID: 128-bit unsigned, as PostgreSQL."""
    low_first_byte = UUID("00ffffff-ffff-ffff-ffff-ffffffffffff")
    high_first_byte = UUID("ff000000-0000-0000-0000-000000000000")
    low_last_byte = UUID("ff000000-0000-0000-0000-000000000001")
    by_name = suggest(
        rfq(),
        [factory(1, [cap()], name_rank=2), factory(2, [cap()], name_rank=1)],
        limit=10,
    )
    assert org_ids(by_name) == [uid(0x9002), uid(0x9001)]
    by_id = suggest(
        rfq(),
        [
            factory(1, [cap()], name_rank=0, org_id=low_last_byte),
            factory(2, [cap()], name_rank=0, org_id=low_first_byte),
            factory(3, [cap()], name_rank=0, org_id=high_first_byte),
        ],
        limit=10,
    )
    assert org_ids(by_id) == [low_first_byte, high_first_byte, low_last_byte]


def test_r3_pending_material_survives_a_factory_resave_until_staff_map_it():
    """A-8.2 (R-3): a missing material stays ``not_stated_by_factory`` while
    the archive row awaits mapping, whatever materials the factory re-saves;
    only a staff mapping (pending false) makes it ``not_listed_by_factory``.
    A re-save that lists the item's material confirms it either way."""
    foil = uid(0x32)  # another material, saved by the factory
    the_item = item(material=KRAFT)
    before = cap(materials=(PET,), pending=True)
    resaved = cap(materials=(foil,), pending=True)
    mapped = cap(materials=(foil,), pending=False)
    assert one(the_item, before).material == c.MATERIAL_NOT_STATED
    assert one(the_item, resaved).material == c.MATERIAL_NOT_STATED
    assert one(the_item, mapped).material == c.MATERIAL_NOT_LISTED
    for pending in (True, False):
        listed = cap(materials=(PET, KRAFT), pending=pending)
        assert one(the_item, listed).material == c.MATERIAL_CONFIRMED
    # The status changes nothing else: same rank and u, only the label.
    assert evaluate_pair(the_item, resaved) == dataclasses.replace(
        evaluate_pair(the_item, mapped), material=c.MATERIAL_NOT_STATED
    )


# ───────────────── PT1 to PT11 ─────────────────


def test_pt1_explicit_type_everything_met_is_confirmed_and_counts():
    evaluation = evaluate_factory(rfq(item()), factory(1, [cap()]))
    result = evaluation.items[0]
    assert (result.fit, result.product_type) == (
        c.FIT_CONFIRMED,
        c.PRODUCT_TYPE_CONFIRMED,
    )
    assert evaluation.k1 == 1


def test_pt2_blank_capability_is_possible_never_confirmed_and_never_counts():
    evaluation = evaluate_factory(rfq(item()), factory(1, [cap(product_type=None)]))
    result = evaluation.items[0]
    assert (result.fit, result.product_type) == (
        c.FIT_POSSIBLE,
        c.PRODUCT_TYPE_NOT_STATED,
    )
    assert (evaluation.k1, evaluation.b) == (0, 1)


@pytest.mark.parametrize("cap_type", [PIZZA, None], ids=["PT3-typed", "PT4-blank"])
def test_pt3_pt4_untyped_item_is_not_applicable_can_be_confirmed_never_counts(cap_type):
    evaluation = evaluate_factory(
        rfq(item(product_type=None)), factory(1, [cap(product_type=cap_type)])
    )
    result = evaluation.items[0]
    assert (result.fit, result.product_type) == (
        c.FIT_CONFIRMED,
        c.PRODUCT_TYPE_NOT_APPLICABLE,
    )
    assert (evaluation.k1, evaluation.u) == (0, 1)


def test_pt5_different_product_types_never_match():
    assert one(item(product_type=PIZZA), cap(product_type=SHOE)).fit == c.FIT_NONE


def test_pt6_below_minimum_explicit_loses_to_blank_that_meets_and_never_counts():
    explicit_below = cap(1, moq=5000)
    blank_meets = cap(2, product_type=None, moq=10)
    evaluation = evaluate_factory(
        rfq(item(quantity="1000")), factory(1, [explicit_below, blank_meets])
    )
    result = evaluation.items[0]
    assert (result.fit, result.product_type) == (
        c.FIT_POSSIBLE,
        c.PRODUCT_TYPE_NOT_STATED,
    )
    assert (evaluation.k1, evaluation.b, evaluation.below_minimum) == (0, 1, 0)


def test_pt7_explicit_possible_beats_blank_all_met_and_counts():
    explicit_possible = cap(1, materials=(PET,))
    blank_all_met = cap(2, product_type=None)
    evaluation = evaluate_factory(
        rfq(item()), factory(1, [blank_all_met, explicit_possible])
    )
    result = evaluation.items[0]
    assert (result.fit, result.rank) == (c.FIT_POSSIBLE, c.RANK_POSSIBLE_TYPE_CONFIRMED)
    assert result.product_type == c.PRODUCT_TYPE_CONFIRMED
    assert evaluation.k1 == 1


def test_pt8_untyped_rfq_orders_by_total_coverage_then_confirmed_then_name_and_id():
    the_rfq = rfq(item(1, product_type=None), item(2, packaging=BAG, product_type=None))
    two_items = factory(
        1, [cap(1), cap(2, packaging=BAG, materials=(PET,))], name_rank=5
    )
    one_confirmed = factory(2, [cap(3)], name_rank=0)
    one_possible = factory(3, [cap(4, materials=(PET,))], name_rank=0)
    one_possible_same_name = factory(4, [cap(5, materials=(PET,))], name_rank=0)
    result = suggest(
        the_rfq,
        [one_possible_same_name, one_possible, one_confirmed, two_items],
        limit=10,
    )
    assert all(e.k1 == 0 and e.b == 0 for e in result)
    assert org_ids(result) == [uid(0x9001), uid(0x9002), uid(0x9003), uid(0x9004)]


def test_pt10_pins_the_r4_prime_residual_y_above_x():
    """X: box/pizza twice. Y: box/pizza and box/blank. RFQ: pizza box and
    shoe box. Under the approved policy (D4a, option (b)) Y ranks above X.
    Option (b) does not remove R4′; this test makes any change deliberate."""
    the_rfq = rfq(item(1, product_type=PIZZA), item(2, product_type=SHOE))
    x = factory(1, [cap(1), cap(2)], name_rank=0)
    y = factory(2, [cap(3), cap(4, product_type=None)], name_rank=9)
    result = suggest(the_rfq, [x, y], limit=10)
    assert org_ids(result) == [uid(0x9002), uid(0x9001)]
    assert [e.keys for e in result] == [(1, 1, 2, 1), (1, 1, 1, 1)]


@pytest.mark.parametrize(
    ("quantity", "materials", "fit"),
    [
        ("1000", (KRAFT,), c.FIT_CONFIRMED),
        ("1000", (PET,), c.FIT_POSSIBLE),
        ("1", (KRAFT,), c.FIT_BELOW_MINIMUM),
    ],
)
def test_pt11_not_applicable_items_never_count_toward_k1(quantity, materials, fit):
    evaluation = evaluate_factory(
        rfq(item(product_type=None, quantity=quantity)),
        factory(1, [cap(materials=materials)]),
    )
    assert evaluation.items[0].fit == fit
    assert evaluation.k1 == 0
    none = evaluate_factory(
        rfq(item(product_type=None, packaging=BAG)), factory(1, [cap()])
    )
    assert (none.items[0].fit, none.k1) == (c.FIT_NONE, 0)


# ───────────────── contract: purity, inputs, determinism ─────────────────

RULES_FILE = Path(rules.__file__)


def test_oracle_imports_only_the_standard_library_and_its_constants():
    allowed = {
        "collections.abc",
        "dataclasses",
        "decimal",
        "uuid",
        "packly.modules.sourcing.matching",
    }
    for path in (RULES_FILE, RULES_FILE.with_name("constants.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                names = {node.module or ""}
            else:
                continue
            assert names <= allowed | {"typing"}, (path.name, names)


def test_oracle_loads_without_sqlalchemy_fastapi_redis_or_a_driver():
    code = (
        "import sys, packly.modules.sourcing.matching.rules\n"
        "bad = [m for m in ('sqlalchemy', 'fastapi', 'starlette', 'redis', 'asyncpg',"
        " 'httpx', 'pydantic') if m in sys.modules]\n"
        "print(bad); sys.exit(1 if bad else 0)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_no_float_in_the_oracle():
    tree = ast.parse(RULES_FILE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        assert not (isinstance(node, ast.Name) and node.id == "float")
        assert not (isinstance(node, ast.Constant) and isinstance(node.value, float))


def test_inputs_are_validated():
    with pytest.raises(ValueError):
        Rfq(CAIRO, ())
    with pytest.raises(ValueError):
        Rfq(CAIRO, (item(1), item(1)))
    with pytest.raises(ValueError):
        factory(1, [cap(1), cap(1)])
    with pytest.raises(TypeError):
        Capability(uid(1), "product", BOX, None, {KRAFT}, 1, "piece", 0, False, False)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Factory(uid(1), 0, True, CAIRO, False, frozenset(), False, False, [cap()])  # type: ignore[arg-type]


def test_inputs_are_not_mutated_and_results_are_deterministic():
    the_rfq = rfq(item(2), item(1, product_type=None))
    factories = [factory(2, [cap(1), cap(2, product_type=None)]), factory(1, [cap(3)])]
    before = (copy.deepcopy(the_rfq), copy.deepcopy(factories))
    first = suggest(the_rfq, factories, limit=10)
    assert (the_rfq, factories) == before
    assert [f.organization_id for f in factories] == [uid(0x9002), uid(0x9001)]
    assert suggest(the_rfq, factories, limit=10) == first
    with pytest.raises(dataclasses.FrozenInstanceError):
        the_rfq.items[0].quantity = Decimal(1)  # type: ignore[misc]


# ───────────────── property tests (E2: seeded, in-house) ─────────────────

SEEDS = range(400)
UNITS = ("piece", "kg")


def random_world(seed: int) -> tuple[Rfq, list[Factory]]:
    rnd = random.Random(seed)
    packs = [uid(0x100 + n) for n in range(3)]
    types = [uid(0x200 + n) for n in range(3)]
    mats = [uid(0x300 + n) for n in range(4)]
    govs = [uid(0x400 + n) for n in range(3)]

    def random_item(position: int) -> Item:
        return Item(
            position,
            rnd.choice(packs),
            rnd.choice([*types, None]),
            rnd.choice(mats),
            Decimal(rnd.randint(1, 3_000_000)) / 1000,
            rnd.choice(UNITS),
        )

    items: list[Item] = []
    for position in range(1, rnd.randint(1, 6) + 1):
        if items and rnd.random() < 0.2:  # a repeated line (D14d)
            items.append(dataclasses.replace(rnd.choice(items), position=position))
        else:
            items.append(random_item(position))
    the_rfq = Rfq(rnd.choice(govs), tuple(rnd.sample(items, len(items))))

    factories = []
    for _ in range(rnd.randint(1, 7)):
        caps: list[Capability] = []
        for _ in range(rnd.randint(0, 5)):
            if caps and rnd.random() < 0.15:  # a duplicate capability (D14a)
                caps.append(
                    dataclasses.replace(
                        rnd.choice(caps), id=UUID(int=rnd.getrandbits(128))
                    )
                )
                continue
            caps.append(
                Capability(
                    id=UUID(int=rnd.getrandbits(128)),
                    offering="product" if rnd.random() < 0.9 else "service",
                    packaging_type_id=rnd.choice([*packs, None]),
                    product_type_id=rnd.choice([*types, None]),
                    material_ids=frozenset(rnd.sample(mats, rnd.randint(0, 3))),
                    moq=rnd.randint(1, 2000),
                    moq_unit=rnd.choice(UNITS),
                    sort_order=rnd.randint(0, 2),
                    legacy_moq=rnd.random() < 0.2,
                    material_mapping_pending=rnd.random() < 0.2,
                )
            )
        factories.append(
            Factory(
                organization_id=UUID(int=rnd.getrandbits(128)),
                name_rank=rnd.randint(0, 3),
                listed=rnd.random() < 0.85,
                governorate_id=rnd.choice([*govs, None]),
                coverage_all=rnd.random() < 0.2,
                coverage_governorate_ids=frozenset(rnd.sample(govs, rnd.randint(0, 2))),
                has_active_invitation=rnd.random() < 0.1,
                conflict_of_interest=rnd.random() < 0.1,
                capabilities=tuple(caps),
            )
        )
    return the_rfq, factories


def test_property_invariants_order_and_inclusion():
    for seed in SEEDS:
        the_rfq, factories = random_world(seed)
        evaluations = [evaluate_factory(the_rfq, f) for f in factories]
        for evaluation in evaluations:
            assert_invariants(evaluation, the_rfq, f"seed={seed}")
        limit = random.Random(seed).randint(1, 8)
        result = suggest(the_rfq, factories, limit=limit)
        expected = sorted(
            (e for e in evaluations if e.included), key=rules.ranking_key
        )[:limit]
        assert list(result) == expected, f"seed={seed}"
        keys = [rules.ranking_key(e) for e in result]
        assert keys == sorted(keys) and len(set(keys)) == len(keys), f"seed={seed}"
        assert all(e.covered >= 1 for e in result), f"seed={seed}"


def test_property_input_order_never_changes_the_result():
    for seed in SEEDS:
        the_rfq, factories = random_world(seed)
        rnd = random.Random(10_000 + seed)
        shuffled_rfq = Rfq(
            the_rfq.delivery_governorate_id,
            tuple(rnd.sample(the_rfq.items, len(the_rfq.items))),
        )
        shuffled = [
            dataclasses.replace(
                f, capabilities=tuple(rnd.sample(f.capabilities, len(f.capabilities)))
            )
            for f in rnd.sample(factories, len(factories))
        ]
        assert suggest(shuffled_rfq, shuffled, limit=50) == suggest(
            the_rfq, factories, limit=50
        ), f"seed={seed}"


WORST = 5  # rank of an item with no candidate, for G2 comparisons


def test_pt9_blanking_a_product_type_g1_g2_g3():
    """PT9. For every capability with a product type p, blanking it:
    G1 K1 never rises (and U is unchanged); G2 items typed p or untyped
    never get a better fit; G3 with no other p capability and a p item
    covered with type confirmed, the factory's keys strictly fall."""
    checked_g3 = 0
    for seed in SEEDS:
        the_rfq, factories = random_world(seed)
        for f in factories:
            before = evaluate_factory(the_rfq, f)
            for index, capability in enumerate(f.capabilities):
                p = capability.product_type_id
                if p is None:
                    continue
                caps = list(f.capabilities)
                caps[index] = dataclasses.replace(capability, product_type_id=None)
                after = evaluate_factory(
                    the_rfq, dataclasses.replace(f, capabilities=tuple(caps))
                )
                context = f"seed={seed} capability={capability.id}"
                assert after.k1 <= before.k1, context  # G1
                assert after.u == before.u, context
                types = {i.position: i.product_type_id for i in the_rfq.items}
                for old, new in zip(before.items, after.items, strict=True):
                    if types[old.position] in (p, None):  # G2
                        assert (new.rank or WORST) >= (old.rank or WORST), context
                others = [
                    x
                    for i, x in enumerate(f.capabilities)
                    if i != index and x.product_type_id == p
                ]
                covered_p = any(
                    types[r.position] == p
                    and r.product_type == c.PRODUCT_TYPE_CONFIRMED
                    and r.rank in c.COVERED_RANKS
                    for r in before.items
                )
                if not others and covered_p:  # G3
                    assert after.keys < before.keys, context
                    checked_g3 += 1
    assert checked_g3 > 50  # the generator does reach G3


def test_every_decision_table_row_has_a_named_test():
    assert ALL_ROWS - COVERED == set()
