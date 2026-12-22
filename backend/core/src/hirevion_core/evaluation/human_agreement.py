"""How far people agree with each other and with the AI on the same interviews (ADR-0107).

Only submitted blind sheets count (`sheets`). For every question two scorers both scored, their
scores are a pair: one pair per dimension, and one of the question's overall score by the rubric's
weights over the dimensions both gave. The report gives, for people against people and for people
against the AI:

- **weighted kappa** (quadratic weights; 0 is chance, 1 is perfect), with Spearman beside it;
- the **mean difference**, AI minus person, so a positive one means the AI is kinder;
- the **mean absolute difference** and the share within one point.

A figure from a handful of interviews misleads, so nothing is said below `MIN_INTERVIEWS`
interviews and `MIN_ANSWERS` answers: the report then says how many there are and are needed. The
AI is good enough when it agrees with people about as well as they agree with each other.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.evaluation import agreement as stats
from hirevion_core.evaluation.registry import DIMENSIONS
from hirevion_core.evaluation.sheets import submitted
from hirevion_core.models import Evaluation, HumanScore, HumanScoreSheet, QuestionEvaluation

MIN_INTERVIEWS = 10
MIN_ANSWERS = 50
KAPPA_TARGET = 0.6
"""Substantial agreement on the usual reading of kappa."""
AS_CLOSE_WITHIN = 0.1
"""The AI is as close to people as they are to each other when its kappa is at most this lower."""

Pair = tuple[float, float]


@dataclass(slots=True)
class Pairs:
    """The pairs of one comparison, from however many interviews."""

    interviews: set[UUID] = field(default_factory=set)
    questions: list[Pair] = field(default_factory=list)
    by_dimension: dict[str, list[Pair]] = field(default_factory=lambda: defaultdict(list))

    def add(
        self,
        interview_id: UUID,
        first: Mapping[str, float],
        second: Mapping[str, float],
        weights: Mapping[str, float],
    ) -> None:
        shared = [name for name in DIMENSIONS if name in first and name in second]
        if not shared:
            return
        self.interviews.add(interview_id)
        for name in shared:
            self.by_dimension[name].append((first[name], second[name]))
        self.questions.append(
            (_weighted(first, shared, weights), _weighted(second, shared, weights))
        )


def _weighted(
    scores: Mapping[str, float], names: Sequence[str], weights: Mapping[str, float]
) -> float:
    given = {name: float(weights.get(name, 0)) for name in names}
    total = sum(given.values())
    if not total:
        return round(sum(scores[name] for name in names) / len(names), 2)
    return round(sum(scores[name] * weight for name, weight in given.items()) / total, 2)


def _figures(pairs: Sequence[Pair], *, signed: bool, enough: bool) -> dict[str, Any]:
    if not enough:
        return {
            "answers": len(pairs),
            "weighted_kappa": None,
            "spearman": None,
            "mean_difference": None,
            "mean_abs_diff": None,
            "within_one": None,
        }
    summary = stats.summary(pairs)
    difference = sum(first - second for first, second in pairs) / len(pairs) if pairs else None
    return {
        "answers": len(pairs),
        "weighted_kappa": summary["weighted_kappa"],
        "spearman": summary["spearman"],
        "mean_difference": round(difference, 2) if signed and difference is not None else None,
        "mean_abs_diff": summary["mean_abs_diff"],
        "within_one": summary["within_one"],
    }


def comparison(pairs: Pairs, *, signed: bool) -> dict[str, Any]:
    """One comparison's figures, or only its counts while there are too few to say anything.
    `signed`: the first scorer is the AI, so which way it differs means something."""
    enough = len(pairs.interviews) >= MIN_INTERVIEWS and len(pairs.questions) >= MIN_ANSWERS
    overall = _figures(pairs.questions, signed=signed, enough=enough)
    kappa = overall["weighted_kappa"]
    return {
        "interviews": len(pairs.interviews),
        "enough": enough,
        **overall,
        "meets_target": kappa >= KAPPA_TARGET if kappa is not None else None,
        "by_dimension": {
            name: _figures(
                pairs.by_dimension[name],
                signed=signed,
                enough=enough and len(pairs.by_dimension[name]) >= MIN_ANSWERS,
            )
            for name in DIMENSIONS
            if name in pairs.by_dimension
        },
    }


def _scores(dimensions: Mapping[str, Any]) -> dict[str, float]:
    return {
        name: float(value["score"] if isinstance(value, Mapping) else value)
        for name, value in dimensions.items()
    }


async def agreement_report(session: AsyncSession) -> dict[str, Any]:
    """The organisation's agreement (the session's tenant)."""
    sheets = await submitted(session)
    by_interview: dict[UUID, list[UUID]] = defaultdict(list)
    for sheet in sheets:
        by_interview[sheet.interview_id].append(sheet.reviewer_id)
    interviews = list(by_interview)
    human: dict[tuple[UUID, UUID], dict[UUID, dict[str, float]]] = defaultdict(dict)
    ai: dict[UUID, dict[UUID, dict[str, float]]] = defaultdict(dict)
    weights: dict[UUID, dict[str, float]] = {}
    if interviews:
        for score in await session.scalars(
            select(HumanScore).where(HumanScore.interview_id.in_(interviews))
        ):
            human[score.interview_id, score.reviewer_id][score.question_id] = _scores(
                score.dimensions
            )
        rows = await session.execute(
            select(Evaluation, QuestionEvaluation)
            .join(QuestionEvaluation, QuestionEvaluation.evaluation_id == Evaluation.id)
            .where(
                Evaluation.interview_id.in_(interviews),
                Evaluation.kind == "initial",
                Evaluation.status == "ready",
            )
        )
        for evaluation, question in rows:
            weights[evaluation.interview_id] = {
                name: float(value)
                for name, value in (
                    (evaluation.pinned.get("rubric") or {}).get("weights") or {}
                ).items()
            }
            if question.dimensions:
                ai[evaluation.interview_id][question.question_id] = _scores(question.dimensions)

    people, machine = Pairs(), Pairs()
    for interview_id, reviewers in by_interview.items():
        given = weights.get(interview_id, {})
        for first, second in combinations(sorted(reviewers), 2):
            theirs = human[interview_id, second]
            for question_id, scores in human[interview_id, first].items():
                if question_id in theirs:
                    people.add(interview_id, scores, theirs[question_id], given)
        for reviewer in reviewers:
            for question_id, scores in human[interview_id, reviewer].items():
                if question_id in ai[interview_id]:
                    machine.add(interview_id, ai[interview_id][question_id], scores, given)

    between_people = comparison(people, signed=False)
    with_ai = comparison(machine, signed=True)
    kappas = between_people["weighted_kappa"], with_ai["weighted_kappa"]
    waiting = await session.scalar(
        select(func.count())
        .select_from(HumanScoreSheet)
        .where(HumanScoreSheet.submitted_at.is_(None))
    )
    return {
        "minimum": {"interviews": MIN_INTERVIEWS, "answers": MIN_ANSWERS},
        "target_kappa": KAPPA_TARGET,
        "interviews": len(by_interview),
        "scored_by_two": sum(1 for reviewers in by_interview.values() if len(reviewers) > 1),
        "reviewers": len({sheet.reviewer_id for sheet in sheets}),
        "open_sheets": int(waiting or 0),
        "human_human": between_people,
        "human_ai": with_ai,
        "ai_as_close_as_people": kappas[1] >= kappas[0] - AS_CLOSE_WITHIN
        if kappas[0] is not None and kappas[1] is not None
        else None,
    }


_NAMES = {"human_human": "People with each other", "human_ai": "The AI with people"}


def _cell(value: float | None, form: str = ".2f") -> str:
    return "-" if value is None else format(value, form)


def report_markdown(report: Mapping[str, Any], title: str) -> str:
    """The report as Markdown: totals only, no names and nothing about any one interview."""
    minimum = report["minimum"]
    lines = [
        f"# {title}",
        "",
        f"- Interviews scored blind: {report['interviews']} ({report['scored_by_two']} by two or "
        f"more people), by {report['reviewers']} people; {report['open_sheets']} still open.",
        f"- Figures need at least {minimum['interviews']} interviews and {minimum['answers']} "
        f"answers. Target weighted kappa: {report['target_kappa']}.",
        "",
    ]
    for key, name in _NAMES.items():
        part = report[key]
        lines += [f"## {name}", ""]
        if not part["enough"]:
            lines += [
                f"Not enough yet: {part['interviews']} interviews and {part['answers']} answers.",
                "",
            ]
            continue
        signed = key == "human_ai"
        lines += [
            f"{part['interviews']} interviews, {part['answers']} answers. Target "
            f"{'met' if part['meets_target'] else 'NOT met'}.",
            "",
            "| | Answers | Weighted kappa | Mean gap | Within 1 point |"
            + (" AI minus person |" if signed else ""),
            "|---|---|---|---|---|" + ("---|" if signed else ""),
        ]
        rows = {"Question score": part, **part["by_dimension"]}
        for label, item in rows.items():
            lines.append(
                f"| {label.replace('_', ' ')} | {item['answers']} | "
                f"{_cell(item['weighted_kappa'])} | {_cell(item['mean_abs_diff'])} | "
                f"{_cell(item['within_one'], '.0%')} |"
                + (f" {_cell(item['mean_difference'], '+.2f')} |" if signed else "")
            )
        lines.append("")
    close = report["ai_as_close_as_people"]
    if close is not None:
        lines += [
            "The AI agrees with people "
            + ("about as well as" if close else "less well than")
            + " they agree with each other.",
            "",
        ]
    return "\n".join(lines)
