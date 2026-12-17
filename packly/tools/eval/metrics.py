"""Per-RFQ precision metrics (D8-A3, provisionally approved as P-2).

Counts are over the labelled pool of one RFQ: ``relevant`` is the set of
factories with adjudicated grade 2 ("would invite"), so R₂ = len(relevant).
``ranked`` is the suggestion list in rank order (a total order: no ties).

- CP@5 = |relevant ∩ top 5| / min(5, R₂). Undefined, and the RFQ excluded,
  when R₂ = 0. It equals P@5 when R₂ ≥ 5, recall@5 when 2 ≤ R₂ ≤ 4 and hit@5
  when R₂ = 1, which is why it is always reported per R₂ band.
- True P@5 = |relevant ∩ top 5| / 5. Descriptive only (P-2).

No threshold lives here: CP@5 is report-only (O-1 is unresolved).
"""

from collections.abc import Hashable, Sequence
from collections.abc import Set as AbstractSet
from fractions import Fraction
from typing import Literal

K = 5

R2Band = Literal["B1", "B2", "B3"]


def _hits(ranked: Sequence[Hashable], relevant: AbstractSet[Hashable]) -> int:
    top = ranked[:K]
    if len(set(top)) != len(top):
        raise ValueError("ranked list repeats a factory")
    return sum(1 for f in top if f in relevant)


def cp_at_5(
    ranked: Sequence[Hashable], relevant: AbstractSet[Hashable]
) -> Fraction | None:
    """CP@5 as an exact fraction; ``None`` (excluded) when R₂ = 0."""
    r2 = len(relevant)
    if r2 == 0:
        return None
    return Fraction(_hits(ranked, relevant), min(K, r2))


def true_p_at_5(
    ranked: Sequence[Hashable], relevant: AbstractSet[Hashable]
) -> Fraction:
    """Descriptive precision with the fixed denominator 5."""
    return Fraction(_hits(ranked, relevant), K)


def r2_band(r2: int) -> R2Band | None:
    """B1: R₂ = 1; B2: 2 ≤ R₂ ≤ 4; B3: R₂ ≥ 5. ``None`` when R₂ = 0 (excluded)."""
    if r2 < 0:
        raise ValueError("R₂ cannot be negative")
    if r2 == 0:
        return None
    if r2 == 1:
        return "B1"
    return "B2" if r2 <= 4 else "B3"
