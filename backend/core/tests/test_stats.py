from __future__ import annotations

import random

import pytest

from hirevion_core.stats import correlation_within, ranks, wilson


def test_a_share_of_nobody_or_of_few_is_not_certain() -> None:
    assert wilson(0, 0) == (0.0, 1.0)
    low, high = wilson(0, 10)
    assert low == 0.0
    assert high == pytest.approx(0.278, abs=0.001)
    low, high = wilson(8, 10)
    assert (low, high) == (pytest.approx(0.490, abs=0.001), pytest.approx(0.943, abs=0.001))


def test_equal_values_share_a_place() -> None:
    assert ranks([10, 30, 20, 20]) == [1, 4, 2.5, 2.5]


def test_one_group_is_spearmans_correlation() -> None:
    # The worked example of Wikipedia's article: IQ and hours of television.
    iq = [106, 100, 86, 101, 99, 103, 97, 113, 112, 110]
    hours = [7, 27, 2, 50, 28, 29, 20, 12, 6, 17]
    found = correlation_within((1, float(a), float(b)) for a, b in zip(iq, hours, strict=True))
    assert found is not None
    assert found.value == pytest.approx(-0.1758, abs=0.0001)
    assert found.low < 0 < found.high
    assert (found.people, found.groups) == (10, 1)


def test_the_range_narrows_with_more_people() -> None:
    draw = random.Random(1)  # noqa: S311

    def width(people: int) -> float:
        rows = []
        for _ in range(people):
            x = draw.gauss(0, 1)
            rows.append(("job", x, x + draw.gauss(0, 1)))
        found = correlation_within(rows)
        assert found is not None
        assert found.low < found.value < found.high
        return found.high - found.low

    assert width(30) > width(120) > width(500)


def test_the_range_holds_the_truth_about_as_often_as_it_says() -> None:
    """Without a link, zero lies in the 95% range in about 95 of 100 tries, with one job and
    with several."""
    draw = random.Random(5)  # noqa: S311
    for jobs in (1, 4):
        held = 0
        for _ in range(400):
            rows = [(n % jobs, draw.random(), draw.random()) for n in range(40)]
            found = correlation_within(rows)
            assert found is not None
            held += found.low <= 0 <= found.high
        assert 0.91 <= held / 400 <= 0.985


def test_a_difference_between_jobs_is_not_a_link() -> None:
    draw = random.Random(3)  # noqa: S311
    rows = [("easy", 80 + draw.random(), 8 + draw.random()) for _ in range(60)]
    rows += [("hard", 40 + draw.random(), 4 + draw.random()) for _ in range(60)]
    found = correlation_within(rows)
    assert found is not None
    assert abs(found.value) < 0.2
    assert found.groups == 2


def test_nothing_is_said_without_enough_or_without_variety() -> None:
    assert correlation_within([]) is None
    assert correlation_within([("job", 1.0, 2.0)] * 4) is None  # fewer than five in the job
    assert correlation_within([("job", float(n), 1.0) for n in range(20)]) is None
    same = correlation_within([("job", float(n), float(n)) for n in range(20)])
    assert same is not None
    assert (same.value, same.low, same.high) == (1.0, 1.0, 1.0)
