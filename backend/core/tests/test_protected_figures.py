"""Figures about groups (Q95, ADR-0143): the arithmetic of rates and ratios, and what must never be
shown because it would point at somebody."""

from __future__ import annotations

import base64
import random
from collections import Counter
from datetime import date
from uuid import uuid4

import pytest
from pydantic import SecretStr

from hirevion_core.access.errors import Invalid, Unavailable
from hirevion_core.protected_details import figures, questions
from hirevion_core.protected_details.figures import Person
from hirevion_core.protected_details.vault import Vault, VaultSettings

DAY = date(2026, 3, 10)
LATER = date(2026, 6, 1)


def people(
    group: str | None, count: int, went_on: int, *, question: str = "sex", day: date = DAY
) -> list[Person]:
    return [
        Person(
            answers={question: group} if group else {},
            applied=day,
            answered=day if group else None,
            screened=day,
            shortlisted=day if n < went_on else None,
        )
        for n in range(count)
    ]


def shortlisted(everybody: list[Person], least: int = 10) -> figures.Step:
    found = figures.figures_of(everybody, ["sex"], year=2026, today=LATER, least=least)
    return found.questions[0].steps[0]


def by_group(step: figures.Step) -> dict[str, figures.GroupRate]:
    return {group.group: group for group in step.groups}


def test_rates_and_impact_ratios_follow_the_four_fifths_rule() -> None:
    step = shortlisted([*people("male", 100, 60), *people("female", 80, 24)])
    groups = by_group(step)
    assert (groups["male"].rate, groups["male"].impact_ratio) == (0.6, 1.0)
    assert (groups["female"].rate, groups["female"].impact_ratio) == (0.3, 0.5)
    assert groups["female"].flagged is True and groups["male"].flagged is False
    assert groups["female"].ratio_exact is True
    p_value = groups["female"].p_value
    assert p_value is not None and p_value < 0.001
    assert groups["female"].low is not None and groups["female"].low < 0.3


def test_a_group_under_the_minimum_is_hidden_and_so_is_what_would_give_it_away() -> None:
    step = shortlisted(
        [*people("male", 60, 30), *people("female", 40, 20), *people("another", 3, 1)]
    )
    groups = by_group(step)
    assert groups["another"].people is None and groups["another"].rate is None
    # Nobody left it out, so with both others shown the three would be the rest of the total.
    hidden = [name for name, group in groups.items() if group.people is None]
    assert sorted(hidden) == ["another", "female"]
    assert step.people == 103


def test_few_who_went_on_are_said_as_at_most() -> None:
    step = shortlisted([*people("male", 100, 50), *people("female", 100, 4)])
    female = by_group(step)["female"]
    assert female.shown == "at_most" and female.went_on is None
    assert female.rate == 0.09  # nine of a hundred is the most it can be
    # Male is hidden with it: the total less male's would be female's exact number.
    assert by_group(step)["male"].went_on is None


@pytest.mark.parametrize("seed", range(40))
def test_no_small_number_can_be_worked_out_from_what_is_shown(seed: int) -> None:
    """Whatever the numbers: from the totals and every exact figure, the rest (which is all a
    reader can subtract) is never fewer than the minimum, and never one group alone."""
    rng = random.Random(seed)  # noqa: S311 (test data)
    least = 10
    everybody: list[Person] = []
    truth: dict[str, tuple[int, int]] = {}
    for group in ("male", "female", "another", None):
        size = rng.choice([0, 1, 4, 9, 10, 15, 30, 80])
        went = rng.randint(0, size)
        truth[group or figures.UNKNOWN] = (size, went)
        everybody += people(group, size, went)
    rng.shuffle(everybody)
    if not everybody:
        return
    step = figures._step(
        "shortlisted",
        [(p.answers.get("sex", figures.UNKNOWN), p.shortlisted is not None) for p in everybody],
        questions.OPTIONS["sex"],
        least,
    )
    groups = by_group(step)
    unshown = [n for n, g in groups.items() if g.people is None and truth[n][0]]
    if step.unknown is None and truth[figures.UNKNOWN][0]:
        unshown.append(figures.UNKNOWN)
    rest = sum(truth[name][0] for name in unshown)
    assert (
        rest == 0
        or not [g for g in groups.values() if g.people]
        or (rest >= least and len(unshown) > 1)
    )
    exact = {name for name, group in groups.items() if group.went_on is not None}
    for name in exact:
        size, went = truth[name]
        assert min(went, size - went) >= least
    others = [name for name, (size, _) in truth.items() if name not in exact and size]
    if exact and others:
        went = sum(truth[name][1] for name in others)
        stayed = sum(truth[name][0] for name in others) - went
        assert went >= least and stayed >= least and len(others) > 1


