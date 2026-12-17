"""Importing ESCO into the shared taxonomy (C8-36, ADR-0094): a concept that is a curated skill
attaches to it; the others are added after the curated skills; a curated spelling is never taken
over; relations are kept apart from the curated ones; a second import changes nothing."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.jobs.esco import import_package, read_package
from hirevion_core.jobs.taxonomy import relations, resolve_skills
from hirevion_core.jobs.taxonomy_data import curated_skills, fold

pytestmark = pytest.mark.db

FIXTURE = Path(__file__).parent.parent / "data" / "esco"


@pytest.fixture
async def cleanup(admin_engine: AsyncEngine) -> AsyncIterator[None]:
    """The taxonomy is shared by every test: the import is undone afterwards."""
    yield
    async with admin_engine.begin() as conn:  # as the runbook undoes an import
        await conn.execute(text("DELETE FROM skill_aliases WHERE source = 'esco'"))
        await conn.execute(text("DELETE FROM skill_relations WHERE source = 'esco'"))
        await conn.execute(text("DELETE FROM skills WHERE source = 'esco'"))
        await conn.execute(text("UPDATE skills SET esco_uri = NULL WHERE esco_uri IS NOT NULL"))
    curated = {fold(a) for skill in curated_skills() for a in skill.aliases}
    async with admin_engine.connect() as conn:
        left = (await conn.execute(text("SELECT alias FROM skill_aliases"))).scalars().all()
    assert {fold(alias) for alias in left} == curated


@pytest.mark.usefixtures("cleanup")
async def test_an_esco_package_joins_the_taxonomy(
    admin_engine: AsyncEngine, app_db: Database
) -> None:
    package = read_package(FIXTURE)
    async with admin_engine.begin() as conn:
        counts = await import_package(conn, package)
    # Python, Kubernetes and container orchestration are curated skills: attached, not added.
    assert (counts.attached, counts.added) == (3, 3)
    assert counts.related == 2  # the third names a concept the package doesn't have
    assert counts.broader == 0  # Kubernetes is already a kind of container orchestration

    async with app_db.unscoped() as session:
        found = await resolve_skills(
            session,
            [
                "Python (computer programming)",
                "python coding",
                "kubernetes administration",
                "orchestrate containers",
                "oversee budgets",
                "budget management",
                "tender preparation",
                "Data analysis",
            ],
        )
        names = [skill.name if skill else None for skill in found]
        assert names == [
            "Python",
            "Python",
            "Kubernetes",
            "Container orchestration",
            "manage budgets",
            # A curated spelling is never taken over by an ESCO concept.
            "Budgeting",
            "prepare tender documents",
            "Data analysis",
        ]
        budgets = found[4]
        assert budgets is not None and budgets.skill_id is not None
        links = await relations(session, [budgets.skill_id])
    assert [(link.target, link.kind, link.origin) for link in links] == [
        ("negotiate contracts", "related", "esco")
    ]

    async with admin_engine.connect() as conn:
        kubernetes_uri = await conn.scalar(
            text("SELECT esco_uri FROM skills WHERE name = 'Kubernetes'")
        )
        marked = await conn.scalar(text("SELECT count(*) FROM skill_aliases WHERE source = 'esco'"))
    assert kubernetes_uri == "http://data.europa.eu/esco/skill/test-kubernetes"
    # Each spelling it gave is marked, so syncing the curated files never drops one.
    assert marked == counts.aliases

    # Importing again changes nothing.
    async with admin_engine.begin() as conn:
        again = await import_package(conn, package)
    assert (again.attached, again.added, again.aliases, again.related) == (0, 0, 0, 0)
