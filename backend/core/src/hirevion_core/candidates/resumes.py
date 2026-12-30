"""A resume as one job sees it (C8-23, ADR-0080): the profile, skills and embedding read from the
resume uploaded for that job, not from the person's record. One person can be uploaded to two
jobs with two different resumes; each job is screened and interviewed on its own resume, so a
resume uploaded for one job never changes another job's ranking or questions.

The person's record (`Candidate.profile`, `CandidateSkill`) keeps the latest resume, for what
is about the person rather than one job: their name, contact details and sign-in.

Each resume also keeps its intelligence (C8-36, ADR-0094): its experience in months and each
skill's evidence, worked out once when it was parsed."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai.vectors import StoredVector, stored
from hirevion_core.candidates.intelligence import INTELLIGENCE_VERSION
from hirevion_core.candidates.intelligence import build as build_intelligence
from hirevion_core.candidates.intelligence import build_many as build_intelligences
from hirevion_core.jobs.taxonomy import resolve_skills
from hirevion_core.models import Application, Candidate, CandidateSkill, Document

# What the pipeline keeps beside the profile in `Document.extraction`.
_NOT_PROFILE = frozenset({"dropped", "sections", "model", "intelligence", "warnings", "english"})


@dataclass(frozen=True, slots=True)
class ResumeSkill:
    name: str
    skill_id: UUID | None
    years: Decimal | None


@dataclass(frozen=True, slots=True)
class Resume:
    """What a job reads of a candidate."""

    profile: dict[str, Any]
    skills: list[ResumeSkill]
    embedding: StoredVector | None
    intelligence: dict[str, Any] | None = None
    """As stored when the resume was parsed; None for one parsed before C8-36 or a person's
    record (`resume_intelligence` works it out)."""


def resume_profile(document: Document | None) -> dict[str, Any] | None:
    """The profile parsed from `document`, or None when it has none (not a parsed resume)."""
    if document is None or document.kind != "resume" or not document.extraction:
        return None
    return {k: v for k, v in document.extraction.items() if k not in _NOT_PROFILE}


def stored_intelligence(document: Document | None) -> dict[str, Any] | None:
    """The intelligence kept with `document`, when it is this version's."""
    value = (document.extraction or {}).get("intelligence") if document is not None else None
    return (
        value if isinstance(value, dict) and value.get("version") == INTELLIGENCE_VERSION else None
    )


async def resume_intelligence(
    session: AsyncSession, document: Document | None
) -> dict[str, Any] | None:
    """A parsed resume's intelligence: as kept, or worked out now for one parsed before C8-36
    (and not saved: reading never writes). None when `document` holds no parsed profile."""
    stored = stored_intelligence(document)
    profile = resume_profile(document)
    if stored is not None or profile is None or document is None:
        return stored
    return await build_intelligence(session, profile, as_of=document.created_at.date())


async def resume_intelligences(
    session: AsyncSession, documents: Sequence[Document]
) -> dict[UUID, dict[str, Any]]:
    """`resume_intelligence` of many resumes, by the document's id. One that holds no parsed
    profile isn't in it. After a new INTELLIGENCE_VERSION none is kept, so all are worked out."""
    out = {}
    waiting = []
    for document in documents:
        if (stored := stored_intelligence(document)) is not None:
            out[document.id] = stored
        elif (profile := resume_profile(document)) is not None:
            waiting.append((document.id, (profile, document.created_at.date())))
    worked_out = await build_intelligences(session, [one for _, one in waiting])
    out.update(zip((document_id for document_id, _ in waiting), worked_out, strict=True))
    return out


def profile_for(candidate: Candidate, document: Document | None) -> dict[str, Any]:
    """The profile an application reads: its own resume's, else the person's record's."""
    profile = resume_profile(document)
    return profile if profile is not None else dict(candidate.profile or {})


async def application_document(session: AsyncSession, application_id: UUID) -> Document | None:
    """The resume an application was made with, if it has one."""
    document_id = await session.scalar(
        select(Application.document_id).where(Application.id == application_id)
    )
    return await session.get(Document, document_id) if document_id else None


async def resume_skills(session: AsyncSession, profile: dict[str, Any]) -> list[ResumeSkill]:
    """The profile's skills as the taxonomy names them, each once, in the resume's order."""
    listed = [skill for skill in profile.get("skills") or [] if isinstance(skill, dict)]
    resolved = await resolve_skills(session, [str(skill.get("name") or "") for skill in listed])
    out: list[ResumeSkill] = []
    seen: set[str] = set()
    for skill, known in zip(listed, resolved, strict=True):
        if known is None or known.name.lower() in seen:
            continue
        seen.add(known.name.lower())
        years = skill.get("years")
        out.append(
            ResumeSkill(known.name, known.skill_id, None if years is None else Decimal(str(years)))
        )
    return out


async def application_resume(
    session: AsyncSession, candidate: Candidate, document: Document | None
) -> Resume:
    """The resume an application was made with. An application whose resume holds no parsed
    profile (made before C8-23, or by hand) reads the person's record, as it did before."""
    profile = resume_profile(document)
    if profile is not None and document is not None:
        embedding = stored(document)
        if embedding is None and candidate.resume_document_id == document.id:
            embedding = stored(candidate)  # parsed before resumes kept their own
        return Resume(
            profile,
            await resume_skills(session, profile),
            embedding,
            stored_intelligence(document),
        )
    rows: Sequence[CandidateSkill] = (
        await session.scalars(
            select(CandidateSkill)
            .where(CandidateSkill.candidate_id == candidate.id)
            .order_by(CandidateSkill.position)
        )
    ).all()
    return Resume(
        dict(candidate.profile or {}),
        [ResumeSkill(row.name, row.skill_id, row.years) for row in rows],
        stored(candidate),
    )
