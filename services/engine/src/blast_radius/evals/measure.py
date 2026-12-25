"""How good a ranking is, and whether one is better than another. Pure functions.

A ranking is scored against the files that the real commit edited. Two rankings are compared case by case, so that a
case which is hard for both does not blur the difference between them.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import astuple, dataclass
from math import lcm, log2
from statistics import fmean, quantiles
from typing import Literal, Self

RESAMPLES = 10_000
SEED = 20_261_224
_RECALL_UNIT = lcm(*range(1, 11))
"""Recall at 10 is a fraction with a denominator from 1 to 10, so this many times recall is always a whole number."""

_MRR_DEPTH = 50
"""A right file further down counts as not found, or a longer list would score better for its length alone."""

_CHANCE = 0.05
"""Above this p-value, chance alone could have made the difference."""

Verdict = Literal["better", "worse", "no detectable difference"]


@dataclass(frozen=True, slots=True)
class Scores:
    recall_at_10: float
    recall_at_5: float
    hit_at_1: float
    mrr: float
    ndcg_at_10: float

    @classmethod
    def mean(cls, scores: Sequence[Self]) -> Self:
        return cls(*(fmean(column) for column in zip(*map(astuple, scores), strict=True)))


def score(order: Sequence[str], expected: AbstractSet[str]) -> Scores:
    """Recall is capped at the cut-off: of twelve edited files, ten among the first ten is a full score."""
    hits = [position for position, file in enumerate(order, start=1) if file in expected]
    return Scores(
        recall_at_10=sum(position <= 10 for position in hits) / min(10, len(expected)),
        recall_at_5=sum(position <= 5 for position in hits) / min(5, len(expected)),
        hit_at_1=float(1 in hits),
        mrr=1 / hits[0] if hits and hits[0] <= _MRR_DEPTH else 0.0,
        ndcg_at_10=sum(_discount(position) for position in hits if position <= 10) / _ideal(len(expected)),
    )


def at_random(files: int, expected: int) -> Scores:
    """What a shuffled list of all files would score on average. Computed, not drawn."""
    share = expected / files
    first_hit = 0.0
    nothing_yet = 1.0
    for position in range(1, min(files - expected + 1, _MRR_DEPTH) + 1):
        hit_here = expected / (files - position + 1)
        first_hit += nothing_yet * hit_here / position
        nothing_yet *= 1 - hit_here
    return Scores(
        recall_at_10=share * min(10, files) / min(10, expected),
        recall_at_5=share * min(5, files) / min(5, expected),
        hit_at_1=share,
        mrr=first_hit,
        ndcg_at_10=share * sum(_discount(position) for position in range(1, min(10, files) + 1)) / _ideal(expected),
    )


def _discount(position: int) -> float:
    return 1 / log2(position + 1)


def _ideal(expected: int) -> float:
    return sum(_discount(position) for position in range(1, min(10, expected) + 1))


@dataclass(frozen=True, slots=True)
class Comparison:
    """``treatment`` minus ``baseline``, over the same cases in the same order."""

    mean_difference: float
    ci_low: float
    ci_high: float
    p_value: float
    wins: int
    ties: int
    losses: int

    @property
    def verdict(self) -> Verdict:
        """Both tests have to agree. With few cases, the interval alone is too sure of itself."""
        if self.p_value > _CHANCE or self.ci_low <= 0 <= self.ci_high:
            return "no detectable difference"
        return "better" if self.mean_difference > 0 else "worse"


def compare(baseline: Sequence[float], treatment: Sequence[float], *, unit: int = _RECALL_UNIT) -> Comparison:
    """Everything is counted in whole steps of ``1 / unit``, which is exact for recall at 10.

    Decimals leave a rest when they should cancel out, and an interval that ends at zero would then seem to miss it.
    """
    steps = [round((after - before) * unit) for before, after in zip(baseline, treatment, strict=True)]
    low, high = _bootstrap_interval(steps)
    return Comparison(
        mean_difference=fmean(steps) / unit,
        ci_low=low / unit,
        ci_high=high / unit,
        p_value=_sign_flip_p(steps),
        wins=sum(step > 0 for step in steps),
        ties=steps.count(0),
        losses=sum(step < 0 for step in steps),
    )


def _bootstrap_interval(steps: Sequence[int]) -> tuple[float, float]:
    """The middle 95% of the means of samples drawn from the cases with replacement. The seed is fixed."""
    draw = random.Random(SEED)
    means = [fmean(draw.choices(steps, k=len(steps))) for _ in range(RESAMPLES)]
    cuts = quantiles(means, n=40)
    return cuts[0], cuts[-1]


def _sign_flip_p(steps: Sequence[int]) -> float:
    """How often a sum at least this far from zero comes up if the sign of every difference is a coin toss.

    Exact: all 2^n ways are counted, by adding one case at a time to the distribution of the sum.
    """
    ways = Counter({0: 1})
    for step in steps:
        ways = Counter(ways) if step == 0 else _toss(ways, abs(step))
    observed = abs(sum(steps))
    return sum(count for total, count in ways.items() if abs(total) >= observed) / ways.total()


def _toss(ways: Counter[int], step: int) -> Counter[int]:
    after: Counter[int] = Counter()
    for total, count in ways.items():
        after[total + step] += count
        after[total - step] += count
    return after
