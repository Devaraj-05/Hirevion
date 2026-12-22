"""What the evaluator reads about a finished interview: its answered questions with the
candidate's turns from the stored transcript, the skills' plan and the rubric.

Only candidate turns that match a stored answer are used. An utterance that was not an answer (a
request to repeat, a try at instructing the AI) is in the transcript but is never sent to a model
or cited as evidence. The introduction and the final questions are not scored. A question that was
asked and got no answer is listed with how that came about and whether it counts (`unanswered`,
ADR-0107). A coding question is reviewed from its final code (its latest submission, else the last
text the console saved), never from the transcript (SP-16).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.coding.final import final_codes
from hirevion_core.engine.analysis import ANSWER_MAX
from hirevion_core.evaluation.aggregate import SkillPlan
from hirevion_core.evaluation.coding import CodingCase
from hirevion_core.evaluation.evidence import Turn
from hirevion_core.evaluation.overall import coding_weight
from hirevion_core.evaluation.registry import (
    EVALUATION_V1,
    EVALUATION_VERSION,
    Rubric,
    rubric_from_policy,
)
from hirevion_core.evaluation.scoring import SCORED_KINDS, ParentContext, QuestionCase
from hirevion_core.evaluation.unanswered import (
    Ending,
    How,
    UnansweredQuestion,
    coding_excuse,
    excuses,
    gave_no_answer,
    how_unanswered,
)
from hirevion_core.models import (
    CodingSubmission,
    Interview,
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
    TranscriptSegment,
    WorkspaceSnapshot,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EvaluationInputs:
    cases: list[QuestionCase]
    plan: list[SkillPlan]
    rubric: Rubric
    segments: int
    coding: list[CodingCase] = field(default_factory=list)
    unanswered: list[UnansweredQuestion] = field(default_factory=list)
    """The main questions and follow-ups that were asked and not answered."""
    planned_questions: int | None = None
    coding_weight: int = 0

    @property
    def live_fallback(self) -> list[str]:
        """The questions whose answer the live interview judged with its backup rules."""
        return [case.question_id for case in self.cases if case.live_fallback]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _is_answer(segment: str, answer: str) -> bool:
    a, b = _norm(segment), _norm(answer)
    return a == b or (len(b) >= ANSWER_MAX - 50 and a.startswith(b))  # stored answers are cut


def plan_from(state: Mapping[str, Any] | None, policy: Mapping[str, Any]) -> list[SkillPlan]:
    """The skills the interview was planned around: the engine's (which add the job's required
    skills), else the template's."""
    skills = (state or {}).get("skills") or policy.get("skills") or []
    plan = []
    for item in skills:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        weight = item.get("weight")
        plan.append(
            SkillPlan(
                name,
                float(weight) if isinstance(weight, int | float) and weight > 0 else 1.0,
                bool(item.get("required")),
            )
        )
    return plan


