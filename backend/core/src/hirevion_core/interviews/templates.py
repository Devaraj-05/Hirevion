"""Interview templates (PRD §21) with immutable versions (PRD §80): an edit writes the next
version, carrying over what didn't change, so an interview that pinned a version keeps it.
New templates start from the organisation's interview defaults. The skill matrix (master plan
§6.8 SkillMatrixBuilder) previews how a template's questions split across skills and
difficulties, and where the library is short.

The defaults also hold the organisation's rules for every interview (C9, ADR-0108): the coding
languages it allows, how much coding counts when a template doesn't say, and whether a recruiter
approves the questions before the invitation goes out."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, fields
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core import interview_languages
from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.coding.languages import names, supported
from hirevion_core.db.search import like_escape
from hirevion_core.interview_session.choices import DEFAULT_OPTIONAL, REFUSABLE_RECORDINGS
from hirevion_core.interviews import browser
from hirevion_core.interviews.language import UNKNOWN_LANGUAGE
from hirevion_core.interviews.questions import LANGUAGE_CHOICE, require_usable
from hirevion_core.jobs.taxonomy import resolve_skills
from hirevion_core.models import (
    InterviewTemplate,
    InterviewTemplateVersion,
    OrganizationSettings,
    Question,
    QuestionVersion,
)
from hirevion_core.models.coding import (
    CODING_LANGUAGES,
    CODING_WEIGHT_DEFAULT,
    CODING_WEIGHT_MAX,
)
from hirevion_core.models.interview_config import (
    DIFFICULTIES,
    PROCTORING_LEVELS,
    QUESTION_TYPES,
    THIRD_EYE_MODES,
)

# PRD §44's evaluation dimensions.
RUBRIC_DIMENSIONS = (
    "relevance",
    "correctness",
    "completeness",
    "technical_depth",
    "reasoning",
    "clarity",
    "communication",
    "evidence",
)
BUILT_IN_DEFAULTS: dict[str, Any] = {
    "duration_minutes": 45,
    "question_count": 10,
    "difficulty": {"easy": 20, "medium": 50, "hard": 30},
    "question_types": [
        "technical",
        "conceptual",
        "scenario",
        "problem_solving",
        "resume_based",
        "project_based",
    ],
    "use_resume": True,
    "use_jd": True,
    "adaptive_follow_ups": True,
    "coding": {"enabled": False, "languages": ["python"], "minutes": 20},
    "proctoring_level": "standard",
    "third_eye": "optional",
    "language": interview_languages.DEFAULT,
    "language_choice": False,
    "recording": {
        "screen": True,
        "camera": True,
        "audio": True,
        "optional": list(DEFAULT_OPTIONAL),
    },
    "rubric": [
        {"dimension": dimension, "weight": 13 if index < 4 else 12}
        for index, dimension in enumerate(RUBRIC_DIMENSIONS)
    ],
}
DEFAULT_KEYS = tuple(BUILT_IN_DEFAULTS)
ORGANISATION_KEYS = ("allowed_coding_languages", "plan_approval")
"""Rules of the organisation's, saved with the defaults but never copied into a template."""
# What each proctoring level turns on (SP-14 and SP-22 make these editable policies).
PROCTORING_PRESETS: dict[str, list[str]] = {
    "off": [],
    "basic": ["face", "focus"],
    "standard": ["face", "focus", "gaze", "phone", "processes", "displays"],
    "strict": ["face", "focus", "gaze", "phone", "processes", "displays", "audio", "third_eye"],
}


