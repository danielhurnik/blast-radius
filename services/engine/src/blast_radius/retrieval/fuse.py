"""The arithmetic of ranking. Pure functions, so it can be checked by hand and by tests."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence


def reciprocal_rank_fusion(rankings: Sequence[Sequence[str]], k: int) -> list[str]:
    """Merge independent rankings: each contributes ``1 / (k + position)`` to an item.

    Used for the two text channels only. The graph walk starts from these results, so it is not independent of them;
    fusing it the same way would let list membership decide the order instead of the evidence.
    """
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            scores[item] += 1 / (k + position)
    return sorted(scores, key=lambda item: (-scores[item], item))


def seed_weights(ranking: Sequence[str]) -> dict[str, float]:
    """``1 / position``, scaled to sum to 1. BM25 and cosine scores are not comparable; positions are."""
    total = sum(1 / position for position in range(1, len(ranking) + 1))
    return {item: 1 / position / total for position, item in enumerate(ranking, start=1)}


def graph_mass(weights: Mapping[str, float], reached: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """What the graph adds to each file: the sum over entry files of ``weight(entry) * strength(entry -> file)``."""
    mass: dict[str, float] = defaultdict(float)
    for entry, files in reached.items():
        for file, strength in files.items():
            mass[file] += weights[entry] * strength
    return dict(mass)


def blend(weights: Mapping[str, float], mass: Mapping[str, float], beta: float) -> list[tuple[str, float, float]]:
    """Final order as ``(file, text share, graph share)``; the score is their sum. Ties go by path.

    With ``beta = 0`` this is exactly the text ranking.
    """
    shares = {
        file: ((1 - beta) * weights.get(file, 0.0), beta * mass.get(file, 0.0))
        for file in (weights if beta == 0 else {**weights, **mass})
    }
    return [(file, *shares[file]) for file in sorted(shares, key=lambda file: (-sum(shares[file]), file))]
