"""The hybrid matching engine (C8-38, ADR-0096): a job's criteria against a resume, the way a
careful recruiter reads it.

- **Skills, by rules first.** Each of the job's skills is looked up in the resume's evidence index
  (C8-36): the same skill (its name, an alias or its taxonomy id) is a `direct` match, one the job
  accepts in its place an `alternative`; both are final, with the evidence level, months and last
  use against what the skill asks. A skill counts once, however often the resume writes it. A
  taxonomy relation (`implies`, `related`, `broader`) is recorded apart as a `related` match, a
  weaker one; it is never taken for the skill itself.
- **What rules can't settle** (a related or missing skill, a soft skill) and what rules can't read
  at all (responsibilities, projects, domain, seniority) go to one constrained LLM call
  (`screening.evidence`), with the resume passages pgvector proposes for each.
- **Experience relevance, in months:** the merged months of the jobs that show a must-have skill at
  work or that a matched responsibility cites; the months since; each job's similarity to the
  job's title; and seniority, from the latest title or else the years.

`match_application` returns the matching record and stores nothing but the passages; scoring and
results (C8-39) take it from there."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from hirevion_core.ai import AiServices
from hirevion_core.candidates.intelligence import LEVELS, label
from hirevion_core.candidates.intelligence import build as build_intelligence
from hirevion_core.candidates.resumes import resume_intelligence, resume_profile
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import mentions
from hirevion_core.jobs.synonyms import related_terms
from hirevion_core.jobs.taxonomy_data import Relation, fold
from hirevion_core.models import (
    Application,
    Candidate,
    Document,
    DocumentPassage,
    Job,
    JobSkill,
    Skill,
    SkillRelation,
)
from hirevion_core.screening import evidence, passages
from hirevion_core.screening.blind import blind_text, own_names

MATCHING_VERSION = 1
MATCHES = ("direct", "alternative", "related", "none")
JUDGED_SKILLS_MAX = 20
RESPONSIBILITIES_MAX = 20
PROJECTS_MAX = 6
_EVIDENCE_SHOWN = 3
_RANK = {level: rank for rank, level in enumerate(LEVELS)}  # professional first
_ENOUGH = {"any": "mentioned", "project": "project", "professional": "professional"}

Relations = Mapping[str, Sequence[tuple[str, str]]]
"""A skill (folded) to the skills whose evidence suggests it, each with the relation's kind."""


@dataclass(frozen=True, slots=True)
class SkillCriterion:
    name: str
    skill_id: str | None = None
    importance: str = "required"
    kind: str = "technical"
    mandatory: bool = False
    weight: int = 1
    min_evidence: str = "any"
    min_years: float | None = None
    alternatives: tuple[str, ...] = ()


def criterion_of(skill: JobSkill) -> SkillCriterion:
    return SkillCriterion(
        skill.name,
        None if skill.skill_id is None else str(skill.skill_id),
        skill.importance,
        skill.kind,
        skill.mandatory,
        skill.weight,
        skill.min_evidence,
        None if skill.min_years is None else float(skill.min_years),
        tuple(skill.alternatives or ()),
    )


def spellings(name: str) -> frozenset[str]:
    """Every folded spelling of the skill `name` names, the name itself included."""
    return frozenset({fold(name)}) | related_terms(name)


def find(
    index: Sequence[Mapping[str, Any]], name: str, skill_id: str | None = None
) -> Mapping[str, Any] | None:
    """The evidence index's entry for the skill `name` (by taxonomy id or any spelling)."""
    wanted = spellings(name)
    return next(
        (
            entry
            for entry in index
            if (skill_id and entry.get("skill_id") == skill_id)
            or fold(str(entry.get("name") or "")) in wanted
        ),
        None,
    )


def relations_from(relations: Iterable[Relation]) -> dict[str, list[tuple[str, str]]]:
    """Each skill, to the skills whose evidence suggests it: what implies it, what is a kind of
    it, and (both ways) what is related to it."""
    out: dict[str, list[tuple[str, str]]] = {}
    for relation in relations:
        out.setdefault(fold(relation.target), []).append((fold(relation.source), relation.kind))
        if relation.kind == "related":
            out.setdefault(fold(relation.source), []).append((fold(relation.target), "related"))
    return out


