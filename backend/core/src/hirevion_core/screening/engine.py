"""Screening one application (PRD §15 and §16; scoring v2 since C8-39, ADR-0097):

1. **eligibility** (C8-37, ADR-0095): the job's requirements and gate skills checked against the
   resume, with no AI; its failed gates are the result's knock-outs;
2. **matching** (C8-38, ADR-0096): skills by rules on the evidence index, passages retrieved with
   pgvector, and one constrained evidence call whose quotes are checked;
3. **scoring** (`scoring.py`): a deterministic score from evidence-backed credits, each category
   kept with its weight and contribution.

A result is reused when nothing it depends on changed (master plan §6.7): the resume, the job's
version, what the configuration says, the blind rules, the matching, evidence and scoring
versions, and the model. Results made before C8-39 stay readable as `scoring_version` 1."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai import AiServices
from hirevion_core.ai.vectors import compare, stored
from hirevion_core.candidates.intelligence import INTELLIGENCE_VERSION
from hirevion_core.candidates.intelligence import build as build_intelligence
from hirevion_core.candidates.resumes import (
    Resume,
    application_resume,
    resume_intelligence,
    resume_profile,
)
from hirevion_core.db.session import Database
from hirevion_core.documents.originals import Originals
from hirevion_core.documents.resume import parser_of
from hirevion_core.hiring.workflow import sync_from_stage
from hirevion_core.models import (
    Application,
    ApplicationHistory,
    Candidate,
    Document,
    Job,
    JobRequirement,
    JobSkill,
    ScreeningResult,
)
from hirevion_core.screening import config, eligibility, evidence, scoring
from hirevion_core.screening.blind import BLIND_VERSION
from hirevion_core.screening.matching import MATCHING_VERSION, match_application
from hirevion_core.webhooks.events import announce, application_data

SCREENABLE = ("uploaded", "parsed")


def model_name(ai: AiServices) -> str:
    """The profile and model the AI layer will use for strong-tier calls."""
    settings = getattr(ai.llm, "settings", None)
    if settings is None:
        return "unknown"
    return f"{settings.profile}:{settings.llm_model_strong}"


class InputsChanged(Exception):
    """The resume, the candidate's profile or the job changed while the application was being
    screened: the result would describe something that is no longer there. The consumer tries
    again."""


def resume_fingerprint(resume: Resume) -> str:
    """The parts of a candidate's resume that scoring reads, as a hash."""
    content = {
        "profile": resume.profile,
        "skills": [(skill.name, str(skill.years)) for skill in resume.skills],
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()


def cache_key(
    document: Document | None,
    application_id: UUID,
    job: Job,
    settings: config.Config,
    candidate_hash: str,
    model: str,
) -> str:
    """Identifies a result by everything it depends on, so a stale one is never reused: the
    resume, the application (two with no resume must not share a key), the job's version, what
    the configuration says, the candidate's profile, the blind rules, the matching, evidence,
    eligibility and scoring versions, and the model."""
    parts = [
        document.sha256 if document and document.sha256 else f"no-resume-{application_id}",
        str(application_id),
        str(job.id),
        str(job.version),
        config.fingerprint(settings),
        candidate_hash,
        BLIND_VERSION if settings.blind else "open",
        f"matching-{MATCHING_VERSION}",
        evidence.PROMPT_VERSION,
        f"eligibility-{eligibility.ELIGIBILITY_VERSION}",
        f"scoring-{scoring.SCORING_VERSION}",
        model,
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


async def record_stage(
    session: AsyncSession,
    application: Application,
    to_stage: str,
    action: str,
    *,
    actor_id: UUID | None = None,
    reason: str | None = None,
    score: int | None = None,
    rank: int | None = None,
    override: bool = False,
) -> None:
    moved = application.stage != to_stage
    session.add(
        ApplicationHistory(
            organization_id=application.organization_id,
            application_id=application.id,
            from_stage=application.stage,
            to_stage=to_stage,
            action=action,
            reason=reason,
            score=score,
            rank=rank,
            override=override,
            actor_id=actor_id,
        )
    )
    application.stage = to_stage
    # The hiring status (PRD §72) follows the stage, when the stage moves: an assignment that
    # records the same stage again must not rewrite a status that is already further along.
    if moved:
        await sync_from_stage(session, application, actor_id=actor_id, reason=reason)


# Eligibility


def criteria_of(
    job: Job,
    skills: Sequence[JobSkill],
    requirements: Sequence[JobRequirement],
    *,
    gate_policy: str = "not_eligible",
) -> eligibility.Criteria:
    """What the job's eligibility checks: its requirements, its gate skills (with the
    configuration's policy for them), its minimum experience and where it is done."""
    return eligibility.Criteria(
        requirements=[
            eligibility.Requirement(
                r.kind,
                r.statement,
                dict(r.rule or {}),
                r.mandatory,
                r.on_fail,
                r.if_absent,
                r.quote,
            )
            for r in requirements
        ],
        gates=[
            eligibility.Gate(
                s.name,
                None if s.skill_id is None else str(s.skill_id),
                s.min_evidence,
                None if s.min_years is None else float(s.min_years),
                tuple(s.alternatives or ()),
                soft=s.kind == "soft",
            )
            for s in skills
            if s.mandatory
        ],
        experience_min=None if job.experience_min is None else float(job.experience_min),
        location=job.location,
        work_model=job.work_model,
        gate_on_fail=gate_policy,
    )


async def facts_of(
    session: AsyncSession,
    candidate: Candidate,
    document: Document | None,
    *,
    known: dict[str, Any] | None = None,
) -> eligibility.Facts | None:
    """What the application's resume says, read as the score reads it: its own resume's parsed
    profile, else the person's record (an application made before C8-23, or by hand). None when
    neither holds anything: the resume couldn't be read. `known` is the resume's intelligence when
    the caller has it already."""
    profile = resume_profile(document)
    if profile is not None and document is not None:
        intelligence = known or await resume_intelligence(session, document)
        # What a rule looks for in the whole resume, it looks for in English (ADR-0136).
        english = (document.extraction or {}).get("english")
        text = "\n".join(part for part in (document.text, english) if part)
        return eligibility.Facts(profile, intelligence or {}, text)
    record = dict(candidate.profile or {})
    if not record:
        return None
    origin = (
        await session.get(Document, candidate.resume_document_id)
        if candidate.resume_document_id
        else None
    )
    as_of = (origin.created_at if origin is not None else candidate.updated_at).date()
    return eligibility.Facts(
        record,
        await build_intelligence(session, record, as_of=as_of),
        (origin.text if origin is not None else None) or "",
    )


async def assess_eligibility(
    session: AsyncSession,
    job: Job,
    candidate: Candidate,
    document: Document | None,
    *,
    gate_policy: str = "not_eligible",
) -> dict[str, Any]:
    """The application's eligibility as its resume shows it, against the job as it is now."""
    skills = (
        await session.scalars(
            select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
        )
    ).all()
    requirements = (
        await session.scalars(
            select(JobRequirement)
            .where(JobRequirement.job_id == job.id)
            .order_by(JobRequirement.position)
        )
    ).all()
    return eligibility.assess(
        criteria_of(job, skills, requirements, gate_policy=gate_policy),
        await facts_of(session, candidate, document),
    )


# What a result keeps besides the score


def _shown(record: Mapping[str, Any]) -> bool:
    return record.get("status") in ("match", "partial")


def skill_summary(matching: Mapping[str, Any], scored: Mapping[str, Any]) -> dict[str, Any]:
    """The skills matched and missing, as `skill_match` has always listed them."""
    skills = list(matching.get("skills") or [])
    required = [s for s in skills if s.get("importance") == "required"]
    wanted = [s for s in skills if s.get("importance") != "required"]
    preferred = scored["categories"]["preferred"]["score"]
    return {
        "required_score": None
        if scored["must_have_score"] is None
        else round(100 * scored["must_have_score"]),
        "preferred_score": None if preferred is None else round(100 * preferred),
        "matched_required": [s["name"] for s in required if _shown(s)],
        "missing_required": [s["name"] for s in required if not _shown(s)],
        "matched_preferred": [s["name"] for s in wanted if _shown(s)],
        "missing_preferred": [s["name"] for s in wanted if not _shown(s)],
        "short_on_years": [
            s["name"]
            for s in skills
            if s.get("min_years")
            and not s.get("meets_years")
            and s.get("match") in ("direct", "alternative")
        ],
    }


def experience_summary(
    matching: Mapping[str, Any], scored: Mapping[str, Any], job: Job
) -> dict[str, Any]:
    experience = matching.get("experience") or {}
    total = experience.get("total_months")
    category = scored["categories"]["experience"]["score"]
    return {
        "years": None if total is None else round(int(total) / 12, 1),
        "relevant_months": experience.get("relevant_months"),
        "total_months": total,
        "minimum": None if job.experience_min is None else float(job.experience_min),
        "maximum": None if job.experience_max is None else float(job.experience_max),
        "score": None if category is None else round(100 * category),
        "seniority": experience.get("seniority"),
        "notes": [],
    }


async def screen_application(
    db: Database, ai: AiServices, organization_id: UUID, application_id: UUID
) -> ScreeningResult | None:
    """Screens one application (or reuses its result), links it and moves `parsed` → `screened`.
    AI outages raise, so the consumer retries."""
    model = model_name(ai)
    async with db.tenant(organization_id) as session:
        application = await session.get(Application, application_id)
        if application is None:
            return None
        job = await session.get_one(Job, application.job_id)
        candidate = await session.get_one(Candidate, application.candidate_id)
        document = (
            await session.get(Document, application.document_id)
            if application.document_id
            else None
        )
        settings = await config.effective(session, job.id)
        gate_policy = settings.policies["gate_skills"]
        # This job's resume, not whatever the person last uploaded to another job (C8-23).
        resume_read = await application_resume(session, candidate, document)
        candidate_hash = resume_fingerprint(resume_read)
        key = cache_key(document, application.id, job, settings, candidate_hash, model)
        cached = await session.scalar(
            select(ScreeningResult).where(
                ScreeningResult.cache_key == key, ScreeningResult.application_id == application.id
            )
        )
        if cached is not None:
            if (cached.eligibility or {}).get("version") != eligibility.ELIGIBILITY_VERSION:
                # Made before this eligibility: worked out now, with no AI call (C8-37).
                cached.eligibility = await assess_eligibility(
                    session, job, candidate, document, gate_policy=gate_policy
                )
                cached.knockouts = eligibility.knockouts(cached.eligibility)
            await _link(session, application, cached)
            return cached
        assessed = await assess_eligibility(
            session, job, candidate, document, gate_policy=gate_policy
        )
        # None when the two are of different embedding models: one of them is being made again,
        # and the rebuild works the similarity out once it is ready (ADR-0134).
        semantic = compare(stored(job), resume_read.embedding)
        rebuilding = (
            semantic is None and job.embedding is not None and resume_read.embedding is not None
        )
        profile = dict(resume_read.profile)
        contexts = {
            at: str(project.get("context") or "")
            for at, project in enumerate(profile.get("projects") or [])
            if isinstance(project, dict)
        }
        job_version = job.version
        experience_min = None if job.experience_min is None else float(job.experience_min)

    matched = await match_application(db, ai, organization_id, application_id, blind=settings.blind)
    if matched is None:  # the application was removed meanwhile
        return None
    if matched.get("job_version") not in (None, job_version):
        raise InputsChanged(f"the job of application {application_id} changed while screened")
    scored = scoring.score(
        matched,
        assessed,
        experience_min=experience_min,
        settings=settings,
        project_contexts=contexts,
    )
    strengths, concerns, missing = scoring.summary_lines(matched, scored)
    # Read in English, shown with the resume's own words (ADR-0136).
    known = profile.get("language") or {}
    language = str(known.get("code") or "") or None
    untested = [{"reason": "language-untested"}] if known.get("tested") is False else []
    originals = Originals(profile)
    matched, assessed = originals.beside(matched), originals.beside(assessed)
    experience = matched.get("experience") or {}

    async with db.tenant(organization_id) as session:
        application = await session.get_one(Application, application_id)
        current = await session.get_one(Candidate, candidate.id)
        current_document = (
            await session.get(Document, application.document_id)
            if application.document_id
            else None
        )
        if (
            application.document_id != (document.id if document else None)
            or resume_fingerprint(await application_resume(session, current, current_document))
            != candidate_hash
        ):
            raise InputsChanged(f"application {application_id} changed while it was screened")
        result = ScreeningResult(
            organization_id=organization_id,
            application_id=application.id,
            job_id=job.id,
            candidate_id=candidate.id,
            cache_key=key,
            job_version=job_version,
            config_version=settings.version,
            prompt_version=evidence.PROMPT_VERSION,
            model=str(matched.get("model") or "none"),
            blind=settings.blind,
            score=scored["score"],
            factors={},
            skill_match=skill_summary(matched, scored),
            experience=experience_summary(matched, scored, job),
            strengths=strengths,
            concerns=concerns,
            missing=missing,
            knockouts=eligibility.knockouts(assessed),
            semantic_similarity=semantic.value if semantic else None,
            similarity_model=semantic.model if semantic else None,
            eligibility=assessed,
            scoring_version=scoring.SCORING_VERSION,
            criteria=matched,
            categories=scored["categories"],
            match_category=scored["match_category"],
            relevant_months=experience.get("relevant_months"),
            total_months=experience.get("total_months"),
            evidence_coverage=scored["evidence_coverage"],
            required_coverage=scored["required_coverage"],
            must_have_score=scored["must_have_score"],
            responsibilities_score=scored["responsibilities_score"],
            warnings=[*(matched.get("warnings") or []), *untested],
            versions={
                "job": job_version,
                "config": settings.version,
                "parser": parser_of(profile),
                "intelligence": INTELLIGENCE_VERSION,
                "eligibility": eligibility.ELIGIBILITY_VERSION,
                "matching": MATCHING_VERSION,
                "evidence": evidence.PROMPT_VERSION,
                "scoring": scoring.SCORING_VERSION,
                "embedding": matched.get("embedding_model"),
                "blind": BLIND_VERSION if settings.blind else None,
                **({"similarity": "rebuilding"} if rebuilding else {}),
                **({"language": language} if language else {}),
            },
        )
        session.add(result)
        await session.flush()
        await _link(session, application, result)
        return result


async def _link(session: AsyncSession, application: Application, result: ScreeningResult) -> None:
    application.screening_result_id = result.id
    if application.stage in SCREENABLE:
        await record_stage(session, application, "screened", "screened", score=result.score)
    await session.flush()
    await announce(
        session, application.organization_id, "screening.completed", application_data(application)
    )
