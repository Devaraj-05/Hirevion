"""Resume scores beside what happened later (audit Q32, ADR-0133): when it draws a conclusion, when
it refuses to, and what it warns about."""

from __future__ import annotations

import random
from uuid import UUID, uuid4

import pytest

from hirevion_core.analytics.validity import MIN_PEOPLE, Person, compare

JOB, OTHER = uuid4(), uuid4()


def person(score: int, *, job: UUID = JOB, version: str = "1", **known: float | None) -> Person:
    category = "strong" if score >= 90 else "good" if score >= 70 else "partial"
    return Person(job, score, category, version, **known)  # type: ignore[arg-type]


def group(people: int, *, link: float, seed: int = 1, job: UUID = JOB) -> list[Person]:
    """People whose interview follows their resume score by `link`, between -1 and 1."""
    draw = random.Random(seed)  # noqa: S311
    out = []
    for _ in range(people):
        score = draw.randint(50, 100)
        near = (score - 75) / 25
        out.append(person(score, job=job, interview=5 + 3 * (link * near + draw.gauss(0, 0.4))))
    return out


def test_a_real_link_is_found_and_given_a_range() -> None:
    found = compare("interview", group(80, link=1.0))
    assert found.verdict == "goes_along"
    assert found.correlation is not None
    assert 0 < found.correlation.low < found.correlation.value < found.correlation.high < 1
    by_band = {band.category: band for band in found.bands}
    assert by_band["strong"].average is not None
    assert by_band["partial"].average is not None
    assert by_band["strong"].average > by_band["partial"].average
    assert by_band["strong"].hits is None  # an average, not a yes or no


def test_no_link_and_the_opposite_are_said_as_such() -> None:
    assert compare("interview", group(80, link=0.0, seed=2)).verdict == "no_link"
    assert compare("interview", group(80, link=-1.0)).verdict == "opposite"


def test_it_refuses_below_the_least_number_of_people() -> None:
    few = compare("interview", group(MIN_PEOPLE - 1, link=1.0))
    assert (few.verdict, few.correlation, few.people) == ("too_few", None, MIN_PEOPLE - 1)
    assert compare("interview", group(MIN_PEOPLE, link=1.0)).verdict == "goes_along"


def test_it_refuses_when_nearly_everybody_did_well() -> None:
    people = [person(60 + n, decision=1) for n in range(31)] + [
        person(50 + n, decision=0) for n in range(9)
    ]
    found = compare("decision", people)
    assert (found.verdict, found.correlation) == ("too_few", None)
    # The plain counts are still there, without a range that would look like a finding.
    assert sum(band.hits or 0 for band in found.bands) == 31
    assert all(band.low is None for band in found.bands)
    enough = compare("decision", [*people, person(49, decision=0)])
    assert enough.verdict == "goes_along"
    assert all(band.low is not None for band in enough.bands if band.known)


def test_many_jobs_with_a_handful_each_are_too_few() -> None:
    people = [p for n in range(10) for p in group(4, link=1.0, seed=n, job=uuid4())]
    assert len(people) == 40
    assert compare("interview", people).verdict == "too_few"


def test_an_easy_job_is_not_a_good_score() -> None:
    """Every candidate of one job scored high on both, and of the other low on both."""
    draw = random.Random(4)  # noqa: S311
    people = [person(draw.randint(85, 99), interview=8 + draw.random()) for _ in range(40)]
    people += [
        person(draw.randint(50, 64), job=OTHER, interview=4 + draw.random()) for _ in range(40)
    ]
    found = compare("interview", people)
    assert found.verdict == "no_link"
    assert found.jobs == 2


def test_how_the_job_went_counts_as_expected_and_above_as_good() -> None:
    people = [person(80, work=grade) for grade in (0, 1, 2, 3)]
    [band] = compare("work", people).bands
    assert (band.known, band.hits) == (4, 2)


def test_it_says_what_bends_the_figures() -> None:
    known = [person(80 + n % 10, interview=6.0 + n % 3) for n in range(40)]
    unknown = [person(50) for _ in range(40)]
    found = compare("interview", [*known, *unknown])
    assert found.cautions == ["who_is_known", "both_by_ai"]
    assert found.score_known is not None
    assert found.score_unknown == 50
    assert found.score_known > 80
    assert compare("interview", known).cautions == ["both_by_ai"]
    decided = [person(80, decision=n % 2, version=str(n % 2)) for n in range(4)]
    assert compare("decision", decided).cautions == ["saw_the_score", "several_versions"]
    assert compare("work", [person(80, work=2)]).cautions == []


def test_people_turned_away_without_an_interview_are_only_counted() -> None:
    people = [person(80, decision=1), person(40, turned_away_unseen=True)]  # type: ignore[arg-type]
    found = compare("decision", people)
    assert (found.people, found.left_out) == (1, 1)
    assert compare("interview", people).left_out == 0


@pytest.mark.parametrize("kind", ["interview", "people", "decision", "work"])
def test_nobody_is_no_conclusion(kind: str) -> None:
    found = compare(kind, [])  # type: ignore[arg-type]
    assert (found.verdict, found.bands, found.cautions) == ("too_few", [], [])