def _related(
    index: Sequence[Mapping[str, Any]], name: str, relations: Relations
) -> tuple[Mapping[str, Any] | None, str | None]:
    suggesting: dict[str, str] = {}
    for spelling in spellings(name):
        for source, kind in relations.get(spelling, ()):
            suggesting.setdefault(source, kind)
    for entry in index:  # strongest evidence first
        relation = suggesting.get(fold(str(entry.get("name") or "")))
        if relation is not None:
            return entry, relation
    return None, None


def _record(
    criterion: SkillCriterion,
    match: str,
    entry: Mapping[str, Any] | None,
    relation: str | None,
) -> dict[str, Any]:
    occurrences = list((entry or {}).get("occurrences") or [])
    level = str(entry["level"]) if entry is not None else None
    months = int((entry or {}).get("months") or 0)
    own = match in ("direct", "alternative")
    meets_evidence = (
        own
        and level is not None
        and _RANK.get(level, len(LEVELS)) <= _RANK[_ENOUGH.get(criterion.min_evidence, "mentioned")]
    )
    meets_years = criterion.min_years is None or months >= round(criterion.min_years * 12)
    if own:
        status = "match" if meets_evidence and meets_years else "partial"
    elif match == "related":
        status = "partial"
    else:
        status = "unknown" if criterion.kind == "soft" else "no_match"
    return {
        "key": fold(criterion.name),
        "name": criterion.name,
        "importance": criterion.importance,
        "kind": criterion.kind,
        "mandatory": criterion.mandatory,
        "weight": criterion.weight,
        "min_evidence": criterion.min_evidence,
        "min_years": criterion.min_years,
        "match": match,
        "via": None if entry is None else str(entry.get("name")),
        "relation": relation,
        "level": level,
        "months": months if own else 0,
        "last_used": (entry or {}).get("last_used") if own else None,
        "meets_evidence": meets_evidence,
        "meets_years": own and meets_years,
        "positions": sorted(
            {
                int(o["index"])
                for o in occurrences
                if own and o.get("level") == "professional" and o.get("source") == "positions"
            }
        ),
        "evidence": occurrences[:_EVIDENCE_SHOWN],
        "status": status,
        "source": "rules",
        "verdict": None,
    }


def match_skills(
    criteria: Sequence[SkillCriterion],
    index: Sequence[Mapping[str, Any]],
    relations: Relations,
) -> list[dict[str, Any]]:
    """Each of the job's skills once, matched against the resume's evidence index."""
    entries = [entry for entry in index if isinstance(entry, Mapping)]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for criterion in criteria:
        if fold(criterion.name) in seen:
            continue
        seen.add(fold(criterion.name))
        entry = find(entries, criterion.name, criterion.skill_id)
        match = "direct" if entry is not None else "none"
        if entry is None:
            for name in criterion.alternatives:
                if (entry := find(entries, name)) is not None:
                    match = "alternative"
                    break
        relation = None
        if entry is None:
            entry, relation = _related(entries, criterion.name, relations)
            match = "related" if entry is not None else "none"
        out.append(_record(criterion, match, entry, relation))
    return out


def needs_judgement(record: Mapping[str, Any]) -> bool:
    """Whether rules couldn't settle the skill: related, missing, or soft."""
    return record.get("match") in ("related", "none")


# Experience relevance

_SENIORITY_RANK = {
    "intern": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "lead": 4,
    "manager": 4,
    "principal": 5,
    "executive": 6,
}
_TITLE_LEVELS = tuple(
    (re.compile(rf"\b(?:{pattern})\b"), level)
    for pattern, level in (
        (r"chief|cto|ceo|cio|vp|vice president|director", "executive"),
        (r"principal|distinguished|architect|fellow", "principal"),
        (r"manager|head of", "manager"),
        (r"lead|staff", "lead"),
        (r"senior|sr", "senior"),
        (r"junior|jr|associate|trainee|graduate|entry level", "junior"),
        (r"intern|internship", "intern"),
    )
)
_YEARS_LEVELS = ((24, "junior"), (60, "mid"), (120, "senior"))


