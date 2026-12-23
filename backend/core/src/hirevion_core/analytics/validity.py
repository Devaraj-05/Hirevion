"""Do the resume scores match what happened afterwards? (audit Q32, ADR-0133)

Four things can be known about somebody later: how their interview was scored, what the people
who met them recommended, what was decided after the interview, and how the job went for those
who were hired (`ApplicationOutcome`, one choice a recruiter makes). Each is set beside the
resume score they had: by match category, and as one correlation with its range.

It is careful about what it can't say:
- with fewer than `MIN_PEOPLE`, or fewer than `MIN_EACH` of either kind, it draws no conclusion;
- people are compared inside their own job, so an easy job doesn't look like a good score;
- somebody turned away from the resume alone is left out of the decisions: that decision follows
  the score, so it can't confirm it;
- it names what bends the figures: nearly everyone known had a high score to begin with, and
  those who decided could see it.

Nothing here changes a weight or a threshold. A person reads it and decides."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, false, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.scope import ResourceScope
from hirevion_core.dashboard import DashboardFilters, applications_in
from hirevion_core.models import (
    ApplicationOutcome,
    Evaluation,
    HiringInput,
    Interview,
    ScreeningResult,
)
from hirevion_core.stats import Correlation, correlation_within, wilson

MIN_PEOPLE = 30
"""With 30 people a correlation of 0.5 is known to within 0.2 and 0.7; below that the range holds
nearly everything."""
MIN_EACH = 10
"""Of people it went well for, and of those it didn't: 29 to 1 says nothing about the one."""
SELECTED_SHARE = 0.9
"""Below this share of the ranked people with a known result, the choice of who is known
matters."""
CATEGORIES = ("strong", "good", "partial", "limited", "review")
HELD = ("completed", "evaluating", "evaluated")

Kind = Literal["interview", "people", "decision", "work"]
Verdict = Literal["too_few", "goes_along", "no_link", "opposite"]
Caution = Literal["who_is_known", "saw_the_score", "both_by_ai", "several_versions"]

# How the job went, from worst to best. Somebody who never started says nothing about it.
WORK_GRADES = {"left_early": 0, "below": 1, "as_expected": 2, "above": 3}
RECOMMENDED = {"strong_no_hire": 0, "no_hire": 1, "hold": 2, "hire": 3, "strong_hire": 4}
# From where on it went well, for the kinds that have a yes and a no.
WELL: dict[Kind, float] = {"people": 2.5, "decision": 1, "work": 2}


@dataclass(frozen=True, slots=True)
class Person:
    job: UUID
    score: int
    category: str
    version: str
    """Which scoring made it: the settings, the prompt and the model."""
    interview: float | None = None
    people: float | None = None
    """What those who met them recommended: the average of each one's latest word."""
    decision: int | None = None
    """1 selected, 0 rejected, after an interview."""
    turned_away_unseen: bool = False
    work: int | None = None

    def known(self, kind: Kind) -> float | None:
        value = {
            "interview": self.interview,
            "people": self.people,
            "decision": self.decision,
            "work": self.work,
        }[kind]
        return None if value is None else float(value)


@dataclass(frozen=True, slots=True)
class Band:
    category: str
    screened: int
    known: int
    hits: int | None
    """How many of the known it went well for; None for the interview, which has an average."""
    average: float | None
    low: float | None
    high: float | None
    """The 95% range of the share. None while there are too few to conclude from."""


@dataclass(frozen=True, slots=True)
class Comparison:
    kind: Kind
    people: int
    jobs: int
    verdict: Verdict
    correlation: Correlation | None
    bands: list[Band]
    score_known: float | None
    score_unknown: float | None
    """The average resume score of those with a result, and of those without."""
    left_out: int
    cautions: list[Caution]


@dataclass(frozen=True, slots=True)
class Validity:
    screened: int
    comparisons: list[Comparison] = field(default_factory=list)
    minimum: dict[str, int] = field(
        default_factory=lambda: {"people": MIN_PEOPLE, "each": MIN_EACH}
    )


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _bands(kind: Kind, people: Sequence[Person], enough: bool) -> list[Band]:
    screened = Counter(person.category for person in people)
    known: dict[str, list[float]] = defaultdict(list)
    for person in people:
        if (value := person.known(kind)) is not None:
            known[person.category].append(value)
    bands = []
    for category in CATEGORIES:
        if not screened[category]:
            continue
        values = known[category]
        hits, low, high = None, None, None
        if (well := WELL.get(kind)) is not None:
            hits = sum(value >= well for value in values)
            if enough and values:
                low, high = wilson(hits, len(values))
        average = _mean(values) if kind == "interview" else None
        bands.append(Band(category, screened[category], len(values), hits, average, low, high))
    return bands


