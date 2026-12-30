"""Figures about groups, and the rules that keep them from pointing at anybody (ADR-0143).

**What is counted.** Everybody who applied in a calendar year, once, with their last application of
that year. At each step (`STEPS`) the selection rate of a group is how many of those who got there
went on; the impact ratio is that rate over the highest group's (6 RCNY § 5-300). Under 0.8 is the
four-fifths rule of the US Uniform Guidelines (29 CFR § 1607.4 D), a rule of thumb, so Fisher's
exact test stands beside it. Scores are compared by their averages, with a 95% range.

**What is never shown.** A reader who knows how many people there were in all, and what became of
each, must not learn anybody's answer. So with a minimum of, say, 10:
- a group of fewer than 10 isn't shown, and neither is the next one when the hidden ones could be
  worked out from the total (`_shown_groups`);
- when fewer than 10 of a group went on, or fewer than 10 didn't, only that is said, with the
  highest or lowest rate it allows, and again another is hidden when it could be worked out
  (`_step`);
- figures move only when at least 10 people answered, applied or went on since the last time
  (`as_of`): otherwise reading them before and after one decision would tell whose group moved.

Nothing here can be asked about a job, a team or a person, only about the whole organisation."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.analytics.figures import FOUR_FIFTHS, SHORTLIST_OR_LATER
from hirevion_core.models import (
    Application,
    ApplicationStatusHistory,
    Evaluation,
    Interview,
    ScreeningResult,
)
from hirevion_core.protected_details.questions import DECLINED, OPTIONS
from hirevion_core.protected_details.service import Settings
from hirevion_core.protected_details.vault import Vault
from hirevion_core.stats import Interval, wilson

UNKNOWN = "not_said"
"""Those who left the question out, would rather not say, or never answered."""
STEPS = ("shortlisted", "interviewed", "selected", "resume_score", "interview_score")
"""Who went on: screened to shortlisted, shortlisted to interviewed, interviewed to selected; and
scored above the median of everybody (the "scoring rate" of 6 RCNY § 5-300)."""
SMALL_SHARE = 0.02
"""6 RCNY § 5-301(d): an auditor may leave out a group under 2% of the data."""

Shown = Literal["exact", "at_most", "at_least", "hidden"]


@dataclass(frozen=True, slots=True)
class Person:
    """One applicant with what is known, as far as the figures may use it."""

    answers: Mapping[str, str]
    applied: date
    answered: date | None = None
    screened: date | None = None
    shortlisted: date | None = None
    interviewed: date | None = None
    selected: date | None = None
    resume_score: float | None = None
    interview_score: float | None = None

    def until(self, day: date) -> Person:
        """As it was at the start of `day`."""

        def had(when: date | None) -> date | None:
            return when if when is not None and when < day else None

        return replace(
            self,
            answers=self.answers if had(self.answered) else {},
            screened=had(self.screened),
            shortlisted=had(self.shortlisted),
            interviewed=had(self.interviewed),
            selected=had(self.selected),
            resume_score=self.resume_score if had(self.screened) else None,
            interview_score=self.interview_score if had(self.interviewed) else None,
        )


@dataclass(frozen=True, slots=True)
class GroupRate:
    group: str
    people: int | None
    """None when the group is too small to show."""
    went_on: int | None
    shown: Shown
    rate: float | None
    """The exact rate, or the highest (`at_most`) or lowest (`at_least`) it can be."""
    low: float | None = None
    high: float | None = None
    impact_ratio: float | None = None
    """The highest it can be, unless `ratio_exact`."""
    ratio_exact: bool = False
    flagged: bool | None = None
    """Under four fifths; None when that can't be told."""
    p_value: float | None = None
    """Fisher's exact test against the group with the highest rate."""
    share: float | None = None
    """Of those who said."""


@dataclass(frozen=True, slots=True)
class Step:
    step: str
    people: int
    went_on: int
    median: float | None
    groups: list[GroupRate]
    unknown: int | None


