"""Statistics for small samples (DESIGN.md 2.3): Wilson, the cluster bootstrap, paired differences.

With 15 to 30 questions every score is a rough number, and the interval says how rough.

* **Wilson** for one value per question (pass^k, "nothing fits" said): a 95% interval for a share
  of independent tries that, unlike the plain "p +/- 1.96 standard errors", stays inside 0..1
  and is sensible at 0 of 15.
* **Cluster bootstrap** for pooled shares (limits broken %, unfit %): the towns of one question
  share its difficulty, so whole questions are resampled, with replacement, and the pooled share
  (total broken over total towns, not an average of per-question shares) is computed again each
  time. The middle 95% of those values is the interval (percentile bootstrap).
* **Paired bootstrap** for "is B better than A": both systems answered the same questions, so
  the same resampled questions are used for both and the difference is taken each time.

A cluster is `(numerator, denominator)` for one question, e.g. (broken towns, towns listed). A mean
per question (fitting towns found, cost per answer) is the same with a denominator of 1.
"""

from __future__ import annotations

import math
import random
from typing import Sequence

Z95 = 1.959963984540054  # the 97.5th percentile of the standard normal
RESAMPLES = 10_000
SEED = 1
Cluster = tuple[float, float]


def wilson(successes: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """The Wilson score interval for `successes` of `n`; None when n is 0."""
    if n <= 0:
        return None
    if not 0 <= successes <= n:
        raise ValueError(f"{successes} successes of {n}")
    p = successes / n
    z2 = z * z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """The q-th quantile (0..1) of sorted values, interpolating linearly between ranks."""
    if not sorted_values:
        raise ValueError("no values")
    position = (len(sorted_values) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def ratio(clusters: Sequence[Cluster]) -> float | None:
    """The pooled share: total numerator over total denominator; None when nothing was counted."""
    denominator = sum(c[1] for c in clusters)
    return sum(c[0] for c in clusters) / denominator if denominator else None


def _interval(values: list[float], level: float) -> tuple[float, float] | None:
    if not values:
        return None
    values.sort()
    tail = (1 - level) / 2
    return percentile(values, tail), percentile(values, 1 - tail)


def cluster_bootstrap(clusters: Sequence[Cluster], resamples: int = RESAMPLES, seed: int = SEED,
                      level: float = 0.95) -> tuple[float, float] | None:
    """The percentile interval of the pooled share, resampling whole questions.

    A resample whose questions counted nothing (every denominator 0) has no share and is left out.
    None when there is nothing to resample.
    """
    clusters = list(clusters)
    if not clusters or ratio(clusters) is None:
        return None
    rng = random.Random(seed)
    n = len(clusters)
    values = []
    for _ in range(resamples):
        drawn = [clusters[i] for i in rng.choices(range(n), k=n)]
        share = ratio(drawn)
        if share is not None:
            values.append(share)
    return _interval(values, level)


def paired_difference(a: Sequence[Cluster], b: Sequence[Cluster], resamples: int = RESAMPLES,
                      seed: int = SEED, level: float = 0.95) -> tuple[float, float, float] | None:
    """A minus B and its paired percentile interval: (difference, low, high).

    `a[i]` and `b[i]` must be the same question; only questions both systems answered belong here.
    """
    if len(a) != len(b):
        raise ValueError(f"paired clusters differ in length: {len(a)} and {len(b)}")
    a, b = list(a), list(b)
    if not a or ratio(a) is None or ratio(b) is None:
        return None
    rng = random.Random(seed)
    n = len(a)
    values = []
    for _ in range(resamples):
        drawn = rng.choices(range(n), k=n)
        share_a, share_b = ratio([a[i] for i in drawn]), ratio([b[i] for i in drawn])
        if share_a is not None and share_b is not None:
            values.append(share_a - share_b)
    interval = _interval(values, level)
    return (ratio(a) - ratio(b), *interval) if interval else None


def median(values: Sequence[float]) -> float | None:
    return percentile(sorted(values), 0.5) if values else None


def slowest_share(values: Sequence[float], share: float = 0.95) -> float | None:
    """The value below which `share` of the values lie (the slowest 5% start above it)."""
    return percentile(sorted(values), share) if values else None
