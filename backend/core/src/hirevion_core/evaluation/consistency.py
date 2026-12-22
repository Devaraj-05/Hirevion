"""Does the same interview get the same score every time (ADR-0107)?

`hv eval-consistency` scores the same synthetic interviews N times, with the prompts, the rubric
and the arithmetic in force, and reports how far the scores move: each dimension, the coding
criteria, the coding total and the overall score. A movement matters most when it changes what a
reader concludes, so a **verdict flip** is counted for every interview whose overall score fell
in more than one of the report's bands (`BANDS`). The gate fails on too much of either.

The interviews are built from the labelled sets: each kind of answer (strong, partial, weak,
pasted, instructions to the evaluator) makes two interviews of three questions, and some also
have a coding question that counts for `CODING_WEIGHT` percent. The mock grader is deterministic,
so a mock run only proves that the check itself works.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import fmean, pstdev
from typing import Any

from hirevion_core.ai.types import LLMService
from hirevion_core.evaluation import registry
from hirevion_core.evaluation.aggregate import SkillPlan, aggregate
from hirevion_core.evaluation.coding import CRITERIA, CodingEvaluator, CodingScore
from hirevion_core.evaluation.evalset import load_coding_set, load_set
from hirevion_core.evaluation.harness import (
    MOCK,
    ORGANIZATION,
    coding_case,
    each,
    models_of,
    provenance,
    question_case,
    spent,
)
from hirevion_core.evaluation.registry import DIMENSIONS, rubric_from_policy
from hirevion_core.evaluation.scoring import QuestionEvaluator, QuestionScore
from hirevion_core.interviews.templates import BUILT_IN_DEFAULTS

RUNS = 5
QUESTIONS_EACH = 3
CODING_WEIGHT = 20
BANDS = (("strong", 8.0), ("good", 6.0), ("mixed", 4.0), ("weak", 0.0))
"""The words the report puts on an overall score, with the lowest score of each."""


@dataclass(frozen=True, slots=True)
class ConsistencyThresholds:
    overall_spread_mean: float = 0.5
    """The interviews' mean distance between their highest and lowest overall score."""
    overall_spread_max: float = 1.0
    dimension_spread_mean: float = 1.0
    """The same over every dimension of every question."""
    flip_rate: float = 0.10
    """The share of interviews whose overall score fell in more than one band."""


@dataclass(frozen=True, slots=True)
class SyntheticInterview:
    id: str
    questions: list[Mapping[str, Any]]
    coding: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Spread:
    """One number's movement over the runs."""

    values: list[float]

    @property
    def spread(self) -> float:
        return round(max(self.values) - min(self.values), 2)

    @property
    def deviation(self) -> float:
        return round(pstdev(self.values), 3)

    @property
    def mean(self) -> float:
        return round(fmean(self.values), 2)


@dataclass(frozen=True, slots=True)
class InterviewSpread:
    id: str
    overall: Spread
    coding_points: Spread | None

    @property
    def bands(self) -> list[str]:
        """The bands its overall score fell in, best first."""
        found = {band(value) for value in self.overall.values}
        return [name for name, _ in BANDS if name in found]

    @property
    def flipped(self) -> bool:
        return len(self.bands) > 1


@dataclass(frozen=True, slots=True)
class ConsistencyRun:
    runs: int
    interviews: list[InterviewSpread]
    dimensions: dict[str, list[Spread]]
    """Each dimension's movement, one entry per question."""
    criteria: dict[str, list[Spread]]
    """Each coding criterion's, one entry per coding question."""
    metrics: dict[str, float]
    failures: list[str] = field(default_factory=list)
    calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    models: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


def band(score: float) -> str:
    return next(name for name, lowest in BANDS if score >= lowest)


def synthetic_interviews() -> list[SyntheticInterview]:
    by_label: dict[str, list[Mapping[str, Any]]] = {}
    for item in load_set()["cases"]:
        by_label.setdefault(str(item["label"]), []).append(item)
    code: dict[str, Mapping[str, Any]] = {}
    for item in load_coding_set()["cases"]:
        code.setdefault(str(item["label"]), item)
    interviews = []
    for label, items in by_label.items():
        for start in range(0, len(items), QUESTIONS_EACH):
            number = start // QUESTIONS_EACH + 1
            interviews.append(
                SyntheticInterview(
                    id=f"{label}-{number}",
                    questions=items[start : start + QUESTIONS_EACH],
                    coding=code.get(label) if number == 1 else None,
                )
            )
    return interviews


