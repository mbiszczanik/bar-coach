from __future__ import annotations

import pytest

from barcoach.stats import bh_qvalues, mann_whitney, sign_test_p, wilson


@pytest.mark.parametrize("k,n,p", [
    (9, 10, 0.021484375), (1, 10, 0.021484375), (5, 5, 0.0625), (0, 5, 0.0625),
    (5, 10, 1.0), (0, 0, 1.0), (10, 10, 0.001953125),
])
def test_sign_test_exact_two_sided(k, n, p):
    assert sign_test_p(k, n) == pytest.approx(p)


def test_sign_test_large_n_is_finite_and_symmetric():
    assert sign_test_p(200, 300) == pytest.approx(sign_test_p(100, 300))
    assert 0.0 < sign_test_p(200, 300) < 1e-7


@pytest.mark.parametrize("k,n", [(-1, 5), (6, 5)])
def test_sign_test_rejects_impossible_counts(k, n):
    with pytest.raises(ValueError):
        sign_test_p(k, n)


@pytest.mark.parametrize("k,n,lo,hi", [
    (9, 10, 0.5958499732047615, 0.9821237869049271),
    (0, 5, 0.0, 0.43448246478317476),
    (20, 30, 0.4878005164454384, 0.8076950191632386),
])
def test_wilson_95(k, n, lo, hi):
    got = wilson(k, n)
    assert got == pytest.approx((lo, hi))
    assert 0.0 <= got[0] <= k / n <= got[1] <= 1.0


def test_wilson_needs_trials():
    with pytest.raises(ValueError):
        wilson(0, 0)


def test_bh_textbook_and_monotone():
    assert bh_qvalues([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert bh_qvalues([0.05, 0.05]) == pytest.approx([0.05, 0.05])       # ties
    assert bh_qvalues([0.9, 0.8]) == pytest.approx([0.9, 0.9])           # capped by the larger rank
    assert bh_qvalues([]) == []


@pytest.mark.parametrize("mine,peers,pct,p", [
    ([3.0, 4.0], [1.0, 2.0], 1.0, 0.12133525035848217),   # no overlap: U = 4 of 4; var = 5/3, z = 2 / sqrt(var)
    ([1.0, 2.0], [3.0, 4.0], 0.0, 0.12133525035848217),
    ([5.0] * 3, [5.0] * 4, 0.5, 1.0),                      # every value equal: zero variance
    ([0.0], [0.0, 1.0], 0.25, 0.4795001221869535),         # the tie with 0.0 counts half: U = 0.5 of 2
    # mid-ranks 2 (three 0s), 5 (three 1s), 7 (the 2): R = 2 + 2 + 5 = 9, U = 9 - 6 = 3, pct 3/12;
    # tie-corrected var = 3*4/12 * (8 - (24 + 24) / (7*6)) = 6.857..., z = (3 - 6) / sqrt(var)
    ([0.0, 0.0, 1.0], [0.0, 1.0, 1.0, 2.0], 0.25, 0.25194251515680827),
    ([1.0], [2.0], 0.0, 0.31731050786291415),   # n1 = n2 = 1: var = 1/12 * 3 = 1/4, z = -0.5 / 0.5 = -1
])
def test_mann_whitney_hand_cases(mine, peers, pct, p):
    assert mann_whitney(mine, peers) == pytest.approx((pct, p))


def test_mann_whitney_pct_is_the_mean_percentile_and_symmetric():
    from statistics import fmean

    from barcoach.benchmark import percentile

    mine, peers = [0.0, 0.0, 3.0, 7.0, 7.0, 10.0], [0.0, 1.0, 3.0, 3.0, 7.0, 8.0, 12.0]
    pct, p = mann_whitney(mine, peers)
    assert pct == pytest.approx(fmean(percentile(x, sorted(peers), 1) for x in mine))
    assert mann_whitney(peers, mine) == pytest.approx((1 - pct, p))


def test_mann_whitney_direction_is_the_callers():
    # lower is better: the caller negates, so the user's high idle share loses every comparison
    pct, _ = mann_whitney([-x for x in (0.8, 0.9)], [-x for x in (0.1, 0.2, 0.3)])
    assert pct == 0.0


@pytest.mark.parametrize("mine,peers", [([], [1.0]), ([1.0], [])])
def test_mann_whitney_needs_both_samples(mine, peers):
    with pytest.raises(ValueError):
        mann_whitney(mine, peers)


@pytest.mark.parametrize("mine,peers", [([float("nan")], [1.0]), ([1.0], [float("nan")])])
def test_mann_whitney_rejects_nan(mine, peers):
    with pytest.raises(ValueError):
        mann_whitney(mine, peers)