def _month(value: str) -> int:
    year, month = value.split("-")
    return int(year) * 12 + int(month) - 1


def _now(intelligence: Mapping[str, Any]) -> int | None:
    try:
        as_of = date.fromisoformat(str(intelligence.get("as_of")))
    except ValueError:
        return None
    return as_of.year * 12 + as_of.month - 1


def _title_level(title: str) -> str | None:
    folded = fold(title)
    return next((level for pattern, level in _TITLE_LEVELS if pattern.search(folded)), None)


def _seniority(
    wanted: str, rows: Mapping[int, Mapping[str, Any]], titles: Mapping[int, str], total: int
) -> dict[str, Any]:
    latest = max(rows, key=lambda at: (_month(rows[at]["end"]), at), default=None)
    level = _title_level(titles.get(latest, "")) if latest is not None else None
    source = "title"
    if level is None:
        source = "years"
        level = next((name for below, name in _YEARS_LEVELS if total < below), "lead")
    difference = _SENIORITY_RANK[level] - _SENIORITY_RANK.get(wanted, _SENIORITY_RANK[level])
    alignment = "aligned" if difference == 0 else "below" if difference < 0 else "above"
    return {"job": wanted, "candidate": level, "from": source, "alignment": alignment}


def experience_relevance(
    intelligence: Mapping[str, Any],
    skills: Sequence[Mapping[str, Any]],
    verdicts: Sequence[Mapping[str, Any]],
    similarity: Mapping[int, float],
    *,
    titles: Mapping[int, str] | None = None,
    seniority: str | None,
) -> dict[str, Any]:
    """How much of the candidate's professional experience is relevant to the job, in months."""
    experience = intelligence.get("experience") or {}
    rows = {
        int(row["index"]): row
        for row in experience.get("positions") or []
        if row.get("level") == "professional"
    }
    reasons: dict[int, list[str]] = {}

    def because(at: int, reason: str) -> None:
        if at in rows and reason not in reasons.setdefault(at, []):
            reasons[at].append(reason)

    for record in skills:
        if record.get("importance") == "required" and record.get("match") in (
            "direct",
            "alternative",
        ):
            for at in record.get("positions") or []:
                because(int(at), "must-have skill")
    for verdict in verdicts:
        if verdict.get("kind") == "responsibility" and verdict.get("status") in (
            "match",
            "partial",
        ):
            for cited in verdict.get("evidence") or []:
                if cited.get("kind") == "position":
                    because(int(cited["ordinal"]), "responsibility")
    relevant = sorted(at for at in reasons if at in rows)
    covered: set[int] = set()
    for at in relevant:
        covered.update(range(_month(rows[at]["start"]), _month(rows[at]["end"]) + 1))
    last = max((_month(rows[at]["end"]) for at in relevant), default=None)
    now = _now(intelligence)
    ongoing = any(rows[at].get("ongoing") for at in relevant)
    total = int((experience.get("professional") or {}).get("estimate") or 0)
    return {
        "relevant_months": len(covered),
        "total_months": total,
        "relevant_positions": relevant,
        "reasons": {str(at): reasons[at] for at in relevant},
        "last_relevant": None if last is None else label(last),
        "months_since_relevant": None
        if last is None or now is None
        else 0
        if ongoing
        else max(0, now - last),
        "title_similarity": {str(at): round(value, 4) for at, value in sorted(similarity.items())},
        "best_title_similarity": max(similarity.values()) if similarity else None,
        "seniority": None if not seniority else _seniority(seniority, rows, titles or {}, total),
    }


# One application, end to end


