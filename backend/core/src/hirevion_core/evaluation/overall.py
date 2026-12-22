"""The overall score, and when there isn't one (ADR-0107).

From `evaluation-v2`:

- The **answers** part is the skills' mean by the weights the interview was planned with. A
  question that was asked and not answered counts 0 in its skill (`unanswered`).
- The **coding** part counts by the interview's coding weight (`policy.coding.weight`, 0 to 50
  percent, pinned with the evaluation): overall = (1 - w) x answers + w x coding total / 10.
  With no coding question asked, the weight does nothing. Coding asked and not done is 0.
- **Coverage** says how much of the plan the score rests on: the assessed share of the required
  skills' weight (of all the planned skills' when none is required) and of the planned
  questions.
- With too little covered there is **no overall score**: nothing was answered, less than
  `COVERAGE_MIN` of that weight was assessed, or a required skill never was. The evaluation
  keeps the reason (`evaluations.withheld_reason`) and, in its summary, the figure that what
  was assessed would give. That figure is `provisional`: it explains, and nothing may sort,
  average, export or decide by it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from hirevion_core.evaluation.unanswered import UnansweredQuestion
from hirevion_core.models.coding import CODING_WEIGHT_DEFAULT, CODING_WEIGHT_MAX

WithheldReason = Literal["low_coverage", "required_skill_not_assessed", "too_few_answers"]
COVERAGE_MIN = 0.6
"""The least share of the required skills' weight that must be assessed for an overall score."""
MIN_ANSWERED = 1
"""The fewest answered questions (or, when coding counts, submitted code) for an overall score."""


class PlannedSkill(Protocol):
    @property
    def skill(self) -> str: ...
    @property
    def weight(self) -> float: ...
    @property
    def required(self) -> bool: ...
    @property
    def score(self) -> float | None: ...


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of what was planned the evaluation rests on."""

    skill_weight: float
    """The assessed share (0 to 1) of the required skills' weight."""
    basis: Literal["required", "planned"]
    """Whose weight that is: the required skills', or every planned skill's when none is."""
    not_assessed: list[str]
    """The planned skills nothing was assessed on, the required ones first."""
    required_not_assessed: list[str]
    planned_questions: int | None
    """Main questions the interview was planned with; None when it isn't known."""
    asked: int
    answered: int
    not_answered: int
    """Main questions that count 0 because they weren't answered."""
    excused: list[dict[str, Any]]
    """The questions, main or follow-up, that were asked and left out, each with why."""

    @property
    def questions(self) -> float | None:
        """The assessed share of the planned questions."""
        if not self.planned_questions:
            return None
        return round(min(1.0, (self.answered + self.not_answered) / self.planned_questions), 2)

    def as_json(self) -> dict[str, Any]:
        return {
            "skill_weight": self.skill_weight,
            "minimum": COVERAGE_MIN,
            "basis": self.basis,
            "not_assessed": self.not_assessed,
            "required_not_assessed": self.required_not_assessed,
            "questions": self.questions,
            "planned_questions": self.planned_questions,
            "asked": self.asked,
            "answered": self.answered,
            "not_answered": self.not_answered,
            "excused": self.excused,
        }


@dataclass(frozen=True, slots=True)
class Overall:
    score: float | None
    """None when it is withheld."""
    withheld: WithheldReason | None
    provisional: float | None
    """Only when withheld: what the assessed part alone would give."""
    answers: float | None
    coding_points: float | None
    """The coding total out of 100; None when no coding question was reviewed."""
    coding_weight: int
    """Percent, as the interview was set up."""
    coding_counted: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "answers": self.answers,
            "coding_points": self.coding_points,
            "coding_weight": self.coding_weight,
            "coding_counted": self.coding_counted,
            "withheld_reason": self.withheld,
            "provisional": self.provisional,
        }


def coding_weight(policy: Mapping[str, Any]) -> int:
    """The interview's coding weight in percent. Anything that isn't a usable number is the
    default, so a broken policy can't change a score."""
    coding = policy.get("coding")
    value = coding.get("weight") if isinstance(coding, Mapping) else None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return CODING_WEIGHT_DEFAULT
    return max(0, min(CODING_WEIGHT_MAX, round(value)))


def mean(values: Sequence[tuple[float, float]]) -> float | None:
    """The mean of (value, weight) pairs; None with no weight."""
    total = sum(weight for _, weight in values)
    return sum(value * weight for value, weight in values) / total if total else None


def coverage(
    skills: Sequence[PlannedSkill],
    planned: Sequence[str],
    *,
    also_assessed: Sequence[str] = (),
    planned_questions: int | None = None,
    answered: int = 0,
    not_answered: int = 0,
    unanswered: Sequence[UnansweredQuestion] = (),
) -> Coverage:
    """`also_assessed` are skills a counted coding question assessed."""
    names = {name.casefold() for name in planned}
    also = {name.casefold() for name in also_assessed}
    plan = [skill for skill in skills if skill.skill.casefold() in names]
    required = [skill for skill in plan if skill.required]
    basis = required or plan

    def assessed(skill: PlannedSkill) -> bool:
        return skill.score is not None or skill.skill.casefold() in also

    whole = sum(skill.weight for skill in basis)
    if whole > 0:
        share = sum(skill.weight for skill in basis if assessed(skill)) / whole
    else:  # nothing was planned by skill: what was asked is all there is
        share = 1.0 if any(skill.score is not None for skill in skills) else 0.0
    missing_required = [skill.skill for skill in required if not assessed(skill)]
    missing = missing_required + [
        skill.skill for skill in plan if not skill.required and not assessed(skill)
    ]
    excused = [item.as_json() for item in unanswered if item.excused is not None]
    excused_main = sum(1 for item in excused if item["kind"] == "main")
    return Coverage(
        skill_weight=round(share, 2),
        basis="required" if required else "planned",
        not_assessed=missing,
        required_not_assessed=missing_required,
        planned_questions=planned_questions,
        asked=answered + not_answered + excused_main,
        answered=answered,
        not_answered=not_answered,
        excused=excused,
    )


def overall(
    answers: float | None,
    covered: Coverage,
    *,
    answered: int,
    coding_points: float | None = None,
    coding_submitted: bool = False,
    coding_interrupted: bool = False,
    weight: int = CODING_WEIGHT_DEFAULT,
) -> Overall:
    """The overall score, or why there is none. `answered` counts every answered question,
    follow-ups included; `coding_interrupted` says a coding question was cut short by an end
    that wasn't the candidate's doing."""
    counted = weight > 0 and coding_points is not None
    share = weight / 100
    if counted and answers is not None and coding_points is not None:
        value: float | None = (1 - share) * answers + share * coding_points / 10
    elif counted and coding_points is not None and not covered.asked:
        value = coding_points / 10  # an interview of coding questions only
    else:
        value = answers
    value = round(value, 2) if value is not None else None
    withheld: WithheldReason | None = None
    if value is None or answered + (1 if counted and coding_submitted else 0) < MIN_ANSWERED:
        withheld = "too_few_answers"
    elif covered.skill_weight < COVERAGE_MIN:
        withheld = "low_coverage"
    elif weight > 0 and coding_points is None and coding_interrupted:
        # Part of what the score was to be made of is missing, and not by the candidate's doing.
        withheld = "low_coverage"
    elif covered.required_not_assessed:
        withheld = "required_skill_not_assessed"
    return Overall(
        score=value if withheld is None else None,
        withheld=withheld,
        provisional=value if withheld is not None else None,
        answers=round(answers, 2) if answers is not None else None,
        coding_points=coding_points,
        coding_weight=weight,
        coding_counted=counted,
    )