def compare(kind: Kind, people: Sequence[Person]) -> Comparison:
    """One kind of result beside the resume scores."""
    rows = [(p.job, float(p.score), v) for p in people if (v := p.known(kind)) is not None]
    enough = len(rows) >= MIN_PEOPLE
    if (well := WELL.get(kind)) is not None:
        hits = sum(value >= well for _, _, value in rows)
        enough = enough and min(hits, len(rows) - hits) >= MIN_EACH
    found = correlation_within(rows) if enough else None
    # Jobs with very few people fall out of the correlation; enough must be left.
    if found is not None and found.people < MIN_PEOPLE:
        found = None
    verdict: Verdict = "too_few"
    if found is not None:
        verdict = "goes_along" if found.low > 0 else "opposite" if found.high < 0 else "no_link"
    with_result = [person for person in people if person.known(kind) is not None]
    cautions: list[Caution] = []
    if len(with_result) < SELECTED_SHARE * len(people):
        cautions.append("who_is_known")
    if with_result and kind == "interview":
        cautions.append("both_by_ai")
    elif with_result and kind != "work":
        cautions.append("saw_the_score")
    if len({person.version for person in with_result}) > 1:
        cautions.append("several_versions")
    return Comparison(
        kind=kind,
        people=len(rows),
        jobs=len({job for job, _, _ in rows}),
        verdict=verdict,
        correlation=found,
        bands=_bands(kind, people, verdict != "too_few"),
        score_known=_mean([float(person.score) for person in with_result]),
        score_unknown=_mean([float(p.score) for p in people if p.known(kind) is None]),
        left_out=sum(p.turned_away_unseen for p in people) if kind == "decision" else 0,
        cautions=cautions,
    )


def _version(result: Any) -> str:
    return (
        f"{result.scoring_version}:{result.config_version}:{result.prompt_version}:{result.model}"
    )


async def score_validity(
    session: AsyncSession, scope: ResourceScope, filters: DashboardFilters, *, candidates: bool
) -> Validity:
    """The comparison over the applications the reader may see, under the page's filters.
    Without `candidates` (who may not see candidates) it is empty."""
    applications = applications_in(scope, filters)
    if not candidates:
        applications = applications.where(false())
    apps = applications.subquery()
    # An interview's own evaluation, never a repeated one (ADR-0107), and each person's latest.
    interviews = (
        select(Interview.application_id, Evaluation.overall_score)
        .join(Evaluation, Evaluation.interview_id == Interview.id)
        .where(
            Evaluation.status == "ready",
            Evaluation.kind == "initial",
            Evaluation.overall_score.is_not(None),
        )
        .order_by(Interview.application_id, Interview.number.desc(), Evaluation.sequence.desc())
        .distinct(Interview.application_id)
        .subquery()
    )
    held = exists(
        select(Interview.id).where(
            Interview.application_id == apps.c.id, Interview.status.in_(HELD)
        )
    )
    rows = await session.execute(
        select(
            apps.c.id,
            apps.c.job_id,
            apps.c.hiring_status,
            ScreeningResult.score,
            ScreeningResult.match_category,
            ScreeningResult.scoring_version,
            ScreeningResult.config_version,
            ScreeningResult.prompt_version,
            ScreeningResult.model,
            interviews.c.overall_score,
            held.label("held"),
            ApplicationOutcome.outcome,
        )
        .select_from(apps)
        .join(ScreeningResult, ScreeningResult.id == apps.c.screening_result_id)
        .outerjoin(interviews, interviews.c.application_id == apps.c.id)
        .outerjoin(ApplicationOutcome, ApplicationOutcome.application_id == apps.c.id)
        # Results from before the match categories (ADR-0097) had another scale.
        .where(ScreeningResult.match_category.is_not(None))
    )
    words: dict[UUID, dict[UUID, int]] = defaultdict(dict)
    for application_id, author_id, recommendation in await session.execute(
        select(HiringInput.application_id, HiringInput.author_id, HiringInput.recommendation)
        .where(HiringInput.application_id.in_(select(apps.c.id)))
        .order_by(HiringInput.created_at, HiringInput.id)
    ):
        words[application_id][author_id] = RECOMMENDED[recommendation]
    people = []
    for row in rows:
        said = list(words.get(row.id, {}).values())
        decided = {"selected": 1, "rejected": 0}.get(row.hiring_status)
        people.append(
            Person(
                job=row.job_id,
                score=row.score,
                category=row.match_category,
                version=_version(row),
                interview=None if row.overall_score is None else float(row.overall_score),
                people=sum(said) / len(said) if said else None,
                decision=decided if row.held else None,
                turned_away_unseen=decided is not None and not row.held,
                work=WORK_GRADES.get(row.outcome or "") if decided == 1 else None,
            )
        )
    kinds: tuple[Kind, ...] = ("interview", "people", "decision", "work")
    return Validity(len(people), [compare(kind, people) for kind in kinds])


__all__ = [
    "MIN_EACH",
    "MIN_PEOPLE",
    "RECOMMENDED",
    "WORK_GRADES",
    "Band",
    "Comparison",
    "Person",
    "Validity",
    "compare",
    "score_validity",
]