@dataclass(frozen=True, slots=True)
class ScoreGap:
    group: str
    people: int
    average: float
    difference: float
    """From everybody else who said."""
    low: float
    high: float


@dataclass(frozen=True, slots=True)
class Question:
    question: str
    steps: list[Step]
    gaps: dict[str, list[ScoreGap]]


@dataclass(frozen=True, slots=True)
class Figures:
    year: int
    as_of: date | None
    """The day the figures stand at; None while there are too few people for any."""
    least_group: int
    people: int
    answered: int | None
    questions: list[Question] = field(default_factory=list)


# When figures may move


def as_of(people: Iterable[Person], today: date, least: int) -> date | None:
    """The first of the latest month at which every kind of change since the last such day is
    none at all or at least `least` people; None when there was no such day yet."""
    kinds: dict[str, list[date]] = defaultdict(list)
    for person in people:
        for kind in ("answered", "screened", "shortlisted", "interviewed", "selected"):
            when = getattr(person, kind)
            if when is not None:
                kinds[kind].append(when)
    first = min((min(days) for days in kinds.values()), default=None)
    if first is None:
        return None
    stand: date | None = None
    month = date(first.year, first.month, 1)
    while month <= today:
        since = [
            sum(1 for day in days if day < month and (stand is None or day >= stand))
            for days in kinds.values()
        ]
        if any(since) and all(count == 0 or count >= least for count in since):
            stand = month
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return stand


# What may be shown


def _shown_groups(sizes: Mapping[str, int], least: int) -> set[str]:
    """The groups whose size may be shown. The rest are too small, or would give a small one away:
    what is hidden must come to at least `least` people, in more than one group."""
    shown = {group for group, size in sizes.items() if size >= least}
    while True:
        hidden = [size for group, size in sizes.items() if group not in shown]
        total = sum(hidden)
        if total == 0 or (total >= least and len(hidden) > 1) or not shown:
            return shown
        shown.discard(_least_useful(shown, sizes))


def _least_useful(groups: Iterable[str], sizes: Mapping[str, int]) -> str:
    """What to give up first: those who didn't say, then the smallest."""
    return min(groups, key=lambda group: (group != UNKNOWN, sizes[group], group))


def _step(
    name: str,
    rows: Sequence[tuple[str, bool]],
    order: Sequence[str],
    least: int,
    median: float | None = None,
) -> Step:
    """One step's rates. `rows`: each person's group and whether they went on."""
    sizes = {group: 0 for group in (*order, UNKNOWN)}
    on: Counter[str] = Counter()
    for group, went_on in rows:
        sizes[group] += 1
        on[group] += went_on
    shown = _shown_groups(sizes, least)
    exact = {g for g in shown if min(on[g], sizes[g] - on[g]) >= least}
    while exact:
        hidden = [group for group in sizes if group not in exact]
        went = sum(on[group] for group in hidden)
        rest = sum(sizes[group] for group in hidden) - went
        # The hidden ones' sums can be worked out from the totals; each must be large enough,
        # or there must be nobody hidden at all.
        if not any(sizes[group] for group in hidden) or (
            went >= least and rest >= least and sum(1 for g in hidden if sizes[g]) > 1
        ):
            break
        exact.discard(_least_useful(exact, sizes))
    said = sum(size for group, size in sizes.items() if group != UNKNOWN)
    rates: dict[str, tuple[Shown, float | None]] = {}
    for group in order:
        size = sizes[group]
        if group in exact:
            rates[group] = ("exact", on[group] / size)
        elif group in shown and on[group] < least <= size - on[group]:
            rates[group] = ("at_most", (least - 1) / size)
        elif group in shown and size - on[group] < least <= on[group]:
            rates[group] = ("at_least", (size - least + 1) / size)
        else:
            rates[group] = ("hidden", None)
    known = {g: rate for g, (how, rate) in rates.items() if how in ("exact", "at_least") and rate}
    best = max(known, key=lambda group: (known[group] or 0, group), default=None)
    groups = []
    for group in order:
        how, rate = rates[group]
        ratio = p_value = None
        low = high = None
        if how == "exact":
            low, high = wilson(on[group], sizes[group])
        if best is not None and rate is not None and how in ("exact", "at_most"):
            ratio = min(1.0, rate / (known[best] or 1))
            if how == "exact" and rates[best][0] == "exact" and group != best:
                p_value = fisher(on[group], sizes[group], on[best], sizes[best])
        surely = ratio is not None and ratio < FOUR_FIFTHS
        certain = how == "exact" and best is not None and rates[best][0] == "exact"
        groups.append(
            GroupRate(
                group=group,
                people=sizes[group] if group in shown else None,
                went_on=on[group] if group in exact else None,
                shown=how,
                rate=None if rate is None else round(rate, 4),
                low=None if low is None else round(low, 4),
                high=None if high is None else round(high, 4),
                impact_ratio=None if ratio is None else round(ratio, 4),
                ratio_exact=certain and ratio is not None,
                flagged=surely if surely or certain else None,
                p_value=None if p_value is None else round(p_value, 4),
                share=round(sizes[group] / said, 4)
                if group in shown and UNKNOWN in shown
                else None,
            )
        )
    return Step(
        name,
        len(rows),
        sum(on.values()),
        median,
        groups,
        sizes[UNKNOWN] if UNKNOWN in shown else None,
    )