def test_nothing_moves_when_only_a_few_change() -> None:
    """Reading before and after one decision must not tell whose group moved."""
    crowd = [*people("male", 60, 30), *people("female", 60, 20)]
    before = figures.figures_of(crowd, ["sex"], year=2026, today=LATER, least=10)
    one = Person(
        answers={"sex": "female"},
        applied=DAY,
        answered=DAY,
        screened=DAY,
        shortlisted=date(2026, 4, 15),
    )
    crowd[-1] = one
    after = figures.figures_of(crowd, ["sex"], year=2026, today=LATER, least=10)
    assert before.as_of == after.as_of == date(2026, 4, 1)
    assert before == after


def test_there_are_no_figures_before_enough_people() -> None:
    found = figures.figures_of(people("male", 9, 3), ["sex"], year=2026, today=LATER, least=10)
    assert found.as_of is None and found.questions == [] and found.people == 0


def test_fishers_test_matches_known_values() -> None:
    # The tea-tasting table (3 of 4 against 1 of 4): two-sided p = 0.4857.
    assert figures.fisher(3, 4, 1, 4) == pytest.approx(0.4857, abs=1e-4)
    assert figures.fisher(10, 20, 10, 20) == pytest.approx(1.0)
    assert figures.fisher(1, 10, 11, 14) == pytest.approx(0.002759, abs=1e-5)


def test_score_gaps_come_with_a_range() -> None:
    scored = [
        Person({"sex": group}, DAY, answered=DAY, screened=DAY, resume_score=score)
        for group, scores in {
            "male": [70 + n % 5 for n in range(30)],
            "female": [60 + n % 5 for n in range(30)],
        }.items()
        for score in scores
    ]
    found = figures.figures_of(scored, ["sex"], year=2026, today=LATER, least=10)
    gap = {g.group: g for g in found.questions[0].gaps["resume_score"]}["female"]
    assert gap.difference == -10 and gap.low < -10 < gap.high < 0
    # Scoring rate: above everybody's median (6 RCNY § 5-300).
    rates = {s.step: s for s in found.questions[0].steps}["resume_score"]
    assert rates.median == 67 and rates.went_on == 30


def test_the_audit_sheet_has_the_tables_the_new_york_rules_ask_for() -> None:
    everybody = [
        Person(
            {"sex": sex, "race_ethnicity": race},
            DAY,
            answered=DAY,
            screened=DAY,
            shortlisted=DAY if n < went else None,
        )
        for sex, race, count, went in (
            ("male", "white", 60, 30),
            ("female", "white", 60, 24),
            ("male", "asian", 60, 24),
            ("female", "asian", 60, 12),
        )
        for n in range(count)
    ] + people(None, 20, 10)
    found = figures.figures_of(
        everybody, ["sex", "race_ethnicity", "age_band"], year=2026, today=LATER, least=10
    )
    rows = [dict(zip(figures.AUDIT_COLUMNS, row, strict=True)) for row in figures.audit_rows(found)]
    tables = Counter(row["table"] for row in rows)
    assert set(tables) == {
        "Sex categories",
        "Race/ethnicity categories",
        "Intersectional categories",
    }
    selection = {
        (row["table"], row["category"]): row
        for row in rows
        if row["measure"].startswith("Selection rate")
    }
    both = selection[("Intersectional categories", "female+asian")]
    assert (both["applicants"], both["selected_or_above_median"]) == ("60", "12")
    assert (both["rate"], both["impact_ratio"]) == ("20.0%", "0.400")
    assert selection[("Sex categories", "male")]["impact_ratio"] == "1.000"
    assert selection[("Sex categories", "Unknown category")]["applicants"] == "20"


def test_only_a_countrys_own_questions_and_answers_are_taken() -> None:
    assert questions.checked_questions("IN", ["caste_category", "sex"]) == ["sex", "caste_category"]
    with pytest.raises(Invalid):
        questions.checked_questions("US", ["caste_category"])
    assert questions.checked_answers(["sex"], {"sex": questions.DECLINED}) == {
        "sex": questions.DECLINED
    }
    assert questions.checked_answers(["sex"], {"sex": None}) == {}
    with pytest.raises(Invalid):
        questions.checked_answers(["sex"], {"sex": "something else"})
    with pytest.raises(Invalid):
        questions.checked_answers(["sex"], {"disability": "yes"})


def vault(key: bytes) -> Vault:
    return Vault(VaultSettings(protected_details_key=SecretStr(base64.b64encode(key).decode())))


def test_the_persons_key_needs_the_secret_and_the_sealed_answers_are_all_one_length() -> None:
    org, candidate = uuid4(), uuid4()
    first, second = vault(b"a" * 32), vault(b"b" * 32)
    person = first.person(org, candidate)
    assert person == first.person(org, candidate) != second.person(org, candidate)
    assert person != first.person(uuid4(), candidate)
    assert candidate.bytes not in person
    short, long = first._seal(person, {}), first._seal(person, {"sex": "female", "veteran": "no"})
    assert len(short) == len(long)
    assert first._open(person, long) == {"sex": "female", "veteran": "no"}
    with pytest.raises(Unavailable):  # another person's key doesn't open it
        first._open(first.person(org, uuid4()), long)
    assert Vault(VaultSettings(protected_details_key=SecretStr(""))).ready is False
