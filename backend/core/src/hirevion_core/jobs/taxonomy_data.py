"""The curated taxonomy's files (ADR-0015; C8-36, ADR-0094): the skills with their aliases
(`skills.yaml`), the relations between them, and the spellings that are also ordinary words
(`skill_relations.yaml`). Migrations sync the database from these; the resume intelligence reads
them directly to find skills in prose."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any

import yaml

_DATA = files("hirevion_core.jobs") / "data"
RELATION_KINDS = ("implies", "related", "broader")
AMBIGUITY_GROUPS = ("letter", "word", "case")


def fold(text: str) -> str:
    """The form spellings are compared in: NFKC, lower case, single spaces."""
    return " ".join(unicodedata.normalize("NFKC", text).lower().split())


@dataclass(frozen=True, slots=True)
class CuratedSkill:
    name: str
    category: str
    aliases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Relation:
    """`source` implies, is related to, or is a kind of (`broader`) `target`."""

    kind: str
    source: str
    target: str


@lru_cache(maxsize=1)
def curated_skills() -> tuple[CuratedSkill, ...]:
    rows = yaml.safe_load((_DATA / "skills.yaml").read_text(encoding="utf-8"))
    return tuple(
        CuratedSkill(str(name), str(category), tuple(str(alias) for alias in aliases))
        for name, category, aliases in rows
    )


@lru_cache(maxsize=1)
def _relations_file() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(
        (_DATA / "skill_relations.yaml").read_text(encoding="utf-8")
    )
    return loaded


@lru_cache(maxsize=1)
def curated_relations() -> tuple[Relation, ...]:
    data = _relations_file()
    return tuple(
        Relation(kind, str(source), str(target))
        for kind in RELATION_KINDS
        for source, target in data.get(kind) or []
    )


@lru_cache(maxsize=1)
def ambiguous_terms() -> dict[str, str]:
    """Each spelling that is also an ordinary word, a name or a letter, as written, with its
    group: `letter` (counts in prose only within a list of skills), `word` (only written as here
    and not opening a sentence, or within a list) or `case` (only written exactly as here)."""
    groups = _relations_file().get("ambiguous_terms") or {}
    return {str(term): group for group in AMBIGUITY_GROUPS for term in groups.get(group) or []}