def fisher(a: int, n: int, b: int, m: int) -> float:
    """Fisher's exact test, two-sided: how often chance alone gives a difference at least as
    unlikely as `a` of `n` against `b` of `m`."""
    total = a + b

    def chance(k: int) -> float:
        return _log_choose(n, k) + _log_choose(m, total - k) - _log_choose(n + m, total)

    seen = chance(a)
    ways = range(max(0, total - m), min(n, total) + 1)
    return min(1.0, sum(math.exp(p) for k in ways if (p := chance(k)) <= seen + 1e-9))


def _log_choose(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def _gaps(rows: Sequence[tuple[str, float]], order: Sequence[str], least: int) -> list[ScoreGap]:
    """Each group's average beside everybody else's who said, with Welch's 95% range."""
    values: dict[str, list[float]] = {group: [] for group in (*order, UNKNOWN)}
    for group, value in rows:
        values[group].append(value)
    shown = _shown_groups({group: len(found) for group, found in values.items()}, least)
    out = []
    for group in order:
        others = [value for g in order if g != group for value in values[g]]
        if group not in shown or len(others) < least:
            continue
        mean, spread = _mean_and_spread(values[group])
        rest, rest_spread = _mean_and_spread(others)
        reach = 1.959964 * math.sqrt(spread + rest_spread)
        gap = mean - rest
        out.append(
            ScoreGap(
                group,
                len(values[group]),
                round(mean, 2),
                round(gap, 2),
                round(gap - reach, 2),
                round(gap + reach, 2),
            )
        )
    return out


def _mean_and_spread(values: Sequence[float]) -> Interval:
    """The average, and how unsure it is (the variance over the count)."""
    mean = sum(values) / len(values)
    if len(values) < 2:
        return mean, 0.0
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return mean, variance / len(values)


def _median(values: Sequence[float]) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


Grouping = Callable[[Person], str]


def steps_by(
    people: Sequence[Person], group_of: Grouping, order: Sequence[str], least: int
) -> list[Step]:
    """Every step's rates by one way of grouping."""
    out = []
    for name in ("shortlisted", "interviewed", "selected"):
        before = {"shortlisted": "screened", "interviewed": "shortlisted"}.get(name, "interviewed")
        there = [person for person in people if getattr(person, before) is not None]
        rows = [(group_of(person), getattr(person, name) is not None) for person in there]
        out.append(_step(name, rows, order, least))
    for name in ("resume_score", "interview_score"):
        scored = [
            (group_of(p), float(getattr(p, name))) for p in people if getattr(p, name) is not None
        ]
        middle = _median([score for _, score in scored])
        rows = [(group, middle is not None and score > middle) for group, score in scored]
        out.append(_step(name, rows, order, least, middle))
    return out


def by_question(question: str) -> Grouping:
    def group(person: Person) -> str:
        answer = person.answers.get(question, UNKNOWN)
        return UNKNOWN if answer == DECLINED else answer

    return group


def by_sex_and_race(person: Person) -> str:
    """6 RCNY § 5-301: "intersectional categories of sex, ethnicity, and race"."""
    sex, race = by_question("sex")(person), by_question("race_ethnicity")(person)
    return UNKNOWN if UNKNOWN in (sex, race) else f"{sex}+{race}"


SEX_AND_RACE = tuple(
    f"{sex}+{race}" for race in OPTIONS["race_ethnicity"] for sex in OPTIONS["sex"]
)


def figures_of(
    everybody: Sequence[Person], questions: Sequence[str], *, year: int, today: date, least: int
) -> Figures:
    day = as_of(everybody, today, least)
    if day is None:
        return Figures(year, None, least, 0, None)
    people = [person.until(day) for person in everybody if person.applied < day]
    answered = sum(1 for person in people if person.answers)
    out = []
    for question in questions:
        group_of, order = by_question(question), OPTIONS[question]
        gaps = {
            name: _gaps(
                [
                    (group_of(p), float(getattr(p, name)))
                    for p in people
                    if getattr(p, name) is not None
                ],
                order,
                least,
            )
            for name in ("resume_score", "interview_score")
        }
        out.append(Question(question, steps_by(people, group_of, order, least), gaps))
    if "sex" in questions and "race_ethnicity" in questions:
        out.append(
            Question("sex_and_race", steps_by(people, by_sex_and_race, SEX_AND_RACE, least), {})
        )
    enough = answered >= least and (len(people) - answered >= least or answered == len(people))
    return Figures(year, day, least, len(people), answered if enough else None, out)


# Who applied


async def applicants(
    session: AsyncSession, organization_id: UUID, year: int, today: date, *, vault: Vault
) -> list[Person]:
    """Everybody who applied in `year`, once each, with their last application of it. They leave
    here without a name or an id."""
    start, end = datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC)
    last = (
        select(Application.id)
        .where(Application.created_at >= start, Application.created_at < end)
        .order_by(Application.candidate_id, Application.created_at.desc(), Application.id.desc())
        .distinct(Application.candidate_id)
        .subquery()
    )
    history = (
        select(
            ApplicationStatusHistory.application_id.label("id"),
            func.min(ApplicationStatusHistory.created_at)
            .filter(ApplicationStatusHistory.to_status.in_(SHORTLIST_OR_LATER))
            .label("shortlisted"),
            func.max(ApplicationStatusHistory.created_at)
            .filter(ApplicationStatusHistory.to_status == "selected")
            .label("selected"),
        )
        .group_by(ApplicationStatusHistory.application_id)
        .subquery()
    )
    met = (
        select(
            Interview.application_id.label("id"),
            Interview.completed_at.label("interviewed"),
            Evaluation.overall_score.label("score"),
        )
        .outerjoin(
            Evaluation,
            (Evaluation.interview_id == Interview.id)
            & (Evaluation.kind == "initial")
            & (Evaluation.status == "ready"),
        )
        .where(Interview.completed_at.is_not(None))
        .order_by(Interview.application_id, Interview.number.desc(), Evaluation.sequence.desc())
        .distinct(Interview.application_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            Application.candidate_id,
            Application.created_at,
            Application.hiring_status,
            ScreeningResult.score.label("resume_score"),
            ScreeningResult.created_at.label("screened"),
            history.c.shortlisted,
            history.c.selected,
            met.c.interviewed,
            met.c.score.label("interview_score"),
        )
        .join(last, last.c.id == Application.id)
        .outerjoin(ScreeningResult, ScreeningResult.id == Application.screening_result_id)
        .outerjoin(history, history.c.id == Application.id)
        .outerjoin(met, met.c.id == Application.id)
    )
    answers = await vault.for_figures(session, today)

    def day(when: datetime | None) -> date | None:
        return when.astimezone(UTC).date() if when is not None else None

    people = []
    for row in rows:
        said = answers.get(vault.person(organization_id, row.candidate_id))
        people.append(
            Person(
                answers=said.answers if said else {},
                answered=said.on if said else None,
                applied=row.created_at.astimezone(UTC).date(),
                screened=day(row.screened),
                shortlisted=day(row.shortlisted),
                interviewed=day(row.interviewed),
                selected=day(row.selected) if row.hiring_status == "selected" else None,
                resume_score=row.resume_score,
                interview_score=None if row.interview_score is None else float(row.interview_score),
            )
        )
    return people