@dataclass(frozen=True, slots=True)
class TemplateFields:
    """What to set; None keeps the current value (or, for a new template, the default)."""

    name: str | None = None
    description: str | None = None
    duration_minutes: int | None = None
    question_count: int | None = None
    skills: Sequence[dict[str, Any]] | None = None
    difficulty: dict[str, int] | None = None
    question_types: Sequence[str] | None = None
    use_resume: bool | None = None
    use_jd: bool | None = None
    adaptive_follow_ups: bool | None = None
    coding: dict[str, Any] | None = None
    proctoring_level: str | None = None
    third_eye: str | None = None
    language: str | None = None
    language_choice: bool | None = None
    recording: dict[str, Any] | None = None
    rubric: Sequence[dict[str, Any]] | None = None
    questions: Sequence[tuple[UUID, int]] | None = None


@dataclass(frozen=True, slots=True)
class TemplateDetail:
    template: InterviewTemplate
    version: InterviewTemplateVersion


@dataclass(frozen=True, slots=True)
class MatrixRow:
    skill: str
    weight: int
    questions: int
    by_difficulty: dict[str, int]
    available: dict[str, int]
    gaps: dict[str, int] = field(default_factory=dict)


def allocate(total: int, shares: Sequence[int]) -> list[int]:
    """`total` split in proportion to `shares` (largest remainder; ties to the earlier)."""
    whole = sum(shares)
    if whole == 0 or total == 0:
        return [0 for _ in shares]
    exact = [total * share / whole for share in shares]
    counts = [math.floor(value) for value in exact]
    order = sorted(range(len(shares)), key=lambda i: (-(exact[i] - counts[i]), i))
    for index in order[: total - sum(counts)]:
        counts[index] += 1
    return counts


