"""Exact, assumption-light statistics used by the evaluation and the benchmark.

- One-sided Wilson score bounds for a binomial proportion (Monte Carlo
  power, false-pass and coverage estimates; plan v2 section 2.7). Which
  bounds are *required*, at which level, is not decided here (E10, E14).
- Distribution-free confidence ranks for a quantile from order statistics
  (benchmark p95; plan v2 section 4.1). Targets are not decided here (E8).

Standard library only.
"""

import math
from fractions import Fraction
from statistics import NormalDist


def _z(confidence: float) -> float:
    if not 0.5 < confidence < 1:
        raise ValueError("confidence must lie in (0.5, 1)")
    return NormalDist().inv_cdf(confidence)


def _check(successes: int, n: int) -> None:
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError("successes must lie in [0, n]")


def _wilson(successes: int, n: int, z: float, sign: int) -> float:
    p = successes / n
    z2 = z * z
    centre = p + z2 / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return (centre + sign * spread) / (1 + z2 / n)


def wilson_lower(successes: int, n: int, confidence: float = 0.95) -> float:
    """One-sided lower Wilson score bound at ``confidence``."""
    _check(successes, n)
    return max(0.0, _wilson(successes, n, _z(confidence), -1))


def wilson_upper(successes: int, n: int, confidence: float = 0.95) -> float:
    """One-sided upper Wilson score bound at ``confidence``."""
    _check(successes, n)
    return min(1.0, _wilson(successes, n, _z(confidence), +1))


def _binom_cdf_table(n: int, q: Fraction) -> list[Fraction]:
    """[P(B ≤ k) for k = 0..n] for B ~ Binomial(n, q), exactly.

    With q = a/b, every probability has the denominator bⁿ, so the sums run
    over integers."""
    a, b = q.numerator, q.denominator
    total = b**n
    running, table = 0, []
    for i in range(n + 1):
        running += math.comb(n, i) * a**i * (b - a) ** (n - i)
        table.append(Fraction(running, total))
    return table


def quantile_ci_ranks(
    n: int, q: Fraction, confidence: Fraction = Fraction(95, 100)
) -> tuple[int, int, Fraction]:
    """1-based ranks (l, u) so that [X₍l₎, X₍u₎] covers the q-quantile with
    probability at least ``confidence``, for any continuous distribution.

    With B ~ Binomial(n, q), the coverage is P(l ≤ B ≤ u − 1). Each tail is
    held to at most (1 − confidence) / 2: l is the largest rank with
    P(B ≤ l − 1) ≤ α/2 and u the smallest with P(B ≥ u) ≤ α/2. Returns the
    exact coverage too. Raises if n is too small for such ranks to exist.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 < q < 1 or not 0 < confidence < 1:
        raise ValueError("q and confidence must lie in (0, 1)")
    tail = (1 - confidence) / 2
    cdf = _binom_cdf_table(n, q)  # cdf[k] = P(B ≤ k)
    lows = [rank for rank in range(1, n + 1) if cdf[rank - 1] <= tail]
    highs = [rank for rank in range(1, n + 1) if 1 - cdf[rank - 1] <= tail]
    if not lows or not highs:
        raise ValueError("too few samples for a distribution-free interval")
    low, high = max(lows), min(highs)
    return low, high, cdf[high - 1] - cdf[low - 1]
