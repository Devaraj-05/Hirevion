"""ContextBuilder (PRD §34, master plan §6.8): everything the engine plans from, read once when
the interview starts. Resume evidence, the JD's skills, the pinned template version's settings
(the interview's policy snapshot), the question library and the organisation's FAQ.

This is the engine's only component that reads the database; the rest work on the
`InterviewContext` it returns.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.candidates.resumes import application_document, profile_for
from hirevion_core.engine.state import CandidateInfo, JobInfo
from hirevion_core.interview_languages import pack_for
from hirevion_core.models import (
    Candidate,
    CandidateAccount,
    Interview,
    InterviewQuestionPlan,
    Job,
    JobSkill,
    Organization,
    OrganizationSettings,
    Question,
    QuestionVersion,
)

LIBRARY_PER_SKILL = 60


@dataclass(frozen=True, slots=True)
class LibraryQuestion:
    question_id: UUID
    version: int
    text: str
    skill_name: str
    difficulty: str
    type: str
    topic: str | None = None
    expected_concepts: Sequence[str] = ()
    rubric: Sequence[dict[str, Any]] = ()
    time_limit_seconds: int | None = None
    follow_up_rules: Sequence[dict[str, Any]] = ()
    coding: dict[str, Any] | None = None
    original_text: str | None = None
    """As it was written, when `text` is its translation into the interview's language."""


@dataclass(frozen=True, slots=True)
class JobSkillInfo:
    name: str
    importance: str


@dataclass(frozen=True, slots=True)
class FaqEntry:
    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class InterviewContext:
    interview_id: UUID
    organization_id: UUID
    candidate: CandidateInfo
    job: JobInfo
    duration_minutes: int
    policy: dict[str, Any]
    job_skills: Sequence[JobSkillInfo] = ()
    profile: dict[str, Any] = field(default_factory=dict)
    pinned: Sequence[LibraryQuestion] = ()
    library: Sequence[LibraryQuestion] = ()
    faq: Sequence[FaqEntry] = ()
    plan: Sequence[dict[str, Any]] = ()
    """The interview's prepared questions when they are ready (C8-10): the pool's source."""
    plan_version: int = 0
    language: str = "en-IN"
    """The language it is held in, by its locale (`hirevion_core.interview_languages`)."""

    @property
    def template_skills(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self.policy.get("skills") or []]

    @property
    def difficulty_mix(self) -> dict[str, int]:
        mix = self.policy.get("difficulty") or {}
        return {key: int(mix.get(key, 0)) for key in ("easy", "medium", "hard")}

    @property
    def question_count(self) -> int:
        return int(self.policy.get("question_count") or max(1, len(self.template_skills)))

    @property
    def question_types(self) -> list[str]:
        return [str(t) for t in self.policy.get("question_types") or []]

    @property
    def accommodations(self) -> list[str]:
        return [str(a) for a in self.policy.get("accommodations") or []]

    @property
    def coding(self) -> dict[str, Any]:
        return dict(self.policy.get("coding") or {})


def _first_name(name: str, language: str) -> str:
    parts = name.split()
    return parts[0] if parts else pack_for(language).phrases.nameless


def question_key(question: LibraryQuestion) -> str:
    return f"q:{question.question_id}:{question.version}"


def translated(
    question: LibraryQuestion, translations: Mapping[str, dict[str, Any]]
) -> LibraryQuestion:
    """The question as the plan put it into the interview's language (ADR-0161), if it did."""
    found = translations.get(question_key(question))
    if not found or question.original_text is not None:
        return question
    rules = [dict(rule) for rule in question.follow_up_rules]
    for rule, prompt in zip(rules, found.get("follow_ups") or [], strict=False):
        rule["prompt"] = prompt
    return replace(
        question,
        text=str(found["text"]),
        follow_up_rules=tuple(rules),
        original_text=question.text,
    )


def library_question(version: QuestionVersion) -> LibraryQuestion:
    return LibraryQuestion(
        question_id=version.question_id,
        version=version.version,
        text=version.text,
        skill_name=version.skill_name,
        difficulty=version.difficulty,
        type=version.type,
        topic=version.topic,
        expected_concepts=tuple(version.expected_concepts or ()),
        rubric=tuple(version.rubric or ()),
        time_limit_seconds=version.time_limit_seconds,
        follow_up_rules=tuple(version.follow_up_rules or ()),
        coding=version.coding,
    )


