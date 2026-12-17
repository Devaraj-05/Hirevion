"""ESCO, the European Commission's classification of skills, as the taxonomy's second layer
(C8-36, ADR-0094). This service uses the ESCO classification of the European Commission
(reused under Commission Decision 2011/833/EU; the copy in the database is modified: concepts are
attached to curated skills, labels become aliases).

The CSV package (a zip or a folder, downloaded from the ESCO portal) gives:
- `skills_<language>.csv`: `conceptUri`, `skillType`, `preferredLabel`, `altLabels` (one label a
  line), `status`;
- `skillSkillRelations*.csv`: `originalSkillUri`, `relationType` (essential or optional),
  `relatedSkillUri`;
- `broaderRelationsSkillPillar*.csv`: `conceptUri` and its `broaderUri`.

The import, run as migrations are (the app may only read the taxonomy):
- a concept whose preferred label is a curated spelling, or whose alternative label is one and is
  part of its preferred label ("Python" in "Python (computer programming)"), attaches to that
  curated skill (`esco_uri`) instead of being added;
- the others are added with `source = 'esco'`, read after every curated spelling;
- labels become aliases unless the spelling already names a skill or is already an alias, so a
  curated spelling is never taken over;
- skill-skill relations become `related`, the skills pillar's hierarchy `broader`, both with
  `source = 'esco'`, beside the curated relations;
- importing the same package again changes nothing.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from hirevion_core.ids import uuid7
from hirevion_core.jobs.taxonomy_data import fold
from hirevion_core.settings import CoreSettings, load_core_settings

ATTRIBUTION = "This service uses the ESCO classification of the European Commission."
SKILL_COLUMNS = ("conceptUri", "skillType", "preferredLabel", "altLabels")
RELATION_COLUMNS = ("originalSkillUri", "relationType", "relatedSkillUri")
BROADER_COLUMNS = ("conceptUri", "broaderUri")
NAME_MAX = 200
_BATCH = 1000


class EscoFormatError(ValueError):
    """The package isn't the ESCO CSV package this reads."""


@dataclass(frozen=True, slots=True)
class EscoSkill:
    uri: str
    label: str
    alternatives: tuple[str, ...]
    kind: str


@dataclass(frozen=True, slots=True)
class EscoPackage:
    skills: list[EscoSkill]
    related: list[tuple[str, str]]
    broader: list[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class ImportCounts:
    attached: int
    added: int
    aliases: int
    related: int
    broader: int
    skipped: int


def _files(path: Path) -> dict[str, str]:
    """Each CSV file's name (without folders) and text."""
    if path.is_dir():
        return {
            file.name: file.read_text(encoding="utf-8-sig")
            for file in path.rglob("*.csv")
            if file.is_file()
        }
    with zipfile.ZipFile(path) as archive:
        return {
            Path(name).name: archive.read(name).decode("utf-8-sig")
            for name in archive.namelist()
            if name.lower().endswith(".csv")
        }


def _rows(name: str, content: str, columns: Sequence[str]) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(content))
    missing = [column for column in columns if column not in (reader.fieldnames or [])]
    if missing:
        raise EscoFormatError(f"{name} lacks the columns {', '.join(missing)}")
    return list(reader)


def _find(files: Mapping[str, str], pattern: str) -> tuple[str, str] | None:
    wanted = re.compile(pattern, re.IGNORECASE)
    return next(((name, files[name]) for name in sorted(files) if wanted.fullmatch(name)), None)


def read_package(path: Path, language: str = "en") -> EscoPackage:
    files = _files(path)
    found = _find(files, rf"skills_{re.escape(language)}\.csv")
    if found is None:
        raise EscoFormatError(f"The package has no skills_{language}.csv")
    skills: list[EscoSkill] = []
    for row in _rows(*found, SKILL_COLUMNS):
        uri, label = row["conceptUri"].strip(), row["preferredLabel"].strip()
        if not uri or not label or row.get("status", "released").strip() != "released":
            continue
        alternatives = tuple(
            dict.fromkeys(
                line.strip() for line in (row.get("altLabels") or "").splitlines() if line.strip()
            )
        )
        skills.append(EscoSkill(uri, label, alternatives, row["skillType"].strip()))
    related: list[tuple[str, str]] = []
    pair = _find(files, r"skillSkillRelations.*\.csv")
    if pair is not None:
        related = [
            (row["originalSkillUri"].strip(), row["relatedSkillUri"].strip())
            for row in _rows(*pair, RELATION_COLUMNS)
            if row["relationType"].strip() in ("essential", "optional")
        ]
    broader: list[tuple[str, str]] = []
    pillar = _find(files, r"broaderRelationsSkillPillar.*\.csv")
    if pillar is not None:
        broader = [
            (row["conceptUri"].strip(), row["broaderUri"].strip())
            for row in _rows(*pillar, BROADER_COLUMNS)
            if row.get("broaderType", "KnowledgeSkillCompetence").strip()
            == "KnowledgeSkillCompetence"
        ]
    return EscoPackage(skills, related, broader)