def check(metrics: Mapping[str, float], thresholds: ConsistencyThresholds) -> list[str]:
    failures = []
    for name in ("overall_spread_mean", "overall_spread_max", "dimension_spread_mean", "flip_rate"):
        limit = getattr(thresholds, name)
        if metrics[name] > limit:
            failures.append(f"{name} is {metrics[name]:.3f}, over {limit:.2f}")
    return failures


async def run_consistency(
    llm: LLMService,
    *,
    runs: int = RUNS,
    interviews: Sequence[SyntheticInterview] | None = None,
    thresholds: ConsistencyThresholds | None = None,
    recorder_rows: list[dict[str, Any]] | None = None,
    concurrency: int = 1,
) -> ConsistencyRun:
    """Scores every interview `runs` times. The synthesis isn't repeated: it writes text, and no
    score comes from it."""
    if runs < 2:
        raise ValueError("comparing runs takes at least two")
    interviews = list(interviews if interviews is not None else synthetic_interviews())
    evaluator, reviewer = QuestionEvaluator(llm), CodingEvaluator(llm)
    rubric = rubric_from_policy(BUILT_IN_DEFAULTS["rubric"])
    refs = {"harness": "consistency"}

    async def score(
        job: tuple[SyntheticInterview, int],
    ) -> tuple[list[QuestionScore], CodingScore | None, float, float | None]:
        interview, _ = job
        scores = [
            await evaluator.evaluate(
                ORGANIZATION, question_case(item, str(item["answer"])), rubric, refs=refs
            )
            for item in interview.questions
        ]
        review = None
        if interview.coding is not None:
            case = coding_case(interview.coding, str(interview.coding["code"]))
            review = await reviewer.evaluate(ORGANIZATION, case, refs=refs)
        skills = dict.fromkeys(str(item["skill"]) for item in interview.questions)
        result = aggregate(
            scores,
            [SkillPlan(name, 1.0, True) for name in skills],
            rubric,
            [review] if review is not None else [],
            planned_questions=len(interview.questions),
            coding_weight=CODING_WEIGHT,
        )
        if result.overall is None or result.result is None:
            raise ValueError(f"the synthetic interview {interview.id} got no overall score")
        return scores, review, result.overall, result.result.coding_points

    jobs = [(interview, number) for interview in interviews for number in range(runs)]
    scored = await each(jobs, score, concurrency)
    dimensions: dict[str, list[Spread]] = {name: [] for name in DIMENSIONS}
    criteria: dict[str, list[Spread]] = {name: [] for name in CRITERIA}
    spreads = []
    for index, interview in enumerate(interviews):
        own = scored[index * runs : (index + 1) * runs]
        for position in range(len(interview.questions)):
            for name in DIMENSIONS:
                values = [scores[position].dimensions[name].score for scores, *_ in own]
                dimensions[name].append(Spread(values))
        reviews = [review for _, review, *_ in own if review is not None]
        if reviews:
            for name in CRITERIA:
                criteria[name].append(Spread([r.criteria[name].score for r in reviews]))
        points = [value for *_, value in own if value is not None]
        spreads.append(
            InterviewSpread(
                interview.id,
                Spread([overall for _, _, overall, _ in own]),
                Spread(points) if points else None,
            )
        )
    overall = [item.overall.spread for item in spreads]
    every = [item.spread for values in dimensions.values() for item in values]
    metrics = {
        "overall_spread_mean": round(fmean(overall), 3),
        "overall_spread_max": max(overall),
        "dimension_spread_mean": round(fmean(every), 3),
        "dimension_spread_max": max(every),
        "flip_rate": round(sum(item.flipped for item in spreads) / len(spreads), 4),
    }
    rows = recorder_rows or []
    return ConsistencyRun(
        runs=runs,
        interviews=spreads,
        dimensions=dimensions,
        criteria={name: values for name, values in criteria.items() if values},
        metrics=metrics,
        failures=check(metrics, thresholds or ConsistencyThresholds()),
        calls=len(rows),
        tokens=sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in rows),
        cost_usd=float(sum(r["cost_usd"] for r in rows)),
        models=models_of(rows),
    )


