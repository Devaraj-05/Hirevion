"""The shared skills taxonomy (ADR-0015): one spelling per skill, whatever a job description or
resume called it, and a search for the skill picker. Skills it doesn't know stay as written.

Since C8-36 (ADR-0094) it holds ESCO concepts beside the curated skills, read after them: a
curated name, then a curated alias, then an ESCO label, then an ESCO alternative label. A version
after a known skill names that skill ("Java 17", "React 18"), unless the whole spelling is known
("ISO 27001"). Relations between skills are read with `relations`."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import case, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from hirevion_core.models import Skill, SkillAlias, SkillRelation

# Punctuation that wraps a skill in running text ("(React)", "Python,"), not part of it: `+` and
# `#` stay, for C++ and C#.
_WRAPPING = " \t\n\"'()[]{},;:."


@dataclass(frozen=True, slots=True)
class NormalisedSkill:
    name: str
    skill_id: UUID | None


def _clean(name: str) -> str:
    """The name without the punctuation around it. A dot that starts a name stays (".NET"), and
    so does a bracket that closes one the name opens ("Python (computer programming)")."""
    text = " ".join(name.split()).rstrip(_WRAPPING)
    text = text.lstrip(_WRAPPING.replace(".", ""))
    while text.startswith(".") and not text[1:2].isalnum():
        text = text[1:]
    text += ")" * max(0, text.count("(") - text.count(")"))
    return " ".join(text.split())


# A version written after a skill: "17", "3.11", "v18", "2+", "4.x".
_VERSION = re.compile(
    r"^(?P<base>.*?[A-Za-z+#)])[\s\-_]*v?\d+(?:\.\d+)*(?:\.x)?\+?$", re.IGNORECASE
)


def _without_version(name: str) -> str | None:
    match = _VERSION.match(name)
    return match.group("base").strip() if match else None


async def _known(session: AsyncSession, lowered: Collection[str]) -> dict[str, tuple[UUID, str]]:
    """Each spelling's skill: a curated name, then a curated alias, then an ESCO label, then an
    ESCO alternative label."""
    if not lowered:
        return {}
    curated = case((Skill.source == "curated", 0), else_=2)
    by_name = select(func.lower(Skill.name), Skill.id, Skill.name, curated).where(
        func.lower(Skill.name).in_(lowered)
    )
    by_alias = (
        select(func.lower(SkillAlias.alias), Skill.id, Skill.name, curated + literal(1))
        .join(Skill, Skill.id == SkillAlias.skill_id)
        .where(func.lower(SkillAlias.alias).in_(lowered))
    )
    known: dict[str, tuple[UUID, str]] = {}
    for key, skill_id, name, _rank in sorted(
        await session.execute(union_all(by_name, by_alias)), key=lambda row: row[3]
    ):
        known.setdefault(key, (skill_id, name))
    return known


async def resolve_skills(
    session: AsyncSession, names: Sequence[str]
) -> list[NormalisedSkill | None]:
    """Each name's skill: the taxonomy's spelling when it knows the skill (or the skill before a
    version), the name as written otherwise, and None for a blank name. One result per name, in
    order."""
    cleaned = [_clean(raw) for raw in names]
    known = await _known(session, {name.lower() for name in cleaned if name})
    bases = {
        name.lower(): base
        for name in cleaned
        if name and name.lower() not in known and (base := _without_version(name))
    }
    known_bases = await _known(session, {base.lower() for base in bases.values()})
    result: list[NormalisedSkill | None] = []
    for name in cleaned:
        if not name:
            result.append(None)
            continue
        found = known.get(name.lower())
        if found is None and name.lower() in bases:
            found = known_bases.get(bases[name.lower()].lower())
        skill_id, canonical = found if found is not None else (None, name)
        result.append(NormalisedSkill(canonical, skill_id))
    return result


async def normalise_skills(session: AsyncSession, names: Sequence[str]) -> list[NormalisedSkill]:
    """The taxonomy's spelling for each known skill, the rest as written, in the given order,
    each skill once."""
    result: list[NormalisedSkill] = []
    seen: set[str] = set()
    for skill in await resolve_skills(session, names):
        if skill is None or skill.name.lower() in seen:
            continue
        seen.add(skill.name.lower())
        result.append(skill)
    return result


async def search_skills(session: AsyncSession, query: str, limit: int = 10) -> list[Skill]:
    """The skill spelled `query`, then the skills whose name or an alias starts with it (curated
    ones first, in the curated file's order: common skills first), then those most like it."""
    text = _clean(query).lower()
    if not text:
        return []
    exact = or_(
        func.lower(Skill.name) == text,
        Skill.id.in_(select(SkillAlias.skill_id).where(func.lower(SkillAlias.alias) == text)),
    )
    alias_match = select(SkillAlias.skill_id).where(
        func.lower(SkillAlias.alias).startswith(text, autoescape=True)
    )
    prefix = or_(
        func.lower(Skill.name).startswith(text, autoescape=True), Skill.id.in_(alias_match)
    )
    likeness = func.similarity(func.lower(Skill.name), literal(text))
    rows = await session.scalars(
        select(Skill)
        .where(or_(prefix, likeness > 0.3))
        .order_by(
            exact.desc(),
            prefix.desc(),
            (Skill.source == "curated").desc(),
            case((prefix, Skill.position), else_=None).asc().nulls_last(),
            likeness.desc(),
            Skill.name,
        )
        .limit(limit)
    )
    return list(rows.all())


@dataclass(frozen=True, slots=True)
class SkillLink:
    """`source` implies, is related to, or is a kind of (`broader`) `target`; `origin` says
    whether the curated files or ESCO say so."""

    source_id: UUID
    source: str
    target_id: UUID
    target: str
    kind: str
    origin: str


async def relations(session: AsyncSession, skill_ids: Collection[UUID]) -> list[SkillLink]:
    """Every relation from or to the given skills."""
    if not skill_ids:
        return []
    source, target = aliased(Skill), aliased(Skill)
    rows = await session.execute(
        select(
            SkillRelation.skill_id,
            source.name,
            SkillRelation.related_id,
            target.name,
            SkillRelation.kind,
            SkillRelation.source,
        )
        .join(source, source.id == SkillRelation.skill_id)
        .join(target, target.id == SkillRelation.related_id)
        .where(or_(SkillRelation.skill_id.in_(skill_ids), SkillRelation.related_id.in_(skill_ids)))
        .order_by(source.name, target.name, SkillRelation.kind)
    )
    return [SkillLink(*row) for row in rows]
