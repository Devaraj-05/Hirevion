"""How a report says what the scores rest on (ADR-0107): the overall score or why there is none,
its two parts, how much of the plan was assessed, the questions that weren't answered, and the
answers a person should listen to. Everything is read from what the evaluation stored, so an
evaluation from before a rule simply says less."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from hirevion_core.evaluation.points import slot_points
from hirevion_core.evaluation.speech import LOW_CONFIDENCE_FLAG
from hirevion_core.hiring.scores import ScoreValue, ScoreView
from hirevion_core.reports import blocks as b
from hirevion_core.reports.blocks import Block
from hirevion_core.reports.data import InterviewData
from hirevion_core.reports.labels import (
    COUNTS_ZERO,
    EXCUSED_LABELS,
    NOT_ENOUGH,
    UNANSWERED_LABELS,
    WITHHELD_LABELS,
)


def score_text(value: ScoreValue | None, *, of_ten: bool = False) -> str:
    """The shown score, with the AI's beside it when a person changed it."""
    if value is None or value.value is None:
        return b.DASH
    scale = " of 10" if of_ten else ""
    if value.change is None:
        return b.score(value.value) + scale
    return f"{b.score(value.value)}{scale} (AI: {b.score(value.ai)})"


def overall_text(view: ScoreView, *, of_ten: bool = False) -> str:
    """The overall score, or that there isn't enough to score. The provisional figure is never
    shown in its place."""
    if view.withheld_reason is not None:
        return NOT_ENOUGH
    return score_text(view.overall, of_ten=of_ten)


def points_text(points: float | None) -> str | None:
    """A coding total: `82.5 of 100`."""
    return f"{points:g} of 100" if points is not None else None


def _summary(data: InterviewData) -> Mapping[str, Any]:
    return (data.evaluation.summary or {}) if data.evaluation is not None else {}


def coding_total(data: InterviewData) -> float | None:
    return slot_points(_summary(data).get("coding") or {})


def _percent(share: float | None) -> str | None:
    return f"{share * 100:.0f} percent" if share is not None else None


def withheld_notice(data: InterviewData) -> list[Block]:
    """Why there is no overall score, and the figure of what was assessed, named for what it is."""
    view = data.scores
    if view is None or view.withheld_reason is None:
        return []
    coverage = _summary(data).get("coverage") or {}
    parts = [WITHHELD_LABELS.get(view.withheld_reason, NOT_ENOUGH)]
    missing = coverage.get("not_assessed") or []
    if missing:
        parts.append(f"Not assessed: {', '.join(missing)}.")
    if view.provisional is not None:
        parts.append(
            f"What was assessed would come to {b.score(view.provisional)} of 10. That is "
            "provisional: it covers only part of the interview, and nothing sorts or compares "
            "by it."
        )
    return [b.notice(" ".join(parts), warning=True)]


def overall_rows(data: InterviewData) -> list[tuple[str, str | None]]:
    """The parts the overall score is made of, and what it covers; nothing for an evaluation from
    before they were kept."""
    summary = _summary(data)
    parts, coverage = summary.get("overall"), summary.get("coverage")
    rows: list[tuple[str, str | None]] = []
    if parts:
        weight = int(parts.get("coding_weight") or 0) if parts.get("coding_counted") else 0
        points = coding_total(data)
        if parts.get("answers") is not None and (points is not None or weight):
            share = f", counts for {100 - weight} percent" if weight else ""
            rows.append(("Answers", f"{b.score(parts['answers'])} of 10{share}"))
        if points is not None:
            rows.append(
                (
                    "Coding",
                    f"{points_text(points)}, counts for {weight} percent"
                    if weight
                    else f"{points_text(points)}, shown beside the overall score",
                )
            )
    if coverage:
        basis = "required skills" if coverage.get("basis") == "required" else "planned skills"
        rows.append(
            ("Assessed", f"{_percent(coverage.get('skill_weight'))} of the weight of the {basis}")
        )
        planned = coverage.get("planned_questions")
        asked = f"{coverage.get('answered', 0)} answered"
        if coverage.get("not_answered"):
            asked += f", {coverage['not_answered']} not answered (each counts 0)"
        rows.append(("Main questions", asked + (f", of {planned} planned" if planned else "")))
    return rows


def question_count(item: Mapping[str, Any]) -> str:
    """A skill's questions: `3 (1 not answered)`."""
    missing = item.get("not_answered") or 0
    return f"{item.get('questions', 0)}" + (f" ({missing} not answered)" if missing else "")


def _numbers(data: InterviewData) -> dict[str, tuple[int, str]]:
    return {str(q.id): (q.position, q.text) for q in data.questions}


def unanswered_table(data: InterviewData) -> list[Block]:
    """The questions that were asked and not answered, with whether each counts."""
    numbers = _numbers(data)
    rows: list[tuple[int, list[str | None]]] = []
    for question_id, scored in data.question_evaluations.items():
        if "not_answered" in scored.flags and str(question_id) in numbers:
            position, text = numbers[str(question_id)]
            question = next(q for q in data.questions if q.id == question_id)
            how = UNANSWERED_LABELS.get(question.status, UNANSWERED_LABELS["silence"])
            rows.append((position, [str(position), text, how, COUNTS_ZERO]))
    for item in (_summary(data).get("coverage") or {}).get("excused") or []:
        if item.get("question_id") in numbers:
            position, text = numbers[item["question_id"]]
            rows.append(
                (
                    position,
                    [
                        str(position),
                        text,
                        UNANSWERED_LABELS.get(str(item.get("how"))),
                        EXCUSED_LABELS.get(str(item.get("excused"))),
                    ],
                )
            )
    if not rows:
        return []
    return [
        b.table(
            "Questions that were asked and not answered",
            ["#", "Question", "What happened", "In the score"],
            [row for _, row in sorted(rows, key=lambda item: item[0])],
        )
    ]


def _listed(numbers: Sequence[int]) -> str:
    names = [str(number) for number in sorted(numbers)]
    if len(names) == 1:
        return f"question {names[0]}"
    return f"questions {', '.join(names[:-1])} and {names[-1]}"


def listen_notice(data: InterviewData) -> list[Block]:
    """The answers speech recognition was unsure of: their score may rest on words that were
    never said."""
    low = [
        q.position
        for q in data.questions
        if (scored := data.question_evaluations.get(q.id)) is not None
        and LOW_CONFIDENCE_FLAG in scored.flags
    ]
    if not low:
        return []
    return [
        b.notice(
            f"Speech recognition was unsure of the answer to {_listed(low)}. A person should "
            "listen to the recording before relying on that score.",
            warning=True,
        )
    ]


def fallback_note(data: InterviewData) -> list[Block]:
    """Answers the live interview judged with its backup rules: said, because they were judged
    again here by the full model and a reader may wonder."""
    numbers = _numbers(data)
    ids = [item for item in _summary(data).get("live_fallback") or [] if item in numbers]
    if not ids:
        return []
    return [
        b.text(
            "The full model was away for a moment during the interview, so simple rules steered "
            f"{_listed([numbers[item][0] for item in ids])}. The scores here are all the full "
            "model's: it judged those answers again afterwards.",
            muted=True,
        )
    ]
