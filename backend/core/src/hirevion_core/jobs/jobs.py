"""Jobs (PRD §11): create, edit, open and close, with a version snapshot for every change and the
audit entries PRD §97 asks for ("Job created/changed"). Lists and reads honour the resource scope
(ADR-0014): a job belongs to its team and its recruiter."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access import UNSET, Unset
from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound, Refused
from hirevion_core.access.scope import ResourceScope, job_scope_clause
from hirevion_core.db.search import like_escape
from hirevion_core.documents.files import display_name
from hirevion_core.documents.intake import (
    DOCUMENTS_TOPIC,
    BlobStore,
    submit_jd_file,
    submit_jd_text,
)
from hirevion_core.hiring.rounds import start_with_defaults
from hirevion_core.jobs.taxonomy import resolve_skills
from hirevion_core.models import (
    Application,
    Department,
    Document,
    Interview,
    InterviewTemplate,
    Job,
    JobRequirement,
    JobSkill,
    JobVersion,
    Team,
    User,
)
from hirevion_core.models.job import (
    CRITERIA_ORIGINS,
    EDUCATION_LEVELS,
    EMPLOYMENT_TYPES,
    IF_ABSENT,
    MIN_EVIDENCE,
    ON_FAIL,
    REQUIREMENT_KINDS,
    SENIORITY_LEVELS,
    SKILL_IMPORTANCE,
    SKILL_KINDS,
    WORK_MODELS,
)
from hirevion_core.outbox import publish_event

TITLE_MAX = 200
DESCRIPTION_MAX = 50_000
ITEM_MAX = 500
ITEMS_MAX = 50
SKILLS_MAX = 100
# The job criteria profile (C8-35, ADR-0093).
REQUIREMENTS_MAX = 50
STATEMENT_MAX = 300
ALTERNATIVES_MAX = 10
TITLES_MAX = 10
NAME_MAX = 100
# What each kind of requirement's rule may say.
RULE_KEYS: dict[str, frozenset[str]] = {
    "education": frozenset({"level", "fields"}),
    "certification": frozenset({"name"}),
    "experience": frozenset(),
    "location": frozenset({"places"}),
    "work_authorization": frozenset({"country"}),
    "language": frozenset({"language", "level"}),
    "relocation": frozenset(),
    "custom": frozenset({"topic"}),
}
# A description's eligibility conditions that have no kind of their own become custom ones.
ELIGIBILITY_KINDS = {
    "work_authorization": "work_authorization",
    "location": "location",
    "relocation": "relocation",
    "language": "language",
}
# The largest amount a salary column holds (NUMERIC(14, 2)).
SALARY_MAX = Decimal("999999999999.99")
# Fields the job's embedding is computed from (see `documents.pipeline.job_profile_text`).
EMBEDDED_FIELDS = frozenset(
    {"title", "description", "responsibilities", "qualifications", "domain", "skills"}
)
# Whoever manages the people manages whose job is whose, as on the Recruiters page.
ASSIGN_JOBS = "admin.users.manage"
_CURRENCY = re.compile(r"[A-Z]{3}")

# Where a job may go from each status (PRD §11: Draft → Open → Paused → Closed → Archived).
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open"}),
    "open": frozenset({"paused", "closed"}),
    "paused": frozenset({"open", "closed"}),
    "closed": frozenset({"archived"}),
    "archived": frozenset(),
}


@dataclass(frozen=True, slots=True)
class SkillInput:
    """A skill to set. A criteria setting left `None` keeps what the job's skill of the same name
    has (an edit that sends only names and importance changes nothing else), or takes the
    default for a new skill (C8-35): technical, weight 1, not a gate, any evidence, no
    alternatives, added by a recruiter."""

    name: str
    importance: str = "required"
    min_years: Decimal | None = None
    kind: str | None = None
    weight: int | None = None
    mandatory: bool | None = None
    min_evidence: str | None = None
    alternatives: Sequence[str] | None = None
    quote: str | None = None
    origin: str | None = None


@dataclass(frozen=True, slots=True)
class RequirementInput:
    """A requirement to set (C8-35): its kind, the statement a recruiter reads, the rule checked
    (typed per kind, `RULE_KEYS`), whether it's a gate, and what happens when a resume fails it
    or says nothing about it."""

    kind: str
    statement: str
    rule: Mapping[str, Any] = field(default_factory=dict)
    mandatory: bool = False
    on_fail: str = "not_eligible"
    if_absent: str = "review"
    quote: str | None = None
    origin: str = "recruiter"


@dataclass(frozen=True, slots=True)
class JobChanges:
    """What to set; `UNSET` leaves a field as it is, `None` clears an optional one."""

    title: str | Unset = UNSET
    department_id: UUID | Unset | None = UNSET
    team_id: UUID | Unset | None = UNSET
    location: str | Unset | None = UNSET
    work_model: str | Unset | None = UNSET
    employment_type: str | Unset = UNSET
    experience_min: Decimal | Unset | None = UNSET
    experience_max: Decimal | Unset | None = UNSET
    description: str | Unset = UNSET
    responsibilities: Sequence[str] | Unset = UNSET
    qualifications: Sequence[str] | Unset = UNSET
    domain: Sequence[str] | Unset = UNSET
    salary_min: Decimal | Unset | None = UNSET
    salary_max: Decimal | Unset | None = UNSET
    salary_currency: str | Unset | None = UNSET
    recruiter_id: UUID | Unset | None = UNSET
    hiring_manager_id: UUID | Unset | None = UNSET
    interview_template_id: UUID | Unset | None = UNSET
    """PRD §11's "Interview Template": what new interviews for the job use by default."""
    alternative_titles: Sequence[str] | Unset = UNSET
    seniority: str | Unset | None = UNSET
    industry: str | Unset | None = UNSET
    skills: Sequence[SkillInput] | Unset = UNSET
    requirements: Sequence[RequirementInput] | Unset = UNSET


@dataclass(frozen=True, slots=True)
class JobFilters:
    status: str | None = None
    department_id: UUID | None = None
    recruiter_id: UUID | None = None
    query: str | None = None
    """Part of the title, or the job's number (`42` or `JOB-0042`)."""