def _question_rubrics(state: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    pool = (state or {}).get("pool") or []
    return {str(item.get("text")): list(item.get("rubric") or []) for item in pool}


def planned_questions(state: Mapping[str, Any] | None, policy: Mapping[str, Any]) -> int | None:
    """How many main questions the interview was planned with: the engine's, else the
    template's count."""
    planned = sum(len(skill.get("ladder") or []) for skill in (state or {}).get("skills") or [])
    count = planned or policy.get("question_count")
    return int(count) if isinstance(count, int | float) and count > 0 else None


def _ending(interview: Interview, row: InterviewSession | None) -> Ending:
    state = (row.state if row is not None else None) or {}
    return Ending(
        at=(row.ended_at if row is not None else None)
        or interview.completed_at
        or interview.ended_at,
        deadline=row.deadline_at if row is not None else None,
        # An interview from before the reason was kept may still have it in the engine's state.
        reason=interview.ended_reason or state.get("ended_reason"),
    )


async def load_inputs(
    session: AsyncSession, interview: Interview, *, version: str = EVALUATION_VERSION
) -> EvaluationInputs:
    """`version` is the evaluation's: `evaluation-v1` (a pinned re-run) scored every question
    with a recorded answer, whatever it said, and knew nothing of the others."""
    questions = (
        await session.scalars(
            select(InterviewQuestion)
            .where(InterviewQuestion.interview_id == interview.id)
            .order_by(InterviewQuestion.position)
        )
    ).all()
    answers = (
        await session.scalars(
            select(InterviewAnswer)
            .where(InterviewAnswer.interview_id == interview.id)
            .order_by(InterviewAnswer.created_at)
        )
    ).all()
    segments = (
        await session.scalars(
            select(TranscriptSegment)
            .where(
                TranscriptSegment.interview_id == interview.id,
                TranscriptSegment.speaker == "candidate",
            )
            .order_by(TranscriptSegment.seq)
        )
    ).all()
    # Each question's design notes: the latest text the notes pad saved (ADR-0041).
    notes: dict[Any, str] = {}
    for snapshot in await session.scalars(
        select(WorkspaceSnapshot)
        .where(
            WorkspaceSnapshot.interview_id == interview.id,
            WorkspaceSnapshot.kind == "whiteboard",
        )
        .order_by(WorkspaceSnapshot.created_at, WorkspaceSnapshot.id)
    ):
        notes[snapshot.question_id] = snapshot.content
    row = await session.get(InterviewSession, interview.id)
    state = row.state if row is not None and row.state else None
    rubrics = _question_rubrics(state)

    answers_by: dict[Any, list[InterviewAnswer]] = {}
    for answer in answers:
        answers_by.setdefault(answer.question_id, []).append(answer)
    by_id = {q.id: q for q in questions}

    def turns_for(question: InterviewQuestion) -> list[Turn]:
        given = answers_by.get(question.id, [])
        return [
            Turn(
                s.seq,
                s.text,
                s.start_ms,
                s.end_ms,
                str(question.id),
                float(s.confidence) if s.confidence is not None else None,
            )
            for s in segments
            if s.question_id == question.id and any(_is_answer(s.text, a.text) for a in given)
        ]

    counts_silence = version != EVALUATION_V1
    cases: list[QuestionCase] = []
    silent: dict[UUID, How] = {}
    for question in questions:
        if question.kind not in SCORED_KINDS:
            continue
        given = answers_by.get(question.id, [])
        turns = turns_for(question)
        if counts_silence and (not turns or gave_no_answer(given) is not None):
            silent[question.id] = how_unanswered(question, given)
        elif not turns and given:
            log.warning("Question %s has an answer but no stored transcript turn", question.id)
        if not turns or question.id in silent:
            continue
        parent = by_id.get(question.parent_id) if question.parent_id else None
        flags = sorted({flag for a in given for flag in a.flags})
        cases.append(
            QuestionCase(
                question_id=str(question.id),
                kind=question.kind,
                skill=question.skill,
                difficulty=question.difficulty,
                text=question.text,
                turns=turns,
                expected_concepts=list(question.expected_concepts),
                question_rubric=rubrics.get(question.text, []),
                parent=ParentContext(
                    parent.text, " ".join(a.text for a in answers_by.get(parent.id, []))
                )
                if parent is not None
                else None,
                flags=flags,
                late=any(a.late for a in given),
                # Only a design question's notes count, whatever a desktop saved elsewhere.
                design_notes=notes.get(question.id, "")
                if question.workspace == "whiteboard"
                else "",
                live_fallback=any((a.analysis or {}).get("source") == "heuristic" for a in given),
            )
        )
    ending = _ending(interview, row)
    excused = excuses(questions, silent, {UUID(case.question_id) for case in cases}, ending)
    unanswered = [
        UnansweredQuestion(
            question_id=str(question.id),
            kind=question.kind,
            skill=question.skill,
            difficulty=question.difficulty,
            text=question.text,
            how=silent[question.id],
            excused=excused[question.id],
        )
        for question in questions
        if question.id in silent
    ]
    return EvaluationInputs(
        cases=cases,
        plan=plan_from(state, interview.policy),
        rubric=rubric_from_policy(interview.policy.get("rubric")),
        segments=len(segments),
        coding=await _coding_cases(
            session, interview, questions, rubrics, segments, ending if counts_silence else None
        ),
        unanswered=unanswered,
        planned_questions=planned_questions(state, interview.policy),
        coding_weight=coding_weight(interview.policy),
    )


async def _coding_cases(
    session: AsyncSession,
    interview: Interview,
    questions: Sequence[InterviewQuestion],
    rubrics: Mapping[str, list[dict[str, Any]]],
    segments: Sequence[TranscriptSegment],
    ending: Ending | None,
) -> list[CodingCase]:
    """Each asked coding question with its final code (the latest submission, else the last text
    the code area saved, else nothing, reviewed as unanswered) and what the candidate said while
    it was open (ADR-0104). With `ending`, having no code can be excused."""
    coding = [q for q in questions if q.kind == "coding"]
    if not coding:
        return []
    submissions = (
        await session.scalars(
            select(CodingSubmission)
            .where(CodingSubmission.interview_id == interview.id)
            .order_by(CodingSubmission.created_at, CodingSubmission.id)
        )
    ).all()
    snapshots = (
        await session.scalars(
            select(WorkspaceSnapshot)
            .where(WorkspaceSnapshot.interview_id == interview.id, WorkspaceSnapshot.kind == "code")
            .order_by(WorkspaceSnapshot.created_at, WorkspaceSnapshot.id)
        )
    ).all()
    finals = final_codes(submissions, snapshots)
    cases = []
    for question in coding:
        final = finals.get(question.id)
        code = final.code if final else ""
        language = final.language if final else None
        source = final.source if final else "none"
        ref = final.submission_id if final else None
        cases.append(
            CodingCase(
                question_id=str(question.id),
                skill=question.skill,
                difficulty=question.difficulty,
                text=question.text,
                language=language or (question.languages[0] if question.languages else None),
                code=code,
                submission_id=ref,
                source=source,  # type: ignore[arg-type]
                expected_concepts=list(question.expected_concepts),
                question_rubric=rubrics.get(question.text, []),
                explanation=" ".join(s.text for s in segments if s.question_id == question.id),
                excused=coding_excuse(question, ending)
                if ending is not None and not code.strip()
                else None,
            )
        )
    return cases


def skills_json(plan: Sequence[SkillPlan]) -> list[dict[str, Any]]:
    return [{"name": s.name, "weight": s.weight, "required": s.required} for s in plan]
