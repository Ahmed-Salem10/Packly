"""Phase 6A.4: SQL matcher rows to the oracle's ``FactoryEvaluation``.

A pure conversion: no rule is re-applied here. Every value (fit, rank,
statuses, counts, exclusion codes) comes from the statement in
``matching/query.py``, so comparing the result with the oracle compares the
SQL with the oracle, not the adapter with itself.

Every RFQ item appears, in position order, unmatched ones included (their
rank and statuses are ``None``, fit ``none``). The statement returns nothing
that identifies the chosen capability, and neither does this. The statement
returns no quantity, so no ``Decimal`` value passes through here; counts are
integers.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from packly.modules.sourcing.matching.rules import FactoryEvaluation, ItemResult

ITEM_COLUMNS = ("positions", "fits", "ranks", "product_types", "materials", "moqs")
COUNT_COLUMNS = (
    "covered",
    "confirmed",
    "below_minimum",
    "not_matched",
    "k1",
    "u",
    "b",
)


def _int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    return value


def to_evaluation(row: Mapping[str, Any]) -> FactoryEvaluation:
    """One statement row as a ``FactoryEvaluation``."""
    columns: list[Sequence[Any]] = [row[name] for name in ITEM_COLUMNS]
    lengths = {len(column) for column in columns}
    if len(lengths) != 1:
        raise ValueError(f"item arrays differ in length: {sorted(lengths)}")
    items = tuple(
        ItemResult(
            position=_int(position, "position"),
            fit=fit,
            rank=None if rank is None else _int(rank, "rank"),
            product_type=product_type,
            material=material,
            moq=moq,
        )
        for position, fit, rank, product_type, material, moq in zip(
            *columns, strict=True
        )
    )
    counts = {name: _int(row[name], name) for name in COUNT_COLUMNS}
    return FactoryEvaluation(
        organization_id=row["organization_id"],
        name_rank=_int(row["name_rank"], "name_rank"),
        items=items,
        excluded=tuple(row["excluded"]),
        **counts,
    )


def to_evaluations(rows: Iterable[Mapping[str, Any]]) -> tuple[FactoryEvaluation, ...]:
    """Rows in statement order (best first for ``suggestions``)."""
    return tuple(to_evaluation(row) for row in rows)
