"""The taxonomy in the database (C8-36, ADR-0094): synced from the curated files, with relations,
ESCO skills read after the curated ones, and versions read past."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.jobs.taxonomy import relations, resolve_skills, search_skills
from hirevion_core.jobs.taxonomy_data import curated_relations, curated_skills
from hirevion_core.models import Skill, SkillAlias

pytestmark = pytest.mark.db


async def test_common_skills_are_suggested_first(app_db: Database) -> None:
    """With 700 skills, a prefix matches many: the curated file's order (common skills first)
    decides among them, and a typo still finds the closest."""
    async with app_db.unscoped() as session:
        assert (await search_skills(session, "kube"))[0].name == "Kubernetes"
        assert (await search_skills(session, "py"))[0].name == "Python"
        assert (await search_skills(session, "spring"))[0].name == "Spring Framework"
        assert (await search_skills(session, "kubernets"))[0].name == "Kubernetes"
        positions = dict(
            (
                await session.execute(
                    select(Skill.name, Skill.position).where(
                        Skill.name.in_(["Python", "Kubernetes", "Kubeflow"])
                    )
                )
            ).all()
        )
    assert positions["Python"] < positions["Kubernetes"] < positions["Kubeflow"]


async def test_the_curated_files_are_synced(app_db: Database) -> None:
    async with app_db.unscoped() as session:
        count = await session.scalar(
            select(text("count(*)")).select_from(Skill).where(Skill.source == "curated")
        )
        assert count == len(curated_skills())
        spring = await session.scalar(
            select(Skill.name)
            .join(SkillAlias, SkillAlias.skill_id == Skill.id)
            .where(SkillAlias.alias == "spring")
        )
        assert spring == "Spring Framework"
        stored = (
            await session.execute(
                text("SELECT count(*) FROM skill_relations WHERE source = 'curated'")
            )
        ).scalar_one()
        assert stored == len(curated_relations())


async def test_relations_are_read_by_kind(app_db: Database) -> None:
    async with app_db.unscoped() as session:
        next_js, kubernetes = await resolve_skills(session, ["Next.js", "Kubernetes"])
        assert next_js is not None and kubernetes is not None
        found = await relations(session, [next_js.skill_id, kubernetes.skill_id])  # type: ignore[list-item]
    pairs = {(r.source, r.target, r.kind) for r in found}
    assert ("Next.js", "React", "implies") in pairs
    assert ("Kubernetes", "Container orchestration", "broader") in pairs
    assert all(r.origin == "curated" for r in found)


@pytest.fixture
async def esco_rows(admin_engine: AsyncEngine) -> AsyncIterator[None]:
    """An ESCO skill as an import leaves it, removed afterwards."""
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO skills (id, name, category, source, esco_uri) VALUES "
                "(gen_random_uuid(), 'manage budgets', 'skill', 'esco', 'urn:test:budgets')"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO skill_aliases (alias, skill_id) SELECT a, id FROM skills, "
                "unnest(ARRAY['oversee budgets', 'data analysis']) AS a "
                "WHERE esco_uri = 'urn:test:budgets'"
            )
        )
    yield
    async with admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM skills WHERE esco_uri = 'urn:test:budgets'"))


@pytest.mark.usefixtures("esco_rows")
async def test_curated_spellings_win_over_esco_ones(app_db: Database) -> None:
    async with app_db.unscoped() as session:
        oversee, analysis = await resolve_skills(session, ["Oversee budgets", "data analysis"])
    assert oversee is not None and oversee.name == "manage budgets"
    # An ESCO label that is a curated skill's own name never takes it over.
    assert analysis is not None and analysis.name == "Data analysis"


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("Java 17", "Java"),
        ("python 3.11", "Python"),
        ("React 18", "React"),
        ("Next.js 14", "Next.js"),
        ("Angular 2+", "Angular"),
        (".NET 6", ".NET"),
        ("C++17", "C++"),
        ("Vue 3", "Vue.js"),
        # The exact spelling wins over a version read off its end.
        ("ISO 27001", "ISO 27001"),
        ("Office 365", "Microsoft Office"),
        ("Web3", "Web3"),
        # Unknown, with or without a version: kept as written.
        ("Quantumlang 2", "Quantumlang 2"),
    ],
)
async def test_a_version_after_a_skill_names_the_skill(
    app_db: Database, written: str, read: str
) -> None:
    async with app_db.unscoped() as session:
        [found] = await resolve_skills(session, [written])
    assert found is not None and found.name == read
