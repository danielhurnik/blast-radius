"""The arithmetic of the evals, against numbers worked out by hand or by trying every possibility."""

from __future__ import annotations

from itertools import permutations, product
from math import log2

import pytest

from blast_radius.evals.measure import Scores, at_random, compare, score


def test_scores_of_a_ranking() -> None:
    order = ["a", "right", "b", "c", "d", "e", "also", "f", "g", "h", "late"]
    found = score(order, {"right", "also", "late", "never"})
    assert found.recall_at_5 == 1 / 4
    assert found.recall_at_10 == 2 / 4
    assert found.hit_at_1 == 0
    assert found.mrr == 1 / 2
    ideal = 1 + 1 / log2(3) + 1 / log2(4) + 1 / log2(5)
    assert found.ndcg_at_10 == pytest.approx((1 / log2(3) + 1 / log2(8)) / ideal)


def test_a_perfect_ranking_scores_one_even_with_more_right_files_than_places() -> None:
    files = [f"{number}.py" for number in range(14)]
    found = score(files, set(files))
    assert (found.recall_at_10, found.recall_at_5, found.hit_at_1, found.mrr) == (1, 1, 1, 1)
    assert found.ndcg_at_10 == pytest.approx(1)


def test_a_right_file_far_down_counts_as_not_found_in_every_list() -> None:
    order = [str(number) for number in range(80)]
    assert (score(order, {"49"}).mrr, score(order, {"50"}).mrr) == (1 / 50, 0)
    assert at_random(80, 1).mrr == pytest.approx(sum(1 / place for place in range(1, 51)) / 80)


def test_an_empty_ranking_scores_zero() -> None:
    assert score([], {"a"}) == Scores(0, 0, 0, 0, 0)


@pytest.mark.parametrize(("files", "expected"), [(1, 1), (6, 1), (7, 3), (7, 7)])
def test_the_random_floor_is_the_average_over_every_possible_order(files: int, expected: int) -> None:
    names = [str(number) for number in range(files)]
    every = [score(order, set(names[:expected])) for order in permutations(names)]
    average, computed = Scores.mean(every), at_random(files, expected)
    for metric in ("recall_at_10", "recall_at_5", "hit_at_1", "mrr", "ndcg_at_10"):
        assert getattr(computed, metric) == pytest.approx(getattr(average, metric)), metric


def test_the_p_value_counts_every_way_to_flip_the_signs() -> None:
    before = [0.0, 0.5, 1 / 3, 1.0, 0.25, 0.6]
    after = [0.5, 0.5, 2 / 3, 0.9, 1.0, 0.8]
    differences = [b - a for a, b in zip(before, after, strict=True)]
    sums = [sum(d * sign for d, sign in zip(differences, signs, strict=True)) for signs in product((1, -1), repeat=6)]
    extreme = sum(abs(total) >= abs(sum(differences)) - 1e-9 for total in sums)
    found = compare(before, after)
    assert found.p_value == pytest.approx(extreme / len(sums))
    assert (found.wins, found.ties, found.losses) == (4, 1, 1)


def test_a_verdict_needs_an_interval_without_zero() -> None:
    clear = compare([0.2] * 12, [0.4] * 11 + [0.3])
    assert clear.verdict == "better"
    assert clear.p_value == pytest.approx(2 / 2**12)
    assert compare([0.4] * 11 + [0.3], [0.2] * 12).verdict == "worse"
    assert compare([0.5, 0.0, 1.0, 0.5], [0.0, 0.5, 1.0, 0.7]).verdict == "no detectable difference"


def test_a_verdict_also_needs_a_difference_that_a_coin_rarely_makes() -> None:
    """Four of eleven cases changed, all in one direction. The interval is sure of it, and the exact test is not."""
    before, after = [0.0] * 4 + [1.0] * 7, [1.0] * 11
    for found in (compare(before, after), compare(after, before)):
        assert not found.ci_low <= 0 <= found.ci_high
        assert (found.p_value, found.verdict) == (0.125, "no detectable difference")


def test_an_interval_that_ends_at_zero_contains_it() -> None:
    """In decimals, 0.4 - 0.3 and 0.2 - 0.3 do not cancel out, and what is left over would pass for a difference."""
    before, after = [0.3] * 11, [0.4] * 5 + [0.2] + [0.3] * 5
    helps, hurts = compare(before, after), compare(after, before)
    assert (helps.ci_low, helps.verdict) == (0, "no detectable difference")
    assert (hurts.ci_high, hurts.verdict) == (0, "no detectable difference")


def test_no_difference_at_all_is_not_a_finding() -> None:
    found = compare([0.5, 1.0], [0.5, 1.0])
    assert (found.verdict, found.p_value, found.ci_low, found.ci_high) == ("no detectable difference", 1, 0, 0)


def test_the_same_cases_give_the_same_interval_every_time() -> None:
    before, after = [0.1, 0.4, 0.5, 0.2, 0.9], [0.3, 0.4, 0.2, 0.7, 1.0]
    assert compare(before, after) == compare(before, after)
