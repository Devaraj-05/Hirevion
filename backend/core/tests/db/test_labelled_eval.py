"""`hv eval-screening --labels` over the real reading and screening with stand-ins for the AI: two
labellers' sheets, one broken file, and nothing left in the database (Q30, ADR-0131)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.base import Base
from hirevion_core.db.session import Database
from hirevion_devcli.labelled_eval import evaluate, markdown, wipe
from hirevion_devcli.labelled_set import read_labels, read_set
from hirevion_devcli.synthetic_resumes import generate

pytestmark = pytest.mark.db

SET = """\
consent: These people don't exist.
jobs:
  backend:
    title: Backend Engineer
    experience_min: 2
    skills:
      - {name: Python, importance: required, mandatory: true}
      - {name: PostgreSQL, importance: required}
    responsibilities: [Build and run services]
"""


async def test_own_resumes_are_read_screened_compared_and_deleted(
    tmp_path: Path, admin_engine: AsyncEngine, migrated_database: str
) -> None:
    truths = [t for t in generate(tmp_path / "made", count=8, seed=3) if t.file[-3:] != "jpg"][:4]
    directory = tmp_path / "set"
    folder = directory / "resumes" / "backend"
    folder.mkdir(parents=True)
    (directory / "set.yaml").write_text(SET, encoding="utf-8")
    header = "job,file,category,must_haves_met,years,skills_shown,name,email,phone,companies\n"
    rows = []
    for truth in truths:
        (folder / truth.file).write_bytes((tmp_path / "made" / truth.file).read_bytes())
        shown = "; ".join({"Python", "PostgreSQL"} & set(truth.skills)) or "-"
        met = "yes" if "Python" in truth.skills else "no"
        rows.append(f"backend,{truth.file},good,{met},4,{shown},{truth.name},{truth.email},,")
    (folder / "broken.pdf").write_bytes(bytes(range(256)) * 8)
    rows.append("backend,broken.pdf,limited,no,,,,,,")
    (directory / "labels-1.csv").write_text(header + "\n".join(rows), encoding="utf-8")
    (directory / "labels-2.csv").write_text(header + rows[0], encoding="utf-8")

    async with admin_engine.connect() as conn:
        before = await conn.scalar(text("SELECT count(*) FROM organizations"))
    said: list[str] = []
    outcome = await evaluate(
        read_labels(read_set(directory)),
        live=False,
        database=migrated_database,
        log=said.append,
    )

    first = outcome.compared[0]
    assert first.labelled == 5 and first.unread == 1 and sum(outcome.refused.values()) == 1
    assert len(first.categories) + first.left_to_a_person == 4
    assert len(first.order["backend"]) == 4
    assert outcome.compared[1].labelled == 1 and len(outcome.people[0][2]) == 1
    assert not outcome.accuracy
    text_ = markdown(outcome)
    assert "This is not an accuracy result" in text_
    assert not any(truth.name in text_ or truth.file in text_ for truth in truths)

    # Nothing of the run is left, in any table.
    assert "deleted" in said[-1]
    async with admin_engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM organizations")) == before
        for table in Base.metadata.sorted_tables:
            if "organization_id" in table.c:
                left = await conn.scalar(
                    text(
                        f"SELECT count(*) FROM {table.name} t WHERE organization_id IS NOT NULL "  # noqa: S608
                        "AND NOT EXISTS (SELECT 1 FROM organizations o "
                        "WHERE o.id = t.organization_id)"
                    )
                )
                assert left == 0, table.name


async def test_only_an_evaluations_organisation_is_ever_wiped(
    make_organization: Any, admin_engine: AsyncEngine
) -> None:
    org = await make_organization("Acme")
    with pytest.raises(RuntimeError, match="evaluation"):
        await wipe(Database(admin_engine), org)
    async with admin_engine.connect() as conn:
        assert await conn.scalar(
            text("SELECT count(*) FROM organizations WHERE id = :o"), {"o": org}
        )