async def _source(
    session: AsyncSession, application: Application, candidate: Candidate
) -> tuple[Document | None, dict[str, Any], dict[str, Any]] | None:
    """The resume to match, read as the score has always read it: the application's own when it
    was parsed, else the one the person's record was read from, else the person's record itself
    (an application made before C8-23, or by hand), with whichever document holds its passages.
    The document, the profile and its intelligence; None when nothing was ever read."""
    for document_id in (application.document_id, candidate.resume_document_id):
        if document_id is None:
            continue
        document = await session.get(Document, document_id)
        profile = resume_profile(document)
        if document is not None and profile is not None:
            return document, profile, await resume_intelligence(session, document) or {}
    record = dict(candidate.profile or {})
    if not record:
        return None
    owner_id = candidate.resume_document_id or application.document_id
    owner = await session.get(Document, owner_id) if owner_id else None
    as_of = (owner.created_at if owner is not None else candidate.updated_at).date()
    return owner, record, await build_intelligence(session, record, as_of=as_of)


async def relations_of(session: AsyncSession, skills: Sequence[JobSkill]) -> Relations:
    """The taxonomy relations (curated and ESCO) that bear on the job's skills."""
    names = sorted({fold(skill.name) for skill in skills})
    ids = sorted({skill.skill_id for skill in skills if skill.skill_id is not None})
    if not names:
        return {}
    source, target = aliased(Skill), aliased(Skill)
    rows = await session.execute(
        select(source.name, target.name, SkillRelation.kind)
        .join(source, source.id == SkillRelation.skill_id)
        .join(target, target.id == SkillRelation.related_id)
        .where(
            or_(
                target.id.in_(ids),
                func.lower(target.name).in_(names),
                and_(
                    SkillRelation.kind == "related",
                    or_(source.id.in_(ids), func.lower(source.name).in_(names)),
                ),
            )
        )
    )
    return relations_from(Relation(kind, origin, to) for origin, to, kind in rows)


@dataclass(slots=True)
class _Asked:
    """The criteria the LLM judges, the passages it is sent, and what each criterion is."""

    criteria: list[evidence.Criterion]
    sent: list[evidence.SentPassage]
    about: dict[str, tuple[str, Any]]
    retrieved: dict[str, list[dict[str, Any]]]
    ids: dict[UUID, str]


def _ask(
    job: Job,
    skills: Sequence[JobSkill],
    records: Sequence[Mapping[str, Any]],
    found: Mapping[tuple[str, int], Sequence[passages.Found]],
    stored: Sequence[DocumentPassage],
    levels: Mapping[int, str],
    blind: tuple[Mapping[str, Any], list[str]] | None,
) -> _Asked:
    rows = {row.id: row for row in stored}
    asked = _Asked([], [], {}, {}, {})

    def cite(passage_id: UUID) -> str | None:
        row = rows.get(passage_id)
        if row is None:
            return None
        if passage_id not in asked.ids:
            asked.ids[passage_id] = f"P{len(asked.ids) + 1}"
            words = blind_text(row.text, dict(blind[0]), blind[1]) if blind else row.text
            level = {"summary": "mentioned", "project": "project"}.get(row.kind) or levels.get(
                row.ordinal, "professional"
            )
            asked.sent.append(
                evidence.SentPassage(asked.ids[passage_id], row.kind, row.ordinal, level, words)
            )
        return asked.ids[passage_id]

    def add(
        kind: str,
        text: str,
        about: Any,
        proposed: Sequence[passages.Found],
        names: tuple[str, ...] = (),
        extra: Sequence[UUID] = (),
    ) -> None:
        cited = [cite(item.passage_id) for item in proposed] + [cite(item) for item in extra]
        identifier = f"C{len(asked.criteria) + 1}"
        asked.criteria.append(
            evidence.Criterion(
                identifier, kind, text, tuple(dict.fromkeys(c for c in cited if c)), names
            )
        )
        asked.about[identifier] = (kind, about)
        asked.retrieved[identifier] = [
            {"passage": asked.ids[item.passage_id], "similarity": item.similarity}
            for item in proposed
            if item.passage_id in asked.ids
        ]

    responsibilities = [
        (at, text) for at, text in enumerate(job.responsibilities or []) if text.strip()
    ]
    for at, text in responsibilities[:RESPONSIBILITIES_MAX]:
        add("responsibility", text, at, found.get(("responsibility", at), ()))
    projects = [row.id for row in stored if row.kind == "project"][:PROJECTS_MAX]
    if projects:
        add("projects", f"Projects relevant to the work of a {job.title}", None, (), extra=projects)
    domain = [*(job.domain or []), *([job.industry] if job.industry else [])]
    if domain:
        add("domain", "; ".join(domain), None, found.get(("domain", 0), ()))
    if job.seniority:
        add(
            "seniority",
            f"Works at {job.seniority} level as a {job.title}: the scope and ownership it asks",
            job.seniority,
            found.get(("title", 0), ()),
        )
    by_name = {fold(skill.name): skill for skill in skills}
    judged = [record for record in records if needs_judgement(record)][:JUDGED_SKILLS_MAX]
    for record in judged:
        skill = by_name[str(record["key"])]
        add(
            "skill",
            f"{record['name']} ({record['importance']})",
            record["key"],
            found.get(("skill", skill.position), ()),
            names=(skill.name, *(skill.alternatives or ())),
        )
    return asked


