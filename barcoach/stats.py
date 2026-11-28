"""Deterministic statistics for `explore` and `trends` -- stdlib only (spec 4a section 3).
The sign test is exact; Mann-Whitney uses the normal approximation."""

from __future__ import annotations

import math
from statistics import NormalDist

Z95 = 1.959963984540054   # two-sided 95 % normal quantile


def sign_test_p(k: int, n: int) -> float:
    """Exact two-sided binomial sign test: k successes in n trials against p = 1/2.
    n = 0 has no evidence either way -> 1.0."""
    if not 0 <= k <= n:
        raise ValueError(f"impossible count: k={k}, n={n}")
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(k, n - k) + 1))
    # at k = n/2 the middle term is counted in both tails, hence the cap
    return min(1.0, 2 * tail / 2**n)


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for the proportion k / n."""
    if n <= 0 or not 0 <= k <= n:
        raise ValueError(f"wilson needs 0 <= k <= n and n > 0: k={k}, n={n}")
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - margin), min(1.0, centre + margin)


def bh_qvalues(ps: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q), in the input order.
    The caller passes one family of tests at a time (explore: one (map, spot)); this function does no grouping."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q = [0.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, ps[i] * m / rank)
        q[i] = running
    return q


def mann_whitney(mine: list[float], peers: list[float]) -> tuple[float, float]:
    """Mann-Whitney U of `mine` against `peers`, higher is better (the caller signs
    the values by the metric's direction). Returns (pct, p):
    pct = U / (n_mine * n_peers), the probability that one of mine beats one peer,
    ties counting half -- the mean of mine's percentiles among the peers;
    p = two-sided, normal approximation with the tie-corrected variance, no
    continuity correction. Every value equal (zero variance) -> (0.5, 1.0)."""
    n1, n2 = len(mine), len(peers)
    if not n1 or not n2:
        raise ValueError(f"mann_whitney needs values on both sides: {n1} mine, {n2} peers")
    if any(v != v for v in (*mine, *peers)):
        raise ValueError("mann_whitney: NaN in the values")
    pooled = sorted([(v, 1) for v in mine] + [(v, 0) for v in peers])
    n = n1 + n2
    rank_sum = 0.0   # of the user's, mid-ranks for tied values
    tie_term = 0     # sum of t^3 - t over the groups of tied values
    i = 0
    while i < n:
        j = i
        while j < n and pooled[j][0] == pooled[i][0]:
            j += 1
        rank_sum += (i + 1 + j) / 2 * sum(is_mine for _, is_mine in pooled[i:j])
        tie_term += (j - i) ** 3 - (j - i)
        i = j
    u = rank_sum - n1 * (n1 + 1) / 2
    var = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))
    if var <= 0:
        return 0.5, 1.0
    z = (u - n1 * n2 / 2) / math.sqrt(var)
    return u / (n1 * n2), 2 * NormalDist().cdf(-abs(z))