def faq_entries(briefing: dict[str, Any] | None) -> list[FaqEntry]:
    entries = []
    for item in (briefing or {}).get("faq") or []:
        question, answer = str(item.get("question") or ""), str(item.get("answer") or "")
        if question.strip() and answer.strip():
            entries.append(FaqEntry(question.strip(), answer.strip()))
    return entries


class ContextBuilder:
    """Reads one interview's context inside its tenant's session."""

    async def build(self, session: AsyncSession, interview: Interview) -> InterviewContext:
        job = await session.get_one(Job, interview.job_id)
        candidate = await session.get_one(Candidate, interview.candidate_id)
        organization = await session.get_one(Organization, interview.organization_id)
        account_name = await session.scalar(
            select(CandidateAccount.name).where(CandidateAccount.candidate_id == candidate.id)
        )
        job_skills = (
            await session.scalars(
                select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
            )
        ).all()
        briefing = await session.scalar(
            select(OrganizationSettings.interview_briefing).where(
                OrganizationSettings.organization_id == interview.organization_id
            )
        )
        policy = dict(interview.policy or {})
        pinned = await self.pinned(session, interview.questions)
        names = {str(item.get("name", "")).casefold() for item in policy.get("skills") or []}
        if policy.get("use_jd", True):
            names |= {s.name.casefold() for s in job_skills if s.importance == "required"}
        library = await self._library(session, sorted(n for n in names if n))
        # The resume uploaded for this job, not the one the person last sent elsewhere (C8-23).
        document = await application_document(session, interview.application_id)
        profile = profile_for(candidate, document)
        years = profile.get("total_experience_years")
        plan = await session.get(InterviewQuestionPlan, interview.id)
        words = plan.translations if plan is not None and plan.status == "ready" else {}
        return InterviewContext(
            interview_id=interview.id,
            organization_id=interview.organization_id,
            candidate=CandidateInfo(
                id=str(candidate.id),
                first_name=_first_name(account_name or candidate.name, interview.locale),
                experience_years=float(years) if isinstance(years, int | float) else None,
            ),
            job=JobInfo(id=str(job.id), title=job.title, company=organization.name),
            duration_minutes=interview.duration_minutes,
            policy=policy,
            job_skills=[JobSkillInfo(s.name, s.importance) for s in job_skills],
            profile=profile if policy.get("use_resume", True) else {},
            pinned=[translated(question, words) for question in pinned],
            library=[translated(question, words) for question in library],
            faq=faq_entries(briefing),
            plan=list(plan.items) if plan is not None and plan.status == "ready" else [],
            plan_version=plan.version if plan is not None and plan.status == "ready" else 0,
            language=interview.locale,
        )

    async def pinned(
        self, session: AsyncSession, refs: Sequence[dict[str, Any]]
    ) -> list[LibraryQuestion]:
        """The template's pinned questions, in its order, at the versions the interview keeps."""
        keys = [(UUID(str(r["question_id"])), int(r["version"])) for r in refs]
        if not keys:
            return []
        rows = (
            await session.scalars(
                select(QuestionVersion).where(
                    tuple_(QuestionVersion.question_id, QuestionVersion.version).in_(keys)
                )
            )
        ).all()
        found = {(row.question_id, row.version): row for row in rows}
        return [library_question(found[key]) for key in keys if key in found]

    async def _library(self, session: AsyncSession, skills: Sequence[str]) -> list[LibraryQuestion]:
        if not skills:
            return []
        current = and_(
            QuestionVersion.question_id == Question.id,
            QuestionVersion.version == Question.current_version,
        )
        rows = (
            await session.scalars(
                select(QuestionVersion)
                .select_from(Question)
                .join(QuestionVersion, current)
                .where(
                    Question.status == "approved",
                    func.lower(QuestionVersion.skill_name).in_(skills),
                )
                .order_by(QuestionVersion.question_id)
                .limit(LIBRARY_PER_SKILL * len(skills))
            )
        ).all()
        return [library_question(row) for row in rows]