def _int(value: Any, low: int, high: int, code: str, message: str, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Invalid(code, message, field=where)
    return value


def _weight(value: Any) -> dict[str, int]:
    """How much the coding question counts (Q77), when it is set: left out, a template follows
    the organisation's default, whatever that becomes."""
    if value is None:
        return {}
    message = f"Coding can count for 0 to {CODING_WEIGHT_MAX} percent"
    return {"weight": _int(value, 0, CODING_WEIGHT_MAX, "invalid-coding-weight", message, "coding")}


def _check_settings(values: dict[str, Any]) -> dict[str, Any]:
    """The settings every template version (and the defaults) must satisfy."""
    duration = _int(
        values["duration_minutes"],
        15,
        180,
        "invalid-duration",
        "Use 15 to 180 minutes",
        "duration_minutes",
    )
    count = _int(
        values["question_count"],
        1,
        50,
        "invalid-count",
        "Use 1 to 50 questions",
        "question_count",
    )
    difficulty = values["difficulty"]
    if set(difficulty) != set(DIFFICULTIES) or any(
        not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in difficulty.values()
    ):
        raise Invalid(
            "invalid-difficulty", "Give easy, medium and hard percentages", field="difficulty"
        )
    if sum(difficulty.values()) != 100:
        raise Invalid(
            "difficulty-total", "The difficulty mix must add up to 100", field="difficulty"
        )
    types = list(dict.fromkeys(values["question_types"]))
    if not types:
        raise Invalid("types-required", "Choose at least one question type", field="question_types")
    if any(t not in QUESTION_TYPES for t in types):
        raise Invalid("invalid-type", "Unknown question type", field="question_types")
    coding = values["coding"]
    languages = list(dict.fromkeys(str(lang).lower() for lang in coding.get("languages", [])))
    if any(lang not in CODING_LANGUAGES for lang in languages) or (
        coding.get("enabled") and not languages
    ):
        raise Invalid("invalid-language", LANGUAGE_CHOICE, field="coding")
    minutes = _int(
        coding.get("minutes", 20),
        5,
        90,
        "invalid-coding-minutes",
        "Use 5 to 90 minutes",
        "coding",
    )
    if coding.get("enabled") and minutes > duration:
        raise Invalid(
            "invalid-coding-minutes",
            "The coding time can't be longer than the interview",
            field="coding",
        )
    if values["proctoring_level"] not in PROCTORING_LEVELS:
        raise Invalid("invalid-proctoring", "Choose a proctoring level", field="proctoring_level")
    if values["third_eye"] not in THIRD_EYE_MODES:
        raise Invalid("invalid-third-eye", "Choose off, optional or required", field="third_eye")
    if values["language"] not in interview_languages.CODES:
        raise Invalid("unknown-interview-language", UNKNOWN_LANGUAGE, field="language")
    recording: dict[str, Any] = {
        key: bool(values["recording"].get(key, True)) for key in REFUSABLE_RECORDINGS
    }
    refusable = values["recording"].get("optional", DEFAULT_OPTIONAL)
    if not set(refusable) <= set(REFUSABLE_RECORDINGS):
        raise Invalid(
            "invalid-recording", "Choose among screen, camera and audio", field="recording"
        )
    recording["optional"] = [key for key in REFUSABLE_RECORDINGS if key in refusable]
    rubric = []
    named = [item.get("dimension") for item in values["rubric"]]
    if len(set(named)) != len(named):
        raise Invalid("invalid-rubric", "Each rubric dimension can be listed once", field="rubric")
    for item in values["rubric"]:
        if item.get("dimension") not in RUBRIC_DIMENSIONS:
            raise Invalid("invalid-rubric", "Unknown rubric dimension", field="rubric")
        weight = _int(
            item.get("weight"), 0, 100, "invalid-rubric", "Use weights from 0 to 100", "rubric"
        )
        rubric.append({"dimension": item["dimension"], "weight": weight})
    if sum(item["weight"] for item in rubric) != 100:
        raise Invalid("rubric-total", "The rubric's weights must add up to 100", field="rubric")
    return {
        "duration_minutes": duration,
        "question_count": count,
        "difficulty": {key: difficulty[key] for key in DIFFICULTIES},
        "question_types": types,
        "use_resume": bool(values["use_resume"]),
        "use_jd": bool(values["use_jd"]),
        "adaptive_follow_ups": bool(values["adaptive_follow_ups"]),
        "coding": {
            "enabled": bool(coding.get("enabled")),
            "languages": languages or ["python"],
            "minutes": minutes,
            **_weight(coding.get("weight")),
        },
        "proctoring_level": values["proctoring_level"],
        "third_eye": values["third_eye"],
        "language": values["language"],
        "language_choice": bool(values["language_choice"]),
        "recording": recording,
        "rubric": rubric,
    }


async def _skills(session: AsyncSession, skills: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    if not skills or len(skills) > 20:
        raise Invalid("skills-required", "Choose 1 to 20 skills", field="skills")
    names = [str(item.get("name", "")) for item in skills]
    resolved = await resolve_skills(session, names)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item, skill in zip(skills, resolved, strict=True):
        if skill is None:
            raise Invalid("skills-required", "Name each skill", field="skills")
        if skill.name.lower() in seen:
            raise Invalid("duplicate-skill", f"{skill.name} is listed twice", field="skills")
        seen.add(skill.name.lower())
        weight = _int(
            item.get("weight"), 1, 100, "invalid-weight", "Use weights from 1 to 100", "skills"
        )
        out.append(
            {
                "name": skill.name,
                "skill_id": str(skill.skill_id) if skill.skill_id else None,
                "weight": weight,
            }
        )
    if sum(item["weight"] for item in out) != 100:
        raise Invalid("skills-total", "The skill weights must add up to 100", field="skills")
    return out


def _allowed(row: OrganizationSettings | None) -> list[str]:
    """The coding languages the organisation allows: all of them until it chooses."""
    chosen = supported(((row.coding if row else None) or {}).get("languages") or [])
    return [lang for lang in CODING_LANGUAGES if lang in chosen] or list(CODING_LANGUAGES)


def _stored(row: OrganizationSettings | None) -> dict[str, Any]:
    """The template defaults as saved, over the built-in ones."""
    saved = (row.interview_defaults if row else None) or {}
    return {key: saved.get(key, BUILT_IN_DEFAULTS[key]) for key in DEFAULT_KEYS}


def _approval(row: OrganizationSettings | None) -> bool:
    return bool(((row.interview_defaults if row else None) or {}).get("plan_approval", False))


def _default_weight(row: OrganizationSettings | None) -> int:
    value = _stored(row)["coding"].get("weight")
    return CODING_WEIGHT_DEFAULT if value is None else int(value)


def _shown(row: OrganizationSettings | None) -> dict[str, Any]:
    values = _stored(row)
    return {
        **values,
        "coding": {**values["coding"], "weight": _default_weight(row)},
        "allowed_coding_languages": _allowed(row),
        "plan_approval": _approval(row),
        "browser_interviews": browser.offered(row.candidate_access if row else None),
    }


async def interview_defaults(session: AsyncSession) -> dict[str, Any]:
    """The organisation's defaults for new templates, and its rules for every interview."""
    return _shown(await session.scalar(select(OrganizationSettings)))


@dataclass(frozen=True, slots=True)
class InterviewRules:
    """What the organisation decides for every interview (C9)."""

    languages: tuple[str, ...]
    """The coding languages it allows."""
    coding_weight: int
    """How much coding counts when neither the recruiter nor the template says."""
    plan_approval: bool
    """Whether a recruiter approves the questions before the invitation goes out."""
    browser: bool = False
    """Whether an interview may be offered in a browser too (ADR-0164)."""


async def interview_rules(session: AsyncSession) -> InterviewRules:
    row = await session.scalar(select(OrganizationSettings))
    return InterviewRules(
        tuple(_allowed(row)),
        _default_weight(row),
        _approval(row),
        browser.offered(row.candidate_access if row else None),
    )


def require_allowed(
    languages: Sequence[str], allowed: Sequence[str], *, field: str = "coding"
) -> None:
    """Refuses coding languages the organisation doesn't use, naming the ones it does."""
    outside = [lang for lang in languages if lang not in allowed]
    if outside:
        raise Invalid(
            "coding-language-not-allowed",
            f"Your organisation doesn't use {names(outside)} for coding questions: "
            f"choose from {names(allowed)}",
            field=field,
        )


def _within(coding: dict[str, Any], allowed: Sequence[str]) -> dict[str, Any]:
    """A template's coding setting under the organisation's language rule: refused when it is on
    with a language outside the list; when it is off, the list is only tidied."""
    if coding["enabled"]:
        require_allowed(coding["languages"], allowed)
        return coding
    kept = [lang for lang in coding["languages"] if lang in allowed]
    return {**coding, "languages": kept or [allowed[0]]}


async def _template_base(session: AsyncSession) -> tuple[dict[str, Any], list[str]]:
    """What a new template starts from, and the languages it may use. The organisation's coding
    weight isn't copied: a template that says nothing follows it when it changes."""
    row = await session.scalar(select(OrganizationSettings))
    base = _stored(row)
    base["coding"] = {k: v for k, v in base["coding"].items() if k != "weight"}
    return base, _allowed(row)


# Settings made of several parts: a change names the parts to change and leaves the rest.
NESTED = ("coding", "recording")


def _overlaid(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """`changes` over `base`; a nested setting is merged key by key (`recording` with only
    `audio` set leaves `screen` and `camera` as they were)."""
    merged = {**base, **changes}
    for key in NESTED:
        if isinstance(changes.get(key), dict) and isinstance(base.get(key), dict):
            merged[key] = {**base[key], **changes[key]}
    return merged


async def save_interview_defaults(
    session: AsyncSession, actor: Actor, changes: dict[str, Any]
) -> dict[str, Any]:
    unknown = set(changes) - set(DEFAULT_KEYS) - set(ORGANISATION_KEYS)
    if unknown:
        raise Invalid("unknown-setting", "Unknown interview default", field="interview_defaults")
    # The row is made if it isn't there (two first saves at once make one) and held for the save.
    await session.execute(
        pg_insert(OrganizationSettings)
        .values(organization_id=actor.organization_id)
        .on_conflict_do_nothing()
    )
    row = await session.scalar(
        select(OrganizationSettings).with_for_update().execution_options(populate_existing=True)
    )
    if row is None:  # the tenant's own row is always there once inserted
        raise NotFound("settings-not-found", "No settings for this organisation")
    saved = dict(row.interview_defaults or {})
    before = {
        **_stored(row),
        "allowed_coding_languages": _allowed(row),
        "plan_approval": _approval(row),
    }
    allowed = before["allowed_coding_languages"]
    if "allowed_coding_languages" in changes:
        allowed = _chosen_languages(changes["allowed_coding_languages"])
    merged = _check_settings(
        _overlaid(before, {key: changes[key] for key in changes if key in DEFAULT_KEYS})
    )
    if "languages" in (changes.get("coding") or {}):
        require_allowed(merged["coding"]["languages"], allowed)
    else:  # a language that was just taken off the list isn't a default any more
        kept = [lang for lang in merged["coding"]["languages"] if lang in allowed]
        merged["coding"]["languages"] = kept or [allowed[0]]
    merged |= {
        "allowed_coding_languages": allowed,
        "plan_approval": bool(changes.get("plan_approval", before["plan_approval"])),
    }
    changed = {
        key: {"from": before[key], "to": merged[key]}
        for key in {**changes, "coding": None}
        if merged[key] != before[key]
    }
    if not changed:
        return _shown(row)
    # Only what was set is stored: a built-in default that later changes still reaches an
    # organisation that never chose its own.
    kept_keys = [key for key in changed if key != "allowed_coding_languages"]
    row.interview_defaults = {**saved, **{key: merged[key] for key in kept_keys}}
    if "allowed_coding_languages" in changed:
        # Every language chosen is no rule at all: one added later is then allowed too.
        every = len(allowed) == len(CODING_LANGUAGES)
        row.coding = {
            **{k: v for k, v in (row.coding or {}).items() if k != "languages"},
            **({} if every else {"languages": allowed}),
        }
    row.updated_by = actor.user_id
    row.updated_at = func.now()
    await session.flush()
    await _follow_defaults(session, actor, row, {key: merged[key] for key in changed})
    await record(
        session,
        actor,
        "interview_defaults.changed",
        "organization",
        actor.organization_id,
        details={"changed": changed},
    )
    return _shown(row)


async def _follow_defaults(
    session: AsyncSession, actor: Actor, row: OrganizationSettings, changed: dict[str, Any]
) -> None:
    """Carries changed defaults into the standard interview (C8-25), which is the defaults made
    into a template: without this, the settings page would change nothing for an organisation that
    had already scheduled once. Other templates, and interviews already scheduled, stay as they
    are. It always reads the job, and it follows the organisation's coding weight without a copy."""
    if row.standard_template_id is None:
        return
    template = await session.get(InterviewTemplate, row.standard_template_id)
    if template is None or template.status != "active":
        return  # the next scheduling makes a new one from the defaults
    values = {k: v for k, v in changed.items() if k in DEFAULT_KEYS and k != "use_jd"}
    if "coding" in values:
        values["coding"] = {k: v for k, v in values["coding"].items() if k != "weight"}
    if values:
        await update_template(session, actor, template.id, TemplateFields(**values))


def _chosen_languages(languages: Sequence[str]) -> list[str]:
    wanted = {str(lang).strip().lower() for lang in languages}
    if wanted - set(CODING_LANGUAGES):
        raise Invalid("invalid-language", LANGUAGE_CHOICE, field="allowed_coding_languages")
    if not wanted:
        raise Invalid(
            "languages-required",
            "Allow at least one coding language",
            field="allowed_coding_languages",
        )
    return [lang for lang in CODING_LANGUAGES if lang in wanted]


def _values(version: InterviewTemplateVersion) -> dict[str, Any]:
    return {key: getattr(version, key) for key in DEFAULT_KEYS}


async def _prepare(
    session: AsyncSession,
    base: dict[str, Any],
    base_skills: list[dict[str, Any]] | None,
    base_questions: list[dict[str, Any]],
    changes: TemplateFields,
) -> dict[str, Any]:
    """A version's checked contents: `changes` over `base`. Nothing is written."""
    given = {
        f.name: getattr(changes, f.name)
        for f in fields(changes)
        if getattr(changes, f.name) is not None
    }
    settings = _check_settings(
        _overlaid(base, {k: v for k, v in given.items() if k in DEFAULT_KEYS})
    )
    if changes.skills is not None:
        skills = await _skills(session, changes.skills)
    elif base_skills is not None:
        skills = base_skills
    else:
        raise Invalid("skills-required", "Choose 1 to 20 skills", field="skills")
    if changes.questions is not None:
        refs = list(dict.fromkeys(changes.questions))
        if len({q for q, _ in refs}) != len(refs):
            raise Invalid(
                "duplicate-question",
                "A question can be pinned once: choose one version of it",
                field="questions",
            )
        await require_usable(session, refs)
        pinned = [{"question_id": str(q), "version": v} for q, v in refs]
    else:
        pinned = base_questions
    if len(pinned) > settings["question_count"]:  # also when the count was lowered
        raise Invalid(
            "too-many-questions",
            "Pin no more questions than the template asks",
            field="questions",
        )
    return {**settings, "skills": skills, "questions": pinned}


async def _insert(
    session: AsyncSession,
    actor: Actor,
    template: InterviewTemplate,
    number: int,
    prepared: dict[str, Any],
) -> InterviewTemplateVersion:
    version = InterviewTemplateVersion(
        organization_id=template.organization_id,
        template_id=template.id,
        version=number,
        name=template.name,
        created_by=actor.user_id,
        **prepared,
    )
    session.add(version)
    await session.flush()
    return version


def _name(value: str | None) -> str:
    name = " ".join((value or "").split())
    if not name or len(name) > 200:
        raise Invalid("name-required", "Name the template (up to 200 characters)", field="name")
    return name


async def _named(session: AsyncSession, change: Callable[[], None]) -> None:
    """Applies `change` (adding or renaming a template) inside a savepoint, so a clashing name
    becomes a Conflict rather than an aborted transaction. The savepoint must open first:
    SQLAlchemy flushes pending changes when it does."""
    try:
        async with session.begin_nested():
            change()
            await session.flush()
    except IntegrityError as error:
        if "uq_interview_templates_organization_id_name" in str(error.orig):
            raise Conflict(
                "name-taken",
                "Another template, perhaps an archived one, has this name",
                field="name",
            ) from error
        raise


async def create_template(
    session: AsyncSession, actor: Actor, changes: TemplateFields
) -> TemplateDetail:
    template = InterviewTemplate(
        organization_id=actor.organization_id,
        name=_name(changes.name),
        description=(changes.description or "").strip()[:2000],
        status="active",
        current_version=1,
        created_by=actor.user_id,
    )
    base, allowed = await _template_base(session)
    prepared = await _prepare(session, base, None, [], changes)
    prepared["coding"] = _within(prepared["coding"], allowed)
    await _named(session, lambda: session.add(template))
    version = await _insert(session, actor, template, 1, prepared)
    await record(
        session,
        actor,
        "template.created",
        "interview_template",
        template.id,
        details={"name": template.name},
    )
    return TemplateDetail(template, version)


STANDARD_NAME = "Standard interview"
STANDARD_DESCRIPTION = (
    "Used when an interview is scheduled with no template: the job's required skills set the "
    "questions."
)
_STANDARD_NAMES = 20


async def standard_template(session: AsyncSession, actor: Actor) -> UUID:
    """The organisation's standard template (C8-25): what scheduling uses when no template is
    chosen and the job has none. It is made on first use from the interview defaults, with no
    skills of its own, so each job's required skills set the questions; and made again if it
    was archived. Two first uses at once take turns on the settings row, so one is made."""
    await session.execute(
        pg_insert(OrganizationSettings)
        .values(organization_id=actor.organization_id)
        .on_conflict_do_nothing()
    )
    row = await session.scalar(
        select(OrganizationSettings).with_for_update().execution_options(populate_existing=True)
    )
    if row is None:  # the tenant's own row is always there once inserted
        raise NotFound("settings-not-found", "No settings for this organisation")
    if row.standard_template_id is not None:
        kept = await session.get(InterviewTemplate, row.standard_template_id)
        if kept is not None and kept.status == "active":
            return kept.id
    # No skills of its own, so the job's are the interview's: the JD is always read.
    base, _ = await _template_base(session)
    settings = {**_check_settings(base), "use_jd": True}
    for attempt in range(1, _STANDARD_NAMES + 1):
        template = InterviewTemplate(
            organization_id=actor.organization_id,
            name=STANDARD_NAME if attempt == 1 else f"{STANDARD_NAME} {attempt}",
            description=STANDARD_DESCRIPTION,
            status="active",
            current_version=1,
            created_by=actor.user_id,
        )
        try:
            await _named(session, partial(session.add, template))
        except Conflict:  # a template of the organisation's own has the name
            continue
        break
    else:
        raise Conflict("name-taken", "No free name for the standard interview template")
    await _insert(session, actor, template, 1, {**settings, "skills": [], "questions": []})
    row.standard_template_id = template.id
    await session.flush()
    await record(
        session,
        actor,
        "template.created",
        "interview_template",
        template.id,
        details={"name": template.name, "standard": True},
    )
    return template.id


async def _template(
    session: AsyncSession, template_id: UUID, *, lock: bool = False
) -> InterviewTemplate:
    """The template; with `lock`, held until the transaction ends so two edits take turns."""
    template = await session.get(InterviewTemplate, template_id, with_for_update=lock)
    if template is None:
        raise NotFound("template-not-found", "No such template")
    return template


async def current(session: AsyncSession, template: InterviewTemplate) -> InterviewTemplateVersion:
    return await session.get_one(InterviewTemplateVersion, (template.id, template.current_version))


async def get_template(session: AsyncSession, template_id: UUID) -> TemplateDetail:
    template = await _template(session, template_id)
    return TemplateDetail(template, await current(session, template))


async def update_template(
    session: AsyncSession, actor: Actor, template_id: UUID, changes: TemplateFields
) -> TemplateDetail:
    """Writes the next version; the previous ones stay exactly as they were (PRD §80)."""
    template = await _template(session, template_id, lock=True)
    if template.status == "archived":
        raise Conflict("template-archived", "Restore the template before editing it")
    previous = await current(session, template)
    unchanged = {
        **_values(previous),
        "skills": list(previous.skills),
        "questions": list(previous.questions),
    }
    prepared = await _prepare(
        session, _values(previous), list(previous.skills), list(previous.questions), changes
    )
    if prepared != unchanged:
        # A template made before a language was taken off the list keeps working until it is
        # edited; its next version follows the list.
        prepared["coding"] = _within(prepared["coding"], (await interview_rules(session)).languages)
    renamed = changes.name is not None and _name(changes.name) != template.name
    if changes.name is not None:
        name = _name(changes.name)

        def rename() -> None:
            template.name = name

        await _named(session, rename)
    described = (
        changes.description is not None
        and changes.description.strip()[:2000] != template.description
    )
    if changes.description is not None:
        template.description = changes.description.strip()[:2000]
    if prepared == unchanged:
        # Nothing the interview is made of changed (a name or a description is the template's,
        # not a version's): no new version, so no copy of the last one.
        if renamed or described:
            await session.flush()
            await record(
                session,
                actor,
                "template.updated",
                "interview_template",
                template.id,
                details={"renamed": renamed, "described": described},
            )
        return TemplateDetail(template, previous)
    number = template.current_version + 1
    version = await _insert(session, actor, template, number, prepared)
    template.current_version = number
    await session.flush()
    await record(
        session,
        actor,
        "template.updated",
        "interview_template",
        template.id,
        details={"version": number},
    )
    return TemplateDetail(template, version)


async def set_archived(
    session: AsyncSession, actor: Actor, template_id: UUID, archived: bool
) -> InterviewTemplate:
    template = await _template(session, template_id)
    status = "archived" if archived else "active"
    if template.status != status:
        template.status = status
        await record(
            session,
            actor,
            "template.archived" if archived else "template.restored",
            "interview_template",
            template.id,
        )
    await session.flush()
    return template


async def list_versions(session: AsyncSession, template_id: UUID) -> list[InterviewTemplateVersion]:
    await _template(session, template_id)
    rows = await session.scalars(
        select(InterviewTemplateVersion)
        .where(InterviewTemplateVersion.template_id == template_id)
        .order_by(InterviewTemplateVersion.version)
    )
    return list(rows.all())


async def describe(
    session: AsyncSession, rows: Sequence[InterviewTemplate]
) -> list[TemplateDetail]:
    """Each template with its current version, in one query."""
    if not rows:
        return []
    versions = {
        version.template_id: version
        for version in (
            await session.scalars(
                select(InterviewTemplateVersion).where(
                    tuple_(
                        InterviewTemplateVersion.template_id, InterviewTemplateVersion.version
                    ).in_([(t.id, t.current_version) for t in rows])
                )
            )
        ).all()
    }
    return [TemplateDetail(template, versions[template.id]) for template in rows]


def templates_statement(status: str | None, query: str | None) -> Select[InterviewTemplate]:
    statement = select(InterviewTemplate).where(InterviewTemplate.status == (status or "active"))
    if query and query.strip():
        escaped = like_escape(query.strip())
        statement = statement.where(InterviewTemplate.name.ilike(f"%{escaped}%", escape="\\"))
    return statement


async def skill_matrix(session: AsyncSession, version: InterviewTemplateVersion) -> list[MatrixRow]:
    """Per skill: its share of the questions, split by the difficulty mix, against the approved
    library questions available for it."""
    names = [str(item["name"]) for item in version.skills]
    counts = allocate(version.question_count, [int(item["weight"]) for item in version.skills])
    current_version = (QuestionVersion.question_id == Question.id) & (
        QuestionVersion.version == Question.current_version
    )
    available: dict[tuple[str, str], int] = {
        (str(row[0]), str(row[1])): int(row[2])
        for row in await session.execute(
            select(func.lower(QuestionVersion.skill_name), QuestionVersion.difficulty, func.count())
            .select_from(Question)
            .join(QuestionVersion, current_version)
            .where(
                Question.status == "approved",
                QuestionVersion.type.in_(list(version.question_types or QUESTION_TYPES)),
                func.lower(QuestionVersion.skill_name).in_([n.lower() for n in names]),
            )
            .group_by(func.lower(QuestionVersion.skill_name), QuestionVersion.difficulty)
        )
    }
    rows = []
    for item, total in zip(version.skills, counts, strict=True):
        split = allocate(total, [version.difficulty[d] for d in DIFFICULTIES])
        by_difficulty = dict(zip(DIFFICULTIES, split, strict=True))
        have = {d: available.get((str(item["name"]).lower(), d), 0) for d in DIFFICULTIES}
        gaps = {d: by_difficulty[d] - have[d] for d in DIFFICULTIES if by_difficulty[d] > have[d]}
        rows.append(
            MatrixRow(str(item["name"]), int(item["weight"]), total, by_difficulty, have, gaps)
        )
    return rows
