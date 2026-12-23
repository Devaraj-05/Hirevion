"""What a coding question may borrow from the candidate's resume (C9; ADR-0108): up to three
skills and projects that overlap or sit next to the job's, so the task is about something the
candidate recognises. Only the setting: the level comes from the recruiter alone, and nothing
that says who the candidate is or who they worked for leaves this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from hirevion_core.interviews.generation import scrub
from hirevion_core.jobs.synonyms import fold, related_terms

MAX_ITEMS = 3
MAX_PROJECTS = 2
PROJECT_CHARS = 240
_COMPANY_ENDINGS = frozenset(
    {"ltd", "limited", "pvt", "private", "inc", "llc", "llp", "plc", "gmbh", "corp"}
    | {"corporation", "co", "company", "technologies", "technology", "solutions"}
    | {"labs", "systems", "group", "software", "consulting", "digital", "services"}
)
_ORDINARY = frozenset(
    {"app", "apps", "bank", "business", "cloud", "code", "computer", "data", "design", "digital"}
    | {"first", "global", "health", "information", "internet", "mobile", "national", "network"}
    | {"new", "online", "open", "payment", "payments", "retail", "smart", "software", "systems"}
    | {"tech", "the", "travel", "united", "web"}
)
"""Words that name no employer alone: "Data Systems" is cut out whole, never as "data"."""
_NAME_MIN = 3
"""A shorter name ("Li", "HP") would match inside ordinary text too often to be cut out."""


@dataclass(frozen=True, slots=True)
class Background:
    skills: tuple[str, ...] = ()
    projects: tuple[str, ...] = ()
    """Each project's name and description as the AI sees them, without names or contacts."""

    def __bool__(self) -> bool:
        return bool(self.skills or self.projects)

    def text(self) -> str:
        lines = [f"Skill: {name}" for name in self.skills]
        lines += [f"Project: {project}" for project in self.projects]
        return "\n".join(lines)


def private_names(profile: dict[str, Any], people: Iterable[str] = ()) -> tuple[str, ...]:
    """The names a question may never say: the candidate's, and those of the employers and
    schools on their resume; the longest first, so a full name goes before its parts."""
    found: dict[str, None] = {}
    called = profile.get("name")
    if isinstance(called, dict) and called.get("original"):  # their name in Latin letters
        people = [*people, str(called.get("quote") or "")]
    for person in people:
        found.update(dict.fromkeys([person, *person.split()]))
    for part, key in (("positions", "company"), ("education", "institution")):
        for entry in profile.get(part) or []:
            name = " ".join(str(entry.get(key) or "").split())
            words = name.split()
            while len(words) > 1 and words[-1].casefold().strip(".,()") in _COMPANY_ENDINGS:
                words.pop()
            if len(words) == 1 and words[0].casefold() in _ORDINARY:
                words = name.split()
            found.update(dict.fromkeys([name, " ".join(words)]))
    names = (name.strip(" .,()") for name in found)
    return tuple(sorted({n for n in names if len(n) >= _NAME_MIN}, key=lambda n: (-len(n), n)))


def _pattern(names: Sequence[str]) -> re.Pattern[str] | None:
    if not names:
        return None
    return re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(name) for name in names) + r")(?!\w)", re.IGNORECASE
    )


def names_someone(text: str, names: Sequence[str], allowed: str = "") -> bool:
    """Whether `text` says one of `names`. One the job itself uses (`allowed`: a database that is
    also somebody's old employer) is the job's word, not the candidate's."""
    pattern = _pattern(names)
    if pattern is None:
        return False
    job = allowed.casefold()
    return any(m.group().casefold() not in job for m in pattern.finditer(text))


def _spellings(names: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for name in names:
        out |= {fold(name), *related_terms(name)}
    return {term for term in out if term}


def _mentions(text: str, terms: set[str]) -> bool:
    padded = f" {re.sub(r'[^\w+#.]+', ' ', text.casefold())} ".replace(". ", " ")
    return any(f" {term} " in padded for term in terms)


def coding_background(
    profile: dict[str, Any],
    *,
    job_skills: Iterable[str],
    adjacent: Iterable[str] = (),
    names: Sequence[str] = (),
) -> Background:
    """The projects and skills of `profile` that fit the job, at most `MAX_ITEMS` together: the
    ones that use a skill the job asks for first, then those the taxonomy puts next to one."""
    wanted, near = _spellings(job_skills), _spellings(adjacent)
    pattern = _pattern(names)

    def clean(text: str) -> str:
        plain = " ".join(scrub(text).split())
        return pattern.sub("[removed]", plain) if pattern is not None else plain

    projects: list[str] = []
    entries = profile.get("projects") or []
    for terms in (wanted, near):
        for entry in entries:
            named = f"{entry.get('name') or ''}: {entry.get('description') or ''}".strip(": ")
            shown = clean(named)[:PROJECT_CHARS]
            if shown and shown not in projects and _mentions(named, terms):
                projects.append(shown)
    projects = projects[:MAX_PROJECTS]

    skills: list[str] = []
    for terms in (wanted, near):
        for entry in profile.get("skills") or []:
            name = clean(str(entry.get("name") or ""))[:80]
            if name and "[removed]" not in name and name not in skills and fold(name) in terms:
                skills.append(name)
    return Background(tuple(skills[: MAX_ITEMS - len(projects)]), tuple(projects))