def _contains(label: str, spelling: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(spelling)}(?!\w)", label) is not None


def _category(kind: str) -> str:
    return "esco knowledge" if kind == "knowledge" else "esco skill"


async def _many(conn: AsyncConnection, statement: str, rows: Sequence[Mapping[str, Any]]) -> None:
    for start in range(0, len(rows), _BATCH):
        await conn.execute(text(statement), list(rows[start : start + _BATCH]))


async def import_package(conn: AsyncConnection, package: EscoPackage) -> ImportCounts:
    """Imports `package` on an admin connection, in the caller's transaction."""
    curated: dict[str, UUID] = {}
    names: set[str] = set()
    taken_uris: dict[UUID, str | None] = {}
    for skill_id, name, source, esco_uri in await conn.execute(
        text("SELECT id, name, source, esco_uri FROM skills")
    ):
        names.add(fold(name))
        if source == "curated":
            curated[fold(name)] = skill_id
            taken_uris[skill_id] = esco_uri
    aliases: set[str] = set()
    for alias, skill_id in await conn.execute(
        text("SELECT a.alias, a.skill_id FROM skill_aliases a JOIN skills s ON s.id = a.skill_id")
    ):
        aliases.add(fold(alias))
        if skill_id in taken_uris:
            curated.setdefault(fold(alias), skill_id)
    by_uri: dict[str, UUID] = {
        uri: skill_id
        for skill_id, uri in await conn.execute(
            text("SELECT id, esco_uri FROM skills WHERE esco_uri IS NOT NULL")
        )
    }

    attached = added = skipped = 0
    new_skills: list[dict[str, Any]] = []
    new_aliases: list[dict[str, Any]] = []
    for concept in package.skills:
        skill_id = by_uri.get(concept.uri)
        if skill_id is None:
            target = curated.get(fold(concept.label))
            if target is None:
                target = next(
                    (
                        curated[fold(alt)]
                        for alt in concept.alternatives
                        if fold(alt) in curated and _contains(fold(concept.label), fold(alt))
                    ),
                    None,
                )
            if target is not None and taken_uris.get(target) is None:
                await conn.execute(
                    text("UPDATE skills SET esco_uri = :uri WHERE id = :id AND esco_uri IS NULL"),
                    {"uri": concept.uri, "id": target},
                )
                taken_uris[target] = concept.uri
                skill_id = target
                attached += 1
            elif fold(concept.label) in names or len(concept.label) > NAME_MAX:
                skipped += 1  # another concept of the same name was added first
                continue
            else:
                skill_id = uuid7()
                new_skills.append(
                    {
                        "id": skill_id,
                        "name": concept.label,
                        "category": _category(concept.kind),
                        "uri": concept.uri,
                    }
                )
                names.add(fold(concept.label))
                added += 1
            by_uri[concept.uri] = skill_id
        for spelling in (concept.label, *concept.alternatives):
            key = fold(spelling)
            if key in names or key in aliases or len(spelling) > NAME_MAX:
                continue  # a curated spelling (or one already read) is never taken over
            aliases.add(key)
            new_aliases.append({"alias": spelling, "skill_id": skill_id})
    await _many(
        conn,
        "INSERT INTO skills (id, name, category, source, esco_uri) "
        "VALUES (:id, :name, :category, 'esco', :uri)",
        new_skills,
    )
    await _many(
        conn,
        "INSERT INTO skill_aliases (alias, skill_id, source) VALUES (:alias, :skill_id, 'esco')",
        new_aliases,
    )

    existing = {
        (skill_id, related_id, kind)
        for skill_id, related_id, kind in await conn.execute(
            text("SELECT skill_id, related_id, kind FROM skill_relations")
        )
    }

    def links(pairs: Iterable[tuple[str, str]], kind: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for source, target in pairs:
            a, b = by_uri.get(source), by_uri.get(target)
            if a is None or b is None or a == b or (a, b, kind) in existing:
                continue
            existing.add((a, b, kind))
            out.append({"skill_id": a, "related_id": b, "kind": kind})
        return out

    related, broader = links(package.related, "related"), links(package.broader, "broader")
    await _many(
        conn,
        "INSERT INTO skill_relations (skill_id, related_id, kind, source) "
        "VALUES (:skill_id, :related_id, :kind, 'esco')",
        related + broader,
    )
    return ImportCounts(attached, added, len(new_aliases), len(related), len(broader), skipped)


async def import_esco_into_database(
    package: EscoPackage, settings: CoreSettings | None = None, database: str | None = None
) -> ImportCounts:
    """Imports `package` in one transaction on the admin role, as migrations run."""
    settings = settings or load_core_settings()
    engine = create_async_engine(settings.database_url("admin", database), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            return await import_package(conn, package)
    finally:
        await engine.dispose()
