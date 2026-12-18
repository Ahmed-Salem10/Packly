"""Step 6A.8a: evaluation utilities (no database, no thresholds).

Hand-computed cases for the per-RFQ precision metrics and checks of the
Wilson bounds and the order-statistic ranks against their definitions."""

import math
from fractions import Fraction
from statistics import NormalDist

import pytest

from tools.eval.metrics import cp_at_5, r2_band, true_p_at_5
from tools.eval.stats import quantile_ci_ranks, wilson_lower, wilson_upper

# ───────────────────────── CP@5 and true P@5 ─────────────────────────

RANKED = ["a", "b", "c", "d", "e", "f", "g"]


@pytest.mark.parametrize(
    ("relevant", "cp", "p5"),
    [
        # R₂ = 1 (B1): hit@5.
        ({"c"}, Fraction(1), Fraction(1, 5)),
        ({"f"}, Fraction(0), Fraction(0)),
        # R₂ = 3 (B2): recall@5.
        ({"a", "e", "g"}, Fraction(2, 3), Fraction(2, 5)),
        ({"a", "b", "c"}, Fraction(1), Fraction(3, 5)),
        # R₂ = 6 (B3): P@5; a relevant factory the matcher never ranked counts.
        ({"a", "c", "e", "f", "g", "zz"}, Fraction(3, 5), Fraction(3, 5)),
        # Relevant factories absent from the suggestions entirely.
        ({"x", "y"}, Fraction(0), Fraction(0)),
    ],
)
def test_cp_at_5_and_true_p_at_5(relevant, cp, p5):
    assert cp_at_5(RANKED, relevant) == cp
    assert true_p_at_5(RANKED, relevant) == p5


def test_r2_zero_is_excluded_not_scored():
    assert cp_at_5(RANKED, set()) is None
    assert true_p_at_5(RANKED, set()) == 0


def test_short_and_empty_lists():
    # Fewer than 5 suggestions: CP@5 is not penalised for empty slots ...
    assert cp_at_5(["a", "b"], {"a", "b"}) == 1
    # ... true P@5 is (fixed denominator 5).
    assert true_p_at_5(["a", "b"], {"a", "b"}) == Fraction(2, 5)
    assert cp_at_5([], {"a"}) == 0


def test_repeated_factory_is_rejected():
    with pytest.raises(ValueError):
        cp_at_5(["a", "a", "b"], {"a"})


@pytest.mark.parametrize(
    ("r2", "band"), [(0, None), (1, "B1"), (2, "B2"), (4, "B2"), (5, "B3"), (40, "B3")]
)
def test_r2_bands(r2, band):
    assert r2_band(r2) == band


def test_negative_r2_is_rejected():
    with pytest.raises(ValueError):
        r2_band(-1)


# ───────────────────────── Wilson bounds ─────────────────────────


@pytest.mark.parametrize(("s", "n"), [(1, 10), (9, 10), (1800, 2000), (1790, 2000)])
@pytest.mark.parametrize("confidence", [0.95, 0.99])
def test_wilson_bounds_solve_the_score_equation(s, n, confidence):
    """The Wilson bound p₀ is where the score statistic equals z:
    |p̂ − p₀| / sqrt(p₀(1 − p₀)/n) = z."""
    z = NormalDist().inv_cdf(confidence)
    p_hat = s / n
    for bound in (wilson_lower(s, n, confidence), wilson_upper(s, n, confidence)):
        score = abs(p_hat - bound) / math.sqrt(bound * (1 - bound) / n)
        assert score == pytest.approx(z, rel=1e-9)
    assert wilson_lower(s, n, confidence) < p_hat < wilson_upper(s, n, confidence)


def test_wilson_edges():
    z2 = NormalDist().inv_cdf(0.95) ** 2
    assert wilson_lower(0, 10) == 0.0
    assert wilson_upper(0, 10) == pytest.approx((z2 / 10) / (1 + z2 / 10))
    assert wilson_upper(10, 10) == 1.0
    assert wilson_lower(10, 10) == pytest.approx(1 / (1 + z2 / 10))


def test_wilson_lower_bound_tightens_with_more_replications():
    assert wilson_lower(900, 1000) < wilson_lower(1800, 2000) < 0.9


@pytest.mark.parametrize(
    ("s", "n", "confidence"), [(1, 0, 0.95), (-1, 5, 0.95), (6, 5, 0.95), (1, 5, 0.4)]
)
def test_wilson_rejects_bad_input(s, n, confidence):
    with pytest.raises(ValueError):
        wilson_lower(s, n, confidence)


# ───────────────────────── quantile ranks ─────────────────────────


def binom_cdf(k: int, n: int, q: Fraction) -> Fraction:
    """Independent reference: a direct sum, term by term."""
    return sum(
        (
            Fraction(math.comb(n, i)) * q**i * (1 - q) ** (n - i)
            for i in range(max(k + 1, 0))
        ),
        Fraction(0),
    )


@pytest.mark.parametrize(
    ("n", "q"), [(20, Fraction(1, 2)), (60, Fraction(9, 10)), (100, Fraction(95, 100))]
)
def test_quantile_ranks_meet_their_definition(n, q):
    alpha_half = Fraction(1, 40)  # (1 − 0.95) / 2
    low, high, coverage = quantile_ci_ranks(n, q)
    assert 1 <= low < high <= n
    # Each tail at most α/2 ...
    assert binom_cdf(low - 1, n, q) <= alpha_half
    assert 1 - binom_cdf(high - 1, n, q) <= alpha_half
    # ... and the interval is the narrowest such (one more rank breaks a tail).
    assert binom_cdf(low, n, q) > alpha_half
    assert 1 - binom_cdf(high - 2, n, q) > alpha_half
    assert coverage == binom_cdf(high - 1, n, q) - binom_cdf(low - 1, n, q)
    assert coverage >= Fraction(95, 100)


def test_p95_ranks_for_500_samples_bracket_the_point_estimate():
    low, high, coverage = quantile_ci_ranks(500, Fraction(95, 100))
    assert low < 475 < high  # 475 = ceil(0.95 × 500)
    assert coverage >= Fraction(95, 100)


def test_too_few_samples_for_a_p95_interval():
    with pytest.raises(ValueError):
        quantile_ci_ranks(20, Fraction(95, 100))