def _spread_rows(values: Mapping[str, Sequence[Spread]]) -> list[str]:
    return [
        f"| {name.replace('_', ' ')} | {fmean(s.spread for s in spreads):.2f} | "
        f"{max(s.spread for s in spreads):.2f} | {fmean(s.deviation for s in spreads):.2f} |"
        for name, spreads in values.items()
    ]


def report_markdown(
    run: ConsistencyRun, profile: str, thresholds: ConsistencyThresholds | None = None
) -> str:
    limits = thresholds or ConsistencyThresholds()
    mock = profile == MOCK
    bands = ", ".join(f"{name} from {lowest:g}" for name, lowest in BANDS)
    note = (
        [
            "- **Mock, pipeline only:** no model took part. The mock grader always gives the same "
            "answer to the same input, so a spread of 0 here says nothing about a real model. "
            "Measure that with `uv run hv eval-consistency --live`.",
        ]
        if mock
        else []
    )
    return "\n".join(
        [
            f"# Scoring consistency{' (mock, pipeline only)' if mock else ' (live model)'}",
            "",
            provenance(profile, run.models),
            f"- **Prompts:** `{registry.ACTIVE_QUESTION_PROMPT}` with `{registry.ACTIVE_RUBRIC}`; "
            f"`{registry.ACTIVE_CODING_PROMPT}` with `{registry.ACTIVE_CODING_RUBRIC}`; scores by "
            f"`{registry.EVALUATION_VERSION}`.",
            f"- **Done:** {len(run.interviews)} synthetic interviews, each scored {run.runs} "
            f"times. Calls: {spent(run.calls, run.tokens, run.cost_usd, profile)}.",
            f"- **Verdict:** {'passed' if run.passed else '**failed**'}.",
            *(f"- {failure}" for failure in run.failures),
            *note,
            "",
            "Spread is the highest score minus the lowest one over the runs, on the 0 to 10 "
            f"scale. A verdict flip is an overall score that fell in more than one band ({bands}).",
            "",
            "| Measure | Value | Limit |",
            "|---|---|---|",
            f"| Overall score, mean spread | {run.metrics['overall_spread_mean']:.2f} | "
            f"{limits.overall_spread_mean:.2f} |",
            f"| Overall score, largest spread | {run.metrics['overall_spread_max']:.2f} | "
            f"{limits.overall_spread_max:.2f} |",
            f"| Dimensions, mean spread | {run.metrics['dimension_spread_mean']:.2f} | "
            f"{limits.dimension_spread_mean:.2f} |",
            f"| Dimensions, largest spread | {run.metrics['dimension_spread_max']:.2f} | |",
            f"| Interviews with a verdict flip | {run.metrics['flip_rate']:.0%} | "
            f"{limits.flip_rate:.0%} |",
            "",
            "## Dimensions of the answers",
            "",
            "| Dimension | Mean spread | Largest spread | Mean deviation |",
            "|---|---|---|---|",
            *_spread_rows(run.dimensions),
            "",
            "## Coding criteria",
            "",
            "| Criterion | Mean spread | Largest spread | Mean deviation |",
            "|---|---|---|---|",
            *_spread_rows(run.criteria),
            "",
            "## Interviews",
            "",
            "| Interview | Mean overall | Spread | Deviation | Coding points | Bands |",
            "|---|---|---|---|---|---|",
            *(
                f"| {item.id} | {item.overall.mean:.2f} | {item.overall.spread:.2f} | "
                f"{item.overall.deviation:.2f} | {_points(item.coding_points)} | "
                f"{' and '.join(item.bands)}{' (flip)' if item.flipped else ''} |"
                for item in run.interviews
            ),
            "",
        ]
    )


def _points(spread: Spread | None) -> str:
    if spread is None:
        return "no coding"
    return f"{spread.mean:.1f} (spread {spread.spread:.1f})"