def _contradicted(record: Mapping[str, Any], sent: Sequence[evidence.SentPassage]) -> bool:
    """A skill the LLM calls absent although a passage it was sent names it."""
    return any(mentions([passage.text], str(record["name"])) for passage in sent)


async def _embedded_and_retrieved(
    db: Database,
    ai: AiServices,
    organization_id: UUID,
    job_side: tuple[Job, int, list[passages.Passage], str | None],
    resume_side: tuple[UUID, list[passages.Passage], str | None],
    k: int,
) -> tuple[dict[tuple[str, int], list[passages.Found]], list[DocumentPassage], dict[int, float]]:
    """Embeds what's missing on either side (never inside a transaction), then retrieves."""
    job, version, job_cut, job_model = job_side
    document_id, resume_cut, resume_model = resume_side
    if job_model is None:
        made = await passages.embed_job(ai, organization_id, job_cut, job.id, version)
        async with db.tenant(organization_id) as session:
            await passages.save(
                session, organization_id, job_cut, made, job_id=job.id, job_version=version
            )
            job_model = await passages.stored_model(session, job_id=job.id, job_version=version)
    if resume_model is None:
        made = await passages.embed_resume(ai, organization_id, resume_cut, document_id)
        async with db.tenant(organization_id) as session:
            await passages.replace(
                session, organization_id, resume_cut, made, document_id=document_id
            )
        resume_model = made.model
    if resume_model != job_model:
        # One side is from an older embedding model: the provider moved on. The job's passages
        # are fewer, so they go first; the resume's follow if they are still another model.
        again = await passages.embed_job(ai, organization_id, job_cut, job.id, version)
        async with db.tenant(organization_id) as session:
            await passages.replace(
                session, organization_id, job_cut, again, job_id=job.id, job_version=version
            )
        if resume_model != again.model:
            made = await passages.embed_resume(ai, organization_id, resume_cut, document_id)
            async with db.tenant(organization_id) as session:
                await passages.replace(
                    session, organization_id, resume_cut, made, document_id=document_id
                )
    async with db.tenant(organization_id) as session:
        return (
            await passages.retrieve(
                session, job_id=job.id, job_version=version, document_id=document_id, k=k
            ),
            await passages.of_document(session, document_id),
            await passages.similarities(
                session, job_id=job.id, job_version=version, document_id=document_id
            ),
        )