@dataclass(frozen=True, slots=True)
class JobDetail:
    job: Job
    skills: list[JobSkill]
    department_name: str | None
    team_name: str | None
    recruiter_name: str | None
    hiring_manager_name: str | None
    latest_document: Document | None
    interview_template_name: str | None = None
    requirements: list[JobRequirement] = field(default_factory=list)


# Validation


def _text(value: str, field: str, maximum: int, *, required: bool = False) -> str:
    cleaned = value.strip()
    if required and not cleaned:
        raise Invalid(f"{field.replace('_', '-')}-required", "This is required", field=field)
    if len(cleaned) > maximum:
        raise Invalid("too-long", f"Use at most {maximum} characters", field=field)
    return cleaned


def _items(values: Sequence[str], field: str) -> list[str]:
    items = [item for item in (value.strip() for value in values) if item]
    if len(items) > ITEMS_MAX:
        raise Invalid("too-many", f"Up to {ITEMS_MAX} items", field=field)
    if any(len(item) > ITEM_MAX for item in items):
        raise Invalid("too-long", f"Each item can have up to {ITEM_MAX} characters", field=field)
    return items


def _years(value: Decimal | None, field: str) -> Decimal | None:
    """Years as the database keeps them (one decimal, rounded as it rounds)."""
    if value is None:
        return None
    if not value.is_finite() or not Decimal(0) <= value <= Decimal(60):
        raise Invalid("invalid-years", "Use 0 to 60 years", field=field)
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _amount(value: Decimal | None, field: str) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or not Decimal(0) <= value <= SALARY_MAX:
        raise Invalid("invalid-salary", "Use an amount from 0 to 999,999,999,999.99", field=field)
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _check_skills(skills: Sequence[SkillInput]) -> None:
    if len(skills) > SKILLS_MAX:
        raise Invalid("too-many", f"Up to {SKILLS_MAX} skills", field="skills")
    if any(skill.importance not in SKILL_IMPORTANCE for skill in skills):
        raise Invalid("invalid-importance", "Unknown importance", field="skills")
    for skill in skills:
        _years(skill.min_years, "skills")
        if skill.kind is not None and skill.kind not in SKILL_KINDS:
            raise Invalid("invalid-kind", "Unknown kind of skill", field="skills")
        if skill.weight is not None and not 1 <= skill.weight <= 5:
            raise Invalid("invalid-weight", "Use a weight from 1 to 5", field="skills")
        if skill.min_evidence is not None and skill.min_evidence not in MIN_EVIDENCE:
            raise Invalid("invalid-evidence", "Unknown evidence level", field="skills")
        if skill.origin is not None and skill.origin not in CRITERIA_ORIGINS:
            raise Invalid("invalid-origin", "Unknown origin", field="skills")
        if skill.alternatives is not None:
            if len(skill.alternatives) > ALTERNATIVES_MAX:
                raise Invalid(
                    "too-many", f"Up to {ALTERNATIVES_MAX} alternatives a skill", field="skills"
                )
            if any(len(name.strip()) > NAME_MAX for name in skill.alternatives):
                raise Invalid("too-long", f"Up to {NAME_MAX} characters a name", field="skills")
        if skill.quote is not None and len(skill.quote) > ITEM_MAX:
            raise Invalid("too-long", f"Up to {ITEM_MAX} characters a quote", field="skills")


def _names(values: object, field_name: str, maximum: int, length: int) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise Invalid("invalid-rule", f"{field_name} is a list of names", field="requirements")
    names = [value.strip() for value in values if value.strip()]
    if len(names) > maximum or any(len(name) > length for name in names):
        raise Invalid("invalid-rule", f"Up to {maximum} {field_name}", field="requirements")
    return names


