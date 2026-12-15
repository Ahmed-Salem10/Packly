"""Step 5.2: quotation arithmetic (U-01–U-03; PD5-25, PD5-26, PD5-42)."""

import random
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from packly.core.errors import AppError
from packly.modules.sourcing import money


@pytest.mark.parametrize(
    ("quantity", "price", "expected"),
    [
        ("1", "0.005", "0.01"),  # half up at the boundary
        ("1", "0.0049", "0.00"),
        ("3", "0.0050", "0.02"),  # 0.015 → 0.02
        ("1000", "2.5", "2500.00"),
        ("1.333", "1.2345", "1.65"),  # 1.6455885 → 1.65
        ("0.001", "0.0001", "0.00"),
        ("12.5", "0.0002", "0.00"),  # 0.0025 → 0.00
        ("2", "0.0025", "0.01"),  # 0.005 → 0.01
    ],
)
def test_u01_line_total_half_up(quantity, price, expected):
    assert money.line_total(D(quantity), D(price)) == D(expected)


def test_u02_totals_with_vat_and_charges():
    t = money.totals([D("100.00"), D("50.55")], [D("20.00")], "vat_added", D(14))
    assert t.items_subtotal == D("150.55")
    assert t.charges_total == D("20.00")
    assert t.total_excluding_vat == D("170.55")
    assert t.tax_amount == D("23.88")  # 23.877 → 23.88, once on items + charges
    assert t.total == D("194.43")


@pytest.mark.parametrize(
    ("treatment", "rate", "tax"),
    [
        ("no_vat", "0", "0.00"),
        ("vat_added", "0.01", "0.01"),
        ("vat_added", "100", "100.00"),
    ],
)
def test_u02_rates(treatment, rate, tax):
    t = money.totals([D("100.00")], [], treatment, D(rate))
    assert t.tax_amount == D(tax) and t.charges_total == D("0.00")


@pytest.mark.parametrize(("treatment", "rate"), [("no_vat", "14"), ("vat_added", "0")])
def test_u02_vat_rate_invalid(treatment, rate):
    with pytest.raises(AppError) as info:
        money.totals([D("1.00")], [], treatment, D(rate))
    assert info.value.code == "vat_rate_invalid"


def test_u02_amount_too_large_boundary():
    top = D("999999999999.99")
    assert money.totals([top], [], "no_vat", D(0)).total == top
    with pytest.raises(AppError) as info:
        money.totals([top, D("0.01")], [], "no_vat", D(0))
    assert info.value.code == "amount_too_large"
    with pytest.raises(AppError):
        money.totals([D("900000000000.00")], [], "vat_added", D(14))  # total ≥ 10^12
    with pytest.raises(AppError):
        money.line_total(D(1000000), D(1000000))


async def test_u03_parity_with_postgresql_round(db_session):
    rng = random.Random(5203)
    cases = []
    for _ in range(1000):
        q = D(rng.randint(1, 10**7)) / D(1000)  # three decimals
        p = D(rng.randint(0, 10**8)) / D(10**4)  # four decimals
        cases.append((q, p))
    rows = await db_session.execute(
        text(
            "SELECT round(q * p, 2) FROM unnest(CAST(:q AS numeric[]),"
            " CAST(:p AS numeric[])) WITH ORDINALITY AS t(q, p, n) ORDER BY n"
        ),
        {"q": [c[0] for c in cases], "p": [c[1] for c in cases]},
    )
    expected = [r[0] for r in rows]
    assert [money.line_total(q, p) for q, p in cases] == expected
