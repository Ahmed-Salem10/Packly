"""Quotation arithmetic (PD5-25, PD5-26, PD5-42; data model section 3).

``Decimal`` only. Line totals and the VAT amount are rounded half up to two
places (PostgreSQL's ``round(numeric, 2)`` is half away from zero, which is
the same for the non-negative values allowed; the CHECKs re-verify it).
Prices and charges exclude VAT; VAT, when ``vat_added``, applies once to
items plus charges. Any computed amount that would reach 10^12 is refused
before anything is written (``NUMERIC(14,2)`` would overflow).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from packly.core.errors import AppError

CENT = Decimal("0.01")
LIMIT = Decimal(10) ** 12


def amount_too_large() -> AppError:
    return AppError("amount_too_large", "A computed amount is too large", status=422)


def vat_rate_invalid() -> AppError:
    return AppError(
        "vat_rate_invalid",
        "no_vat needs rate 0; vat_added needs a rate above 0",
        status=422,
    )


def money(value: Decimal) -> Decimal:
    if value >= LIMIT:
        raise amount_too_large()
    return value


def line_total(quantity: Decimal, unit_price: Decimal) -> Decimal:
    return money((quantity * unit_price).quantize(CENT, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Totals:
    items_subtotal: Decimal
    charges_total: Decimal
    tax_amount: Decimal
    total: Decimal

    @property
    def total_excluding_vat(self) -> Decimal:
        return self.items_subtotal + self.charges_total


def check_vat(treatment: str, rate: Decimal) -> None:
    if (treatment == "no_vat") != (rate == 0):
        raise vat_rate_invalid()


def totals(
    line_totals: list[Decimal], charges: list[Decimal], treatment: str, rate: Decimal
) -> Totals:
    check_vat(treatment, rate)
    items = money(sum(line_totals, Decimal("0.00")))
    charged = money(sum(charges, Decimal("0.00")))
    base = money(items + charged)
    tax = money((base * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP))
    return Totals(items, charged, tax, money(base + tax))