def _word(value: object, length: int, *, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > length:
        raise Invalid("invalid-rule", "A name of the right length is needed", field="requirements")
    return value.strip()


def _rule(kind: str, rule: Mapping[str, Any]) -> dict[str, Any]:
    """The rule for `kind`, checked: only its own keys, each of the right type."""
    if not isinstance(rule, Mapping) or not set(rule) <= RULE_KEYS[kind]:
        raise Invalid("invalid-rule", f"Unknown rule for {kind}", field="requirements")
    out: dict[str, Any] = {}
    if kind == "education":
        level = rule.get("level")
        if level is not None and level not in EDUCATION_LEVELS:
            raise Invalid("invalid-rule", "Unknown education level", field="requirements")
        if "level" in rule:
            out["level"] = level
        if "fields" in rule:
            out["fields"] = _names(rule["fields"], "fields", 10, NAME_MAX)
    elif kind == "certification":
        out["name"] = _word(rule.get("name"), TITLE_MAX, required=True)
    elif kind == "location" and "places" in rule:
        out["places"] = _names(rule["places"], "places", 10, TITLE_MAX)
    elif kind == "work_authorization" and "country" in rule:
        out["country"] = _word(rule["country"], NAME_MAX)
    elif kind == "language":
        for key, length in (("language", NAME_MAX), ("level", 50)):
            if key in rule:
                out[key] = _word(rule[key], length)
    elif kind == "custom" and "topic" in rule:
        out["topic"] = _word(rule["topic"], 50)
    return out


def _check_requirements(requirements: Sequence[RequirementInput]) -> None:
    if len(requirements) > REQUIREMENTS_MAX:
        raise Invalid("too-many", f"Up to {REQUIREMENTS_MAX} requirements", field="requirements")
    experience = 0
    for requirement in requirements:
        if requirement.kind not in REQUIREMENT_KINDS:
            raise Invalid("invalid-kind", "Unknown kind of requirement", field="requirements")
        statement = requirement.statement.strip()
        if not statement:
            raise Invalid("statement-required", "Say what is required", field="requirements")
        if len(statement) > STATEMENT_MAX:
            raise Invalid(
                "too-long", f"Up to {STATEMENT_MAX} characters a statement", field="requirements"
            )
        if requirement.on_fail not in ON_FAIL or requirement.if_absent not in IF_ABSENT:
            raise Invalid("invalid-policy", "Unknown policy", field="requirements")
        if requirement.origin not in CRITERIA_ORIGINS:
            raise Invalid("invalid-origin", "Unknown origin", field="requirements")
        if requirement.quote is not None and len(requirement.quote) > ITEM_MAX:
            raise Invalid("too-long", f"Up to {ITEM_MAX} characters a quote", field="requirements")
        _rule(requirement.kind, requirement.rule)
        experience += requirement.kind == "experience"
    if experience > 1:
        raise Invalid(
            "duplicate-requirement",
            "A job has one experience requirement; its years are the job's minimum",
            field="requirements",
        )


def _titles(values: Sequence[str]) -> list[str]:
    titles: list[str] = []
    for value in values:
        title = _text(value, "alternative_titles", TITLE_MAX)
        if title and title.lower() not in {t.lower() for t in titles}:
            titles.append(title)
    if len(titles) > TITLES_MAX:
        raise Invalid("too-many", f"Up to {TITLES_MAX} titles", field="alternative_titles")
    return titles


async def _member(
    session: AsyncSession, user_id: UUID | None, field: str, current: UUID | None = None
) -> UUID | None:
    """The person, who must be someone in the organisation who can still sign in. Only a new
    choice is checked: a job keeps a recruiter who was disabled since."""
    if user_id is None:
        return None
    if user_id == current:
        return user_id
    user = await session.get(User, user_id)
    if user is None or user.status == "disabled":
        raise Invalid("invalid-user", "Choose someone in this organisation", field=field)
    return user.id


async def _live[T: (Department, Team)](
    session: AsyncSession,
    model: type[T],
    row_id: UUID | None,
    field: str,
    current: UUID | None = None,
) -> UUID | None:
    """The department or team, which must not be archived (unless the job already has it)."""
    if row_id is None or row_id == current:
        return row_id
    row = await session.get(model, row_id)
    if row is None or row.archived_at is not None:
        raise Invalid("invalid-reference", "Choose a current one", field=field)
    return row.id


async def move_interviews(
    session: AsyncSession, job_ids: Sequence[UUID], previous: UUID, to: UUID
) -> None:
    """Gives the interviews on these jobs to the jobs' new recruiter (ADR-0172). An interview
    keeps a copy of its recruiter, who is told about it; one that names somebody else was given
    to them on purpose and stays."""
    await session.execute(
        update(Interview)
        .where(Interview.job_id.in_(job_ids), Interview.recruiter_id == previous)
        .values(recruiter_id=to)
        .execution_options(synchronize_session=False)
    )


def _check_may_assign(actor: Actor, job: Job, changes: JobChanges) -> None:
    """Whose job it is decides who sees it and its candidates, so only an admin gives it to
    somebody else, or to nobody (the owner, 2026-12-31; ADR-0172). A form that sends the
    recruiter back unchanged is fine."""
    given = changes.recruiter_id
    if isinstance(given, Unset) or given == job.recruiter_id:
        return
    if ASSIGN_JOBS not in actor.permissions:
        raise Refused("recruiter-admin-only", "Only an admin can change a job's recruiter")


async def _apply(session: AsyncSession, actor: Actor, job: Job, changes: JobChanges) -> list[str]:
    """Checks `changes`, writes them to `job` and returns the names of the fields that changed
    (`skills` included). The job's interviews follow a new recruiter."""
    _check_may_assign(actor, job, changes)
    if not isinstance(changes.skills, Unset):
        _check_skills(changes.skills)  # before anything is written to the job
    if not isinstance(changes.requirements, Unset):
        _check_requirements(changes.requirements)
    values: dict[str, Any] = {}
    if not isinstance(changes.alternative_titles, Unset):
        values["alternative_titles"] = _titles(changes.alternative_titles)
    if not isinstance(changes.seniority, Unset):
        if changes.seniority is not None and changes.seniority not in SENIORITY_LEVELS:
            raise Invalid("invalid-seniority", "Unknown seniority", field="seniority")
        values["seniority"] = changes.seniority
    if not isinstance(changes.industry, Unset):
        values["industry"] = _text(changes.industry or "", "industry", TITLE_MAX) or None
    if not isinstance(changes.title, Unset):
        values["title"] = _text(changes.title, "title", TITLE_MAX, required=True)
    if not isinstance(changes.description, Unset):
        values["description"] = _text(changes.description, "description", DESCRIPTION_MAX)
    if not isinstance(changes.location, Unset):
        values["location"] = _text(changes.location or "", "location", TITLE_MAX) or None
    if not isinstance(changes.work_model, Unset):
        if changes.work_model is not None and changes.work_model not in WORK_MODELS:
            raise Invalid("invalid-work-model", "Unknown work model", field="work_model")
        values["work_model"] = changes.work_model
    if not isinstance(changes.employment_type, Unset):
        if changes.employment_type not in EMPLOYMENT_TYPES:
            raise Invalid(
                "invalid-employment-type", "Unknown employment type", field="employment_type"
            )
        values["employment_type"] = changes.employment_type
    for name in ("responsibilities", "qualifications", "domain"):
        given = getattr(changes, name)
        if not isinstance(given, Unset):
            values[name] = _items(given, name)
    for name in ("experience_min", "experience_max"):
        given = getattr(changes, name)
        if not isinstance(given, Unset):
            values[name] = _years(given, name)
    for name in ("salary_min", "salary_max"):
        given = getattr(changes, name)
        if not isinstance(given, Unset):
            values[name] = _amount(given, name)
    if not isinstance(changes.salary_currency, Unset):
        currency = (changes.salary_currency or "").strip().upper() or None
        if currency is not None and not _CURRENCY.fullmatch(currency):
            raise Invalid(
                "invalid-currency", "Use a three-letter currency code", field="salary_currency"
            )
        values["salary_currency"] = currency
    if not isinstance(changes.department_id, Unset):
        values["department_id"] = await _live(
            session, Department, changes.department_id, "department_id", job.department_id
        )
    if not isinstance(changes.team_id, Unset):
        values["team_id"] = await _live(session, Team, changes.team_id, "team_id", job.team_id)
    for name in ("recruiter_id", "hiring_manager_id"):
        given = getattr(changes, name)
        if not isinstance(given, Unset):
            values[name] = await _member(session, given, name, getattr(job, name))
    if not isinstance(changes.interview_template_id, Unset):
        template_id = changes.interview_template_id
        # Only a new choice must be active: a job keeps a default that was archived since.
        if template_id is not None and template_id != job.interview_template_id:
            template = await session.get(InterviewTemplate, template_id)
            if template is None or template.status != "active":
                raise Invalid(
                    "invalid-template",
                    "Choose an active interview template",
                    field="interview_template_id",
                )
        values["interview_template_id"] = template_id

    def effective(name: str) -> Any:
        return values.get(name, getattr(job, name))

    low, high = effective("experience_min"), effective("experience_max")
    if low is not None and high is not None and low > high:
        raise Invalid("invalid-range", "The maximum is below the minimum", field="experience_max")
    low, high = effective("salary_min"), effective("salary_max")
    if low is not None and high is not None and low > high:
        raise Invalid("invalid-range", "The maximum is below the minimum", field="salary_max")

    changed = sorted(name for name, value in values.items() if getattr(job, name) != value)
    previous = job.recruiter_id
    for name in changed:
        setattr(job, name, values[name])
    # A job left without a recruiter keeps its interviews with the old one: somebody must be told.
    if "recruiter_id" in changed and previous is not None and job.recruiter_id is not None:
        await move_interviews(session, [job.id], previous, job.recruiter_id)
    if not isinstance(changes.skills, Unset) and await _replace_skills(
        session, job, changes.skills
    ):
        changed = sorted([*changed, "skills"])
    if not isinstance(changes.requirements, Unset) and await _replace_requirements(
        session, job, changes.requirements
    ):
        changed = sorted([*changed, "requirements"])
    return changed


def _skill_key(row: JobSkill) -> tuple[Any, ...]:
    return (
        row.name,
        row.importance,
        row.min_years,
        row.kind,
        row.weight,
        row.mandatory,
        row.min_evidence,
        list(row.alternatives),
        row.quote,
        row.origin,
    )


async def _replace_skills(session: AsyncSession, job: Job, skills: Sequence[SkillInput]) -> bool:
    _check_skills(skills)
    existing = await _skills(session, job.id)
    before = {row.name.lower(): row for row in existing}
    rows: list[JobSkill] = []
    seen: set[str] = set()
    resolved = await resolve_skills(session, [skill.name for skill in skills])
    wanted = [name for skill in skills for name in skill.alternatives or ()]
    spelled = {
        name.strip().lower(): found.name
        for name, found in zip(wanted, await resolve_skills(session, wanted), strict=True)
        if found is not None
    }
    for given, skill in zip(skills, resolved, strict=True):
        # A skill named twice keeps the first mention's importance.
        if skill is None or skill.name.lower() in seen:
            continue
        seen.add(skill.name.lower())
        old = before.get(skill.name.lower())

        def kept(value: Any, name: str, default: Any, old: JobSkill | None = old) -> Any:
            return value if value is not None else getattr(old, name) if old else default

        if given.alternatives is None:
            alternatives = list(old.alternatives) if old else []
        else:
            alternatives = []
            for name in given.alternatives:
                spelling = spelled.get(name.strip().lower(), name.strip())
                taken = {skill.name.lower(), *(a.lower() for a in alternatives)}
                if spelling and spelling.lower() not in taken:
                    alternatives.append(spelling)
        quote = given.quote.strip()[:ITEM_MAX] or None if given.quote is not None else None
        rows.append(
            JobSkill(
                organization_id=job.organization_id,
                job_id=job.id,
                position=len(rows),
                name=skill.name,
                skill_id=skill.skill_id,
                importance=given.importance,
                min_years=_years(given.min_years, "skills"),
                kind=kept(given.kind, "kind", "technical"),
                weight=kept(given.weight, "weight", 1),
                mandatory=kept(given.mandatory, "mandatory", False),
                min_evidence=kept(given.min_evidence, "min_evidence", "any"),
                alternatives=alternatives,
                quote=kept(quote, "quote", None),
                origin=kept(given.origin, "origin", "recruiter"),
            )
        )
    if [_skill_key(row) for row in existing] == [_skill_key(row) for row in rows]:
        return False
    await session.execute(delete(JobSkill).where(JobSkill.job_id == job.id))
    session.add_all(rows)
    await session.flush()
    return True


def _requirement_key(row: JobRequirement) -> tuple[Any, ...]:
    return (
        row.kind,
        row.statement,
        row.rule,
        row.mandatory,
        row.on_fail,
        row.if_absent,
        row.quote,
        row.origin,
    )


async def _replace_requirements(
    session: AsyncSession, job: Job, requirements: Sequence[RequirementInput]
) -> bool:
    _check_requirements(requirements)
    rows = [
        JobRequirement(
            organization_id=job.organization_id,
            job_id=job.id,
            position=position,
            kind=given.kind,
            statement=given.statement.strip(),
            rule=_rule(given.kind, given.rule),
            mandatory=given.mandatory,
            on_fail=given.on_fail,
            if_absent=given.if_absent,
            quote=(given.quote or "").strip()[:ITEM_MAX] or None,
            origin=given.origin,
        )
        for position, given in enumerate(requirements)
    ]
    existing = await _requirements(session, job.id)
    if [_requirement_key(row) for row in existing] == [_requirement_key(row) for row in rows]:
        return False
    await session.execute(delete(JobRequirement).where(JobRequirement.job_id == job.id))
    session.add_all(rows)
    await session.flush()
    return True


async def _requirements(session: AsyncSession, job_id: UUID) -> list[JobRequirement]:
    rows = await session.scalars(
        select(JobRequirement)
        .where(JobRequirement.job_id == job_id)
        .order_by(JobRequirement.position)
    )
    return list(rows.all())


async def _skills(session: AsyncSession, job_id: UUID) -> list[JobSkill]:
    rows = await session.scalars(
        select(JobSkill).where(JobSkill.job_id == job_id).order_by(JobSkill.position)
    )
    return list(rows.all())


# Versions


def _json(value: Any) -> Any:
    if isinstance(value, Decimal | UUID):
        return str(value)
    if isinstance(value, list):
        return [_json(item) for item in value]
    return value


_SNAPSHOT_FIELDS = (
    *(f.name for f in fields(JobChanges) if f.name not in ("skills", "requirements")),
    "status",
    "number",
    "jd_document_id",
)


async def _snapshot(session: AsyncSession, job: Job, reason: str, actor: Actor) -> None:
    skills = await _skills(session, job.id)
    snapshot = {name: _json(getattr(job, name)) for name in _SNAPSHOT_FIELDS}
    snapshot["skills"] = [
        {
            "name": skill.name,
            "skill_id": _json(skill.skill_id),
            "importance": skill.importance,
            "min_years": _json(skill.min_years),
            "kind": skill.kind,
            "weight": skill.weight,
            "mandatory": skill.mandatory,
            "min_evidence": skill.min_evidence,
            "alternatives": list(skill.alternatives),
            "quote": skill.quote,
            "origin": skill.origin,
        }
        for skill in skills
    ]
    # The criteria an application is scored on are the ones of the version its result names.
    snapshot["requirements"] = [
        {
            "kind": requirement.kind,
            "statement": requirement.statement,
            "rule": requirement.rule,
            "mandatory": requirement.mandatory,
            "on_fail": requirement.on_fail,
            "if_absent": requirement.if_absent,
            "quote": requirement.quote,
            "origin": requirement.origin,
        }
        for requirement in await _requirements(session, job.id)
    ]
    session.add(
        JobVersion(
            organization_id=job.organization_id,
            job_id=job.id,
            version=job.version,
            snapshot=snapshot,
            reason=reason,
            created_by=actor.user_id,
        )
    )
    await session.flush()


def versions_statement(job_id: UUID) -> Select[JobVersion]:
    """A job's history; the caller orders and pages it."""
    return select(JobVersion).where(JobVersion.job_id == job_id)


async def list_versions(session: AsyncSession, job_id: UUID) -> list[JobVersion]:
    rows = await session.scalars(versions_statement(job_id).order_by(JobVersion.version))
    return list(rows.all())


async def bump(session: AsyncSession, actor: Actor, job: Job, reason: str) -> None:
    """Records a change to `job`: the next version and its snapshot."""
    job.version += 1
    await session.flush()
    await _snapshot(session, job, reason, actor)


# Jobs


async def create_job(
    session: AsyncSession, actor: Actor, changes: JobChanges, *, reason: str = "created"
) -> Job:
    """A draft job owned by its creator. `reason` names the first version and the audit entry
    (`job.created`, or `job.imported` for a job made from an uploaded file)."""
    if isinstance(changes.title, Unset):
        raise Invalid("title-required", "This is required", field="title")
    for _ in range(5):
        number = int(await session.scalar(select(func.coalesce(func.max(Job.number), 0))) or 0) + 1
        job = Job(
            organization_id=actor.organization_id,
            number=number,
            title="",
            responsibilities=[],
            qualifications=[],
            domain=[],
            status="draft",
            version=1,
            created_by=actor.user_id,
            # The creator is the recruiter unless someone else is named.
            recruiter_id=actor.user_id,
        )
        try:
            async with session.begin_nested():
                session.add(job)
                await session.flush()
        except IntegrityError as error:
            if "uq_jobs_organization_id_number" in str(error.orig):
                continue
            raise
        break
    else:
        raise Conflict("busy", "Too many jobs created at once; try again")
    changed = await _apply(session, actor, job, changes)
    await session.flush()
    await _snapshot(session, job, reason, actor)
    await record(
        session,
        actor,
        "job.imported" if reason == "imported" else "job.created",
        "job",
        job.id,
        details={"number": job.number, "title": job.title},
    )
    await start_with_defaults(session, actor, job.id)
    await _ask_for_embedding(session, job, changed)
    return job


UNTITLED = "Untitled job"


def title_from_filename(filename: str) -> str:
    """A job's first title, from the name of the file it was made from: `Senior Python
    Engineer.docx` becomes "Senior Python Engineer". The description fills in the real title
    once it is read."""
    name = display_name(filename) or ""
    stem = name.rsplit(".", 1)[0] if "." in name.strip(".") else name
    return " ".join(stem.replace("_", " ").split())[:TITLE_MAX] or UNTITLED


# A pasted description's first line is the job's title until it is read: a heading, mostly.
PASTED_TITLE_MAX = 80


def title_from_text(text: str) -> str:
    """A job's first title, from pasted text: its first line that has words, cut at a word
    when it is long. The description fills in the real title once it is read."""
    line = next((" ".join(row.split()) for row in text.splitlines() if row.strip()), "")
    if len(line) > PASTED_TITLE_MAX:
        cut = line[: PASTED_TITLE_MAX + 1]
        line = cut[: cut.rfind(" ")] if " " in cut else cut[:PASTED_TITLE_MAX]
    return line.rstrip(" ,.;:-") or UNTITLED


async def import_job_text(session: AsyncSession, actor: Actor, text: str) -> tuple[Job, Document]:
    """A draft job made from a pasted description, as `import_job` makes one from a file
    (C8-31): titled from its first line, filled in once the text is read. Text that is refused
    (empty, too long) leaves no job: the caller's transaction rolls back."""
    job = await create_job(
        session, actor, JobChanges(title=title_from_text(text)), reason="imported"
    )
    document = await submit_jd_text(session, actor, job.id, text)
    return job, document


async def import_job(
    session: AsyncSession, actor: Actor, data: bytes, filename: str, blobs: BlobStore
) -> tuple[Job, Document]:
    """A draft job made from one uploaded description (C8-23): titled from the file's name, with
    the file stored as its description and queued to be read. When it has been read the job is
    filled in from it (`documents.pipeline`), unless someone has edited the job meanwhile. A
    file that is refused leaves no job: the caller's transaction rolls back."""
    job = await create_job(
        session, actor, JobChanges(title=title_from_filename(filename)), reason="imported"
    )
    document = await submit_jd_file(session, actor, job.id, data, filename, blobs)
    return job, document


def _quote_of(item: dict[str, Any]) -> str | None:
    quote = str(item.get("quote") or "").strip()
    return quote[:ITEM_MAX] or None


def _requirements_from(extraction: dict[str, Any], low: Decimal | None) -> list[RequirementInput]:
    """The description's requirements (C8-35): its minimum experience, education, certifications
    and eligibility conditions, each a gate only when the description says so in so many words
    (`documents.jd`)."""
    out: list[RequirementInput] = []
    if low is not None:
        out.append(
            RequirementInput(
                kind="experience",
                statement=f"At least {float(low):g} years of experience",
                mandatory=bool(extraction.get("experience_mandatory")),
                quote=_quote_of({"quote": extraction.get("experience_quote")}),
                origin="jd",
            )
        )
    for item in extraction.get("education") or []:
        statement = (_quote_of(item) or "A degree")[:STATEMENT_MAX]
        rule = {
            "level": item.get("level") if item.get("level") in EDUCATION_LEVELS else None,
            "fields": [
                str(f).strip()[:NAME_MAX] for f in item.get("fields") or [] if str(f).strip()
            ][:10],
        }
        out.append(
            RequirementInput(
                kind="education",
                statement=statement,
                rule=rule,
                mandatory=bool(item.get("mandatory")),
                quote=_quote_of(item),
                origin="jd",
            )
        )
    for item in extraction.get("certifications") or []:
        name = str(item.get("name") or "").strip()[:TITLE_MAX]
        if name:
            out.append(
                RequirementInput(
                    kind="certification",
                    statement=name[:STATEMENT_MAX],
                    rule={"name": name},
                    mandatory=bool(item.get("mandatory")),
                    quote=_quote_of(item),
                    origin="jd",
                )
            )
    for item in extraction.get("eligibility") or []:
        statement = str(item.get("statement") or "").strip()[:STATEMENT_MAX]
        if not statement:
            continue
        given = str(item.get("kind") or "other")
        kind = ELIGIBILITY_KINDS.get(given, "custom")
        out.append(
            RequirementInput(
                kind=kind,
                statement=statement,
                rule={"topic": given} if kind == "custom" else {},
                mandatory=bool(item.get("mandatory")),
                quote=_quote_of(item),
                origin="jd",
            )
        )
    return out[:REQUIREMENTS_MAX]


def jd_changes(extraction: dict[str, Any]) -> JobChanges:
    """What a parsed description (`Document.extraction`) says about the job, as changes to it:
    the title and the role's other titles, seniority and industry; the skills (technical ones
    required first, then soft ones; a name listed twice keeps its first importance), each with
    its quote and whether it's a gate; the requirements; the experience, where it's done, and the
    lists. What the description doesn't say is left as it is; the description itself is filled
    in by `apply_jd`."""
    skills: list[SkillInput] = []
    seen: set[str] = set()

    def add(item: dict[str, Any], importance: str, kind: str) -> None:
        name = str(item.get("name") or "").strip()
        if name and name.lower() not in seen and len(skills) < SKILLS_MAX:
            seen.add(name.lower())
            skills.append(
                SkillInput(
                    name=name,
                    importance=importance,
                    kind=kind,
                    mandatory=bool(item.get("mandatory")),
                    quote=_quote_of(item),
                    origin="jd",
                )
            )

    for key, importance in (("required_skills", "required"), ("preferred_skills", "preferred")):
        for item in extraction.get(key) or []:
            add(item, importance, "technical")
    for item in extraction.get("soft_skills") or []:
        add(item, "preferred" if item.get("importance") == "preferred" else "required", "soft")

    def years(key: str) -> Decimal | None:
        value = extraction.get(key)
        return None if value is None else Decimal(str(value))

    low, high = years("experience_min"), years("experience_max")
    if low is not None and high is not None and high < low:
        high = None

    def texts(key: str) -> Sequence[str] | Unset:
        items = [str(item.get("text") or "")[:ITEM_MAX] for item in extraction.get(key) or []]
        items = [item for item in items if item.strip()][:ITEMS_MAX]
        return items or UNSET

    def given[T](value: T | None) -> T | Unset:
        return UNSET if value is None or value == "" else value

    title = str(extraction.get("title") or "").strip()[:TITLE_MAX]
    titles = [
        str(item.get("text") or "").strip()[:TITLE_MAX]
        for item in extraction.get("alternative_titles") or []
    ]
    titles = [item for item in titles if item][:TITLES_MAX]
    industry = extraction.get("industry")
    industry_text = str(industry.get("text") or "").strip() if isinstance(industry, dict) else ""
    requirements = _requirements_from(extraction, low)
    employment = extraction.get("employment_type")
    seniority = extraction.get("seniority")
    return JobChanges(
        title=title or UNSET,
        alternative_titles=titles or UNSET,
        seniority=seniority if seniority in SENIORITY_LEVELS else UNSET,
        industry=industry_text[:TITLE_MAX] or UNSET,
        employment_type=employment if employment in EMPLOYMENT_TYPES else UNSET,
        skills=skills or UNSET,
        requirements=requirements or UNSET,
        experience_min=given(low),
        experience_max=given(high),
        location=given(extraction.get("location")),
        work_model=given(extraction.get("work_model")),
        responsibilities=texts("responsibilities"),
        qualifications=texts("qualifications"),
        domain=texts("domain"),
    )


# What a reviewed description fills in when the review form leaves it out (C8-35).
_FROM_DESCRIPTION = (
    "requirements",
    "alternative_titles",
    "seniority",
    "industry",
    "employment_type",
)


def _with_description(changes: JobChanges, found: JobChanges) -> JobChanges:
    """The reviewed changes, with what the review form doesn't carry taken from the description
    itself: its requirements and the role's fields, each skill's quote and whether it's a gate,
    and its soft skills. A technical skill the recruiter took out stays out."""
    updates: dict[str, Any] = {
        name: getattr(found, name)
        for name in _FROM_DESCRIPTION
        if isinstance(getattr(changes, name), Unset) and not isinstance(getattr(found, name), Unset)
    }
    if not isinstance(changes.skills, Unset) and not isinstance(found.skills, Unset):
        extracted = {skill.name.lower(): skill for skill in found.skills}
        merged: list[SkillInput] = []
        for skill in changes.skills:
            source = extracted.get(skill.name.strip().lower())
            if source is not None:
                skill = replace(
                    skill,
                    kind=skill.kind or source.kind,
                    mandatory=skill.mandatory if skill.mandatory is not None else source.mandatory,
                    quote=skill.quote or source.quote,
                    origin=skill.origin or source.origin,
                )
            merged.append(skill)
        named = {skill.name.strip().lower() for skill in merged}
        merged += [s for s in found.skills if s.kind == "soft" and s.name.lower() not in named]
        updates["skills"] = merged
    return replace(changes, **updates)


async def fill_imported_job(session: AsyncSession, document: Document) -> Job | None:
    """Fills in a job made from an uploaded file (`import_job`) once that file has been read,
    acting as the person who uploaded it. Only the untouched draft is filled in: once someone
    has edited the job, applied a description or opened it, or a newer description has come,
    the parsed description waits for review as any other does. Returns the job if it filled."""
    if document.kind != "jd" or document.job_id is None or document.created_by is None:
        return None
    await session.flush()  # what the caller changed survives the reload below
    job = await session.get(Job, document.job_id, with_for_update=True, populate_existing=True)
    if job is None or (job.version, job.status, job.jd_document_id) != (1, "draft", None):
        return None
    first = await session.scalar(
        select(JobVersion.reason).where(JobVersion.job_id == job.id, JobVersion.version == 1)
    )
    latest = await session.scalar(
        select(Document.id)
        .where(Document.job_id == job.id, Document.kind == "jd")
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(1)
    )
    if first != "imported" or latest != document.id:
        return None
    actor = Actor(document.created_by, document.organization_id, frozenset())
    try:
        async with session.begin_nested():
            return await apply_jd(
                session, actor, job.id, document.id, jd_changes(document.extraction or {})
            )
    except (Invalid, Conflict, NotFound):
        return None  # left for the recruiter to review, as any description is


async def _job(session: AsyncSession, job_id: UUID) -> Job:
    """The job, locked until the transaction ends: two edits at once take turns, and each
    starts from the version the other left."""
    job = await session.get(Job, job_id, with_for_update=True)
    if job is None:
        raise NotFound("job-not-found", "No such job")
    return job


async def _require_complete(
    session: AsyncSession, job: Job, touched: Sequence[str] | None = None
) -> None:
    """A job that is open (or about to be) has what screening needs: a title, a description and
    a required skill. After an edit only what the edit touched is checked, so a job that was
    already short of something can still be given a recruiter or a template."""

    def checked(name: str) -> bool:
        return touched is None or name in touched

    missing = [
        name
        for name in ("title", "description")
        if checked(name) and not getattr(job, name).strip()
    ]
    if checked("skills") and not any(
        skill.importance == "required" for skill in await _skills(session, job.id)
    ):
        missing.append("required skills")
    if missing:
        raise Invalid(
            "job-incomplete", "Add what an open job needs first", detail=", ".join(missing)
        )


async def _ask_for_embedding(session: AsyncSession, job: Job, changed: Sequence[str]) -> None:
    """Queues the job's embedding again when something it is computed from changed."""
    if EMBEDDED_FIELDS.intersection(changed):
        await publish_event(
            session,
            job.organization_id,
            DOCUMENTS_TOPIC,
            {"action": "embed-job", "job_id": str(job.id), "lane": f"{job.id}:job"},
            key=str(job.id),
        )


async def update_job(session: AsyncSession, actor: Actor, job_id: UUID, changes: JobChanges) -> Job:
    job = await _job(session, job_id)
    previous = job.recruiter_id
    changed = await _apply(session, actor, job, changes)
    if changed:
        if job.status == "open":
            await _require_complete(session, job, changed)
        await bump(session, actor, job, "edited")
        details: dict[str, Any] = {"fields": changed}
        if "recruiter_id" in changed and previous is not None:
            details["reassigned_from"] = str(previous)
        await record(session, actor, "job.updated", "job", job.id, details=details)
        await _ask_for_embedding(session, job, changed)
    return job


async def update_criteria(
    session: AsyncSession, actor: Actor, job_id: UUID, changes: JobChanges
) -> Job:
    """Replaces the job's matching criteria (C8-35, ADR-0093): its skills with their settings,
    its requirements, and the role's other titles, seniority and industry. A change writes a
    version (`criteria`), so a result keeps naming the criteria it was scored on."""
    job = await _job(session, job_id)
    changed = await _apply(session, actor, job, changes)
    if changed:
        if job.status == "open":
            await _require_complete(session, job, changed)
        await bump(session, actor, job, "criteria")
        await record(
            session, actor, "job.criteria.updated", "job", job.id, details={"fields": changed}
        )
        await _ask_for_embedding(session, job, changed)
    return job


async def set_status(session: AsyncSession, actor: Actor, job_id: UUID, status: str) -> Job:
    job = await _job(session, job_id)
    if status not in TRANSITIONS.get(job.status, frozenset()):
        raise Conflict(
            "invalid-transition",
            "A job can't go there from its current status",
            detail=f"{job.status} → {status}",
        )
    if status == "open":
        await _require_complete(session, job)
    previous, job.status = job.status, status
    await bump(session, actor, job, "status")
    await record(
        session,
        actor,
        "job.status_changed",
        "job",
        job.id,
        details={"from": previous, "to": status},
    )
    return job


async def apply_jd(
    session: AsyncSession, actor: Actor, job_id: UUID, document_id: UUID, changes: JobChanges
) -> Job:
    """Writes the recruiter's reviewed version of a parsed description into the job (PRD §12),
    then asks the documents consumer to re-embed the job."""
    job = await _job(session, job_id)
    document = await session.get(Document, document_id)
    if document is None or document.job_id != job.id or document.kind != "jd":
        raise NotFound("document-not-found", "No such document")
    if document.status != "parsed":
        raise Conflict("not-parsed", "The description hasn't been read yet")
    if isinstance(changes.description, Unset) and not job.description.strip() and document.text:
        changes = replace(changes, description=document.text[:DESCRIPTION_MAX])
    changes = _with_description(changes, jd_changes(document.extraction or {}))
    already_applied = job.jd_document_id == document.id
    changed = await _apply(session, actor, job, changes)
    if already_applied and not changed:
        return job  # the same description with nothing new: no version, no second embedding
    job.jd_document_id = document.id
    if job.status == "open":
        await _require_complete(session, job, changed)
    await bump(session, actor, job, "jd-applied")
    await record(
        session,
        actor,
        "job.jd_applied",
        "job",
        job.id,
        details={"document_id": str(document.id), "fields": changed},
    )
    await publish_event(
        session,
        job.organization_id,
        DOCUMENTS_TOPIC,
        {"action": "embed-job", "job_id": str(job.id), "lane": f"{job.id}:job"},
        key=str(job.id),
    )
    return job


# Interviews that have been held, whether or not their evaluation is ready yet.
HELD_INTERVIEWS = ("completed", "evaluating", "evaluated")


@dataclass(frozen=True, slots=True)
class JobCounts:
    """Where a job stands (C8-23, C8-24): resumes uploaded, applications ranked, interviews not
    cancelled, interviews held, people selected, and how far its latest description has got."""

    resumes: int = 0
    ranked: int = 0
    interviews: int = 0
    completed: int = 0
    selected: int = 0
    description_status: str | None = None


async def job_counts(session: AsyncSession, job_ids: Sequence[UUID]) -> dict[UUID, JobCounts]:
    """`JobCounts` for each of `job_ids`, six queries for the lot."""
    if not job_ids:
        return {}

    async def grouped(column: Any, *where: ColumnElement[bool]) -> dict[UUID, int]:
        rows = await session.execute(
            select(column, func.count()).where(column.in_(job_ids), *where).group_by(column)
        )
        return {row[0]: row[1] for row in rows}

    resumes = await grouped(Document.job_id, Document.kind == "resume")
    ranked = await grouped(Application.job_id, Application.screening_result_id.is_not(None))
    interviews = await grouped(Interview.job_id, Interview.status != "cancelled")
    completed = await grouped(Interview.job_id, Interview.status.in_(HELD_INTERVIEWS))
    selected = await grouped(Application.job_id, Application.hiring_status == "selected")
    latest = await session.execute(
        select(Document.job_id, Document.status)
        .where(Document.job_id.in_(job_ids), Document.kind == "jd")
        .distinct(Document.job_id)
        .order_by(Document.job_id, Document.created_at.desc(), Document.id.desc())
    )
    descriptions = {row[0]: row[1] for row in latest}
    return {
        job_id: JobCounts(
            resumes=resumes.get(job_id, 0),
            ranked=ranked.get(job_id, 0),
            interviews=interviews.get(job_id, 0),
            completed=completed.get(job_id, 0),
            selected=selected.get(job_id, 0),
            description_status=descriptions.get(job_id),
        )
        for job_id in job_ids
    }


def jobs_statement(scope: ResourceScope, filters: JobFilters) -> Select[Job]:
    """The jobs `scope` reaches that match `filters`; the caller orders and pages it."""
    statement = select(Job).where(job_scope_clause(scope))
    if filters.status is not None:
        statement = statement.where(Job.status == filters.status)
    if filters.department_id is not None:
        statement = statement.where(Job.department_id == filters.department_id)
    if filters.recruiter_id is not None:
        statement = statement.where(Job.recruiter_id == filters.recruiter_id)
    if filters.query and filters.query.strip():
        query = filters.query.strip()
        escaped = like_escape(query)
        conditions: list[ColumnElement[bool]] = [Job.title.ilike(f"%{escaped}%", escape="\\")]
        number = re.fullmatch(r"(?:JOB-)?0*(\d{1,9})", query, re.IGNORECASE)
        if number:
            conditions.append(Job.number == int(number.group(1)))
        statement = statement.where(or_(*conditions))
    return statement


async def require_in_scope(session: AsyncSession, job_id: UUID, scope: ResourceScope) -> Job:
    """The job, if `scope` reaches it (otherwise it doesn't exist for this reader). Routes that
    only need to know the job is theirs use this: one query, not the job's whole detail."""
    job = await session.scalar(jobs_statement(scope, JobFilters()).where(Job.id == job_id))
    if job is None:
        raise NotFound("job-not-found", "No such job")
    return job


async def get_job(session: AsyncSession, job_id: UUID, scope: ResourceScope) -> JobDetail:
    """The job, with its skills, names and latest description, if `scope` reaches it."""
    job = await require_in_scope(session, job_id, scope)

    async def name_of(
        model: type[Department | Team | User | InterviewTemplate], row_id: UUID | None
    ) -> str | None:
        if row_id is None:
            return None
        name = await session.scalar(select(model.name).where(model.id == row_id))
        return str(name) if name is not None else None

    latest = await session.scalar(
        select(Document)
        .where(Document.job_id == job.id, Document.kind == "jd")
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    return JobDetail(
        job=job,
        skills=await _skills(session, job.id),
        requirements=await _requirements(session, job.id),
        department_name=await name_of(Department, job.department_id),
        team_name=await name_of(Team, job.team_id),
        recruiter_name=await name_of(User, job.recruiter_id),
        hiring_manager_name=await name_of(User, job.hiring_manager_id),
        latest_document=latest,
        interview_template_name=await name_of(InterviewTemplate, job.interview_template_id),
    )