async def match_application(
    db: Database,
    ai: AiServices,
    organization_id: UUID,
    application_id: UUID,
    *,
    blind: bool,
    k: int = passages.TOP_K,
) -> dict[str, Any] | None:
    """The application's matching record (version `MATCHING_VERSION`): each skill, each judged
    criterion with its checked evidence, and the experience relevance. Embeds the passages that
    are missing (the AI is never called inside a transaction), retrieves, matches by rules, and
    makes one evidence call. None when there is no such application."""
    async with db.tenant(organization_id) as session:
        application = await session.get(Application, application_id)
        if application is None:
            return None
        job = await session.get_one(Job, application.job_id)
        skills = list(
            (
                await session.scalars(
                    select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
                )
            ).all()
        )
        candidate = await session.get_one(Candidate, application.candidate_id)
        source = await _source(session, application, candidate)
        if source is None:
            return _unread()
        document, profile, known = source
        relations = await relations_of(session, skills)
        names = own_names(candidate, document)
        job_model = await passages.stored_model(session, job_id=job.id, job_version=job.version)
        resume_model = (
            await passages.stored_model(session, document_id=document.id) if document else None
        )
        job_cut = passages.job_passages(job, skills)
        version = job.version
        document_id = document.id if document is not None else None

    # Passages need a document to belong to; a record held nowhere is matched by rules alone.
    resume_cut = passages.resume_passages(profile) if document_id is not None else []
    found: dict[tuple[str, int], list[passages.Found]] = {}
    stored: list[DocumentPassage] = []
    similarity: dict[int, float] = {}
    if resume_cut and document_id is not None:
        found, stored, similarity = await _embedded_and_retrieved(
            db,
            ai,
            organization_id,
            (job, version, job_cut, job_model),
            (document_id, resume_cut, resume_model),
            k,
        )

    records = match_skills([criterion_of(s) for s in skills], known.get("skills") or [], relations)
    experience = known.get("experience") or {}
    levels = {int(row["index"]): str(row["level"]) for row in experience.get("positions") or []}
    asked = _ask(job, skills, records, found, stored, levels, (profile, names) if blind else None)
    judged = await evidence.evaluate(
        ai.llm, organization_id, asked.criteria, asked.sent, application_id=application_id
    )

    criteria: list[dict[str, Any]] = []
    by_key = {str(record["key"]): record for record in records}
    for identifier, (kind, about) in asked.about.items():
        verdict = dict(judged.verdicts[identifier])
        if kind == "skill":
            record = by_key[str(about)]
            record["verdict"] = verdict
            if verdict["status"] == "no_match" and _contradicted(record, asked.sent):
                verdict["flags"] = [*verdict["flags"], "contradiction"]
                verdict["review"] = True
            if verdict["status"] != "unknown":
                record["status"], record["source"] = verdict["status"], "llm"
            continue
        criteria.append(
            {
                "id": identifier,
                "kind": kind,
                "ordinal": about if kind == "responsibility" else None,
                "text": next(c.text for c in asked.criteria if c.id == identifier),
                **verdict,
                "retrieved": asked.retrieved[identifier],
            }
        )
    titles = {
        at: str(position.get("title") or "")
        for at, position in enumerate(profile.get("positions") or [])
        if isinstance(position, Mapping)
    }
    relevance = experience_relevance(
        known, records, criteria, similarity, titles=titles, seniority=job.seniority
    )
    for item in criteria:
        level = (relevance.get("seniority") or {}).get("candidate")
        if (
            item["kind"] == "seniority"
            and item["status"] == "match"
            and level is not None
            and _SENIORITY_RANK[level] + 2 <= _SENIORITY_RANK.get(str(job.seniority), 0)
        ):
            item["flags"] = [*item["flags"], "contradiction"]
            item["review"] = True
    rows = {row.id: row for row in stored}
    return {
        "version": MATCHING_VERSION,
        "as_of": known.get("as_of"),
        "job_version": version,
        "skills": records,
        "criteria": criteria,
        "experience": relevance,
        "passages": {
            identifier: {
                "kind": rows[passage_id].kind,
                "ordinal": rows[passage_id].ordinal,
                "page": rows[passage_id].page,
                "section": rows[passage_id].section,
            }
            for passage_id, identifier in asked.ids.items()
        },
        "warnings": judged.warnings,
        "prompt_version": evidence.PROMPT_VERSION,
        "model": judged.model,
        "embedding_model": stored[0].model if stored else job_model,
        "blind": blind,
    }


def _unread() -> dict[str, Any]:
    return {
        "version": MATCHING_VERSION,
        "skills": [],
        "criteria": [],
        "experience": None,
        "passages": {},
        "warnings": [{"reason": "resume-unread"}],
        "prompt_version": evidence.PROMPT_VERSION,
        "model": "none",
        "embedding_model": None,
        "blind": None,
    }