async def figures(
    session: AsyncSession,
    organization_id: UUID,
    settings: Settings,
    year: int,
    *,
    today: date | None = None,
) -> Figures:
    now = today or datetime.now(UTC).date()
    people = await applicants(session, organization_id, year, now, vault=Vault())
    return figures_of(people, settings.questions, year=year, today=now, least=settings.least_group)


# For the yearly independent audit

AUDIT_COLUMNS = (
    "table",
    "measure",
    "category",
    "applicants",
    "selected_or_above_median",
    "rate",
    "impact_ratio",
    "under_2_percent",
    "note",
)
_AUDIT_TABLES = {
    "sex": "Sex categories",
    "race_ethnicity": "Race/ethnicity categories",
    "sex_and_race": "Intersectional categories",
}
_MEASURES = {
    "shortlisted": "Selection rate: resume screening to shortlist",
    "resume_score": "Scoring rate: AI resume score above the median",
    "interview_score": "Scoring rate: AI interview score above the median",
}


def audit_rows(found: Figures) -> list[list[str]]:
    """The figures as an independent auditor's tables, in the form 6 RCNY § 5-301 asks for: for
    each group the number of applicants, the rate and the impact ratio, by sex, by race and
    ethnicity, and by both; and how many are in no known group. What is too small to show stays
    hidden here too, and says so."""
    rows = []
    for question in found.questions:
        table = _AUDIT_TABLES.get(question.question)
        if table is None:
            continue
        for step in question.steps:
            measure = _MEASURES.get(step.step)
            if measure is None:
                continue
            if step.median is not None:
                measure = f"{measure} ({step.median:g})"
            for group in step.groups:
                rows.append([table, measure, *_audit_cells(group, found.least_group)])
            unknown = f"under {found.least_group}" if step.unknown is None else str(step.unknown)
            rows.append(
                [table, measure, "Unknown category", unknown, "", "", "", "", "Not in the rates"]
            )
    return rows


def _audit_cells(group: GroupRate, least: int) -> list[str]:
    if group.people is None:
        return [group.group, "", "", "", "", "", "Hidden: too few people to show"]
    under = "" if group.share is None else "yes" if group.share < SMALL_SHARE else "no"
    if group.shown == "hidden" or group.rate is None:
        note = "Hidden: it would give another group's figure away, or too few either way"
        return [group.group, str(group.people), "", "", "", under, note]
    sign = {"at_most": "at most ", "at_least": "at least "}.get(group.shown, "")
    note = {
        "at_most": f"Fewer than {least} people; the exact number is hidden",
        "at_least": f"All but fewer than {least} people; the exact number is hidden",
    }.get(group.shown, "")
    most = "" if group.ratio_exact else "at most "
    ratio = "" if group.impact_ratio is None else f"{most}{group.impact_ratio:.3f}"
    return [
        group.group,
        str(group.people),
        "" if group.went_on is None else str(group.went_on),
        f"{sign}{100 * group.rate:.1f}%",
        ratio,
        under,
        note,
    ]
