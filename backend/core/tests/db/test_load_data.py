"""`hv load-data` writes its rows with SQL of its own: they must still fit the tables (Q153)."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from hirevion_devcli.load_data import MARK, fill

pytestmark = pytest.mark.db


async def test_a_company_gets_the_people_and_interviews_asked_for(
    admin_engine: AsyncEngine,
) -> None:
    """In a transaction that is taken back, because `load_data` refuses to run twice."""
    async with AsyncSession(admin_engine) as session:
        word, org = await fill(session, 2, candidates=300, interviews=40)
        assert word == "load-02"

        async def count(table: str, where: str = "true") -> int:
            found = await session.scalar(
                text(f"SELECT count(*) FROM {table} WHERE organization_id = :org AND {where}"),  # noqa: S608 - fixed words
                {"org": org},
            )
            return int(found or 0)

        assert await count("jobs") == 3
        assert await count("candidates") == await count("applications") == 300
        # Nobody can ever be written to.
        assert await count("candidates", f"email NOT LIKE '%@{MARK}'") == 0
        assert await count("interviews") == await count("evaluations") == 40
        assert await count("screening_results") == 285  # every twentieth isn't scored yet
        assert await count("proctor_events") > 0
        assert await count("ai_invocations") >= 300
        await session.rollback()
