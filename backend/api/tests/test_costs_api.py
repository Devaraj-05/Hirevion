"""What interviews cost over HTTP (audit Q161; ADR-0138): the parts, the averages, the file and
the currency. The figures themselves are tested in `core/tests/db/test_ai_costs.py`."""

from __future__ import annotations

import csv
import io
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai.costs import keep
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.recorder import Recorder
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiContext, Usage
from hirevion_core.db.session import Database

pytestmark = pytest.mark.db

RATE = {"code": "inr", "usd_rate": "90", "rate_date": "2026-12-01"}


@pytest.fixture
async def org(make_organization: Callable[[str], Awaitable[UUID]]) -> UUID:
    return await make_organization("Costs")


@pytest.fixture
async def interview(app_db: Database, make_completed_interview: Any, org: UUID) -> UUID:
    """A finished interview in which the interviewer spoke 2,000 characters."""
    scene = await make_completed_interview(org)
    recorder = Recorder(app_db, PriceBook.load(), AiSettings(profile="mock"))  # type: ignore[call-arg]
    said = AiContext(org, "interview.voice", input_refs={"interview_id": str(scene.interview_id)})
    await recorder.note(said, "tts", "deepgram", "aura-2-thalia-en", Usage(characters=2_000))
    async with app_db.tenant(org) as session:
        await keep(session, scene.interview_id, PriceBook.load(), datetime.now(UTC))
    return UUID(str(scene.interview_id))


@pytest.fixture
async def admin(signed_in: Any, make_user: Any, org: UUID) -> AsyncClient:
    client: AsyncClient = await signed_in(org, await make_user(org, roles=["org_admin"]))
    return client


async def test_an_administrator_sees_an_interviews_cost_part_by_part(
    admin: AsyncClient, interview: UUID
) -> None:
    page = (await admin.get(f"/api/v1/interviews/{interview}/cost")).json()
    voice = next(part for part in page["parts"] if part["part"] == "voice")
    assert (voice["quantity"], voice["unit"], voice["calls"]) == (2000, "characters", 1)
    assert voice["usd"] > 0 and voice["amount"] == pytest.approx(voice["usd"], abs=0.01)
    assert page["currency"] == {"code": "USD", "usd_rate": 1.0, "rate_date": None}
    assert page["usd"] == pytest.approx(sum(part["usd"] for part in page["parts"]), abs=1e-6)
    assert page["price_version"]


async def test_the_averages_and_the_file_follow_the_saved_currency(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID, interview: UUID
) -> None:
    dollars = (await admin.get("/api/v1/organization/costs")).json()
    assert dollars["interviews"] == 1 and len(dollars["rows"]) == 1
    saved = await admin.put("/api/v1/organization/costs/currency", json=RATE)
    assert saved.json() == {"code": "INR", "usd_rate": 90.0, "rate_date": "2026-12-01"}
    rupees = (await admin.get("/api/v1/organization/costs?months=3")).json()
    assert rupees["currency"]["code"] == "INR" and rupees["months"] == 3
    assert rupees["average"] == pytest.approx(dollars["average"] * 90, abs=1)
    exported = await admin.get("/api/v1/organization/costs/export")
    assert exported.headers["content-type"].startswith("text/csv")
    [row] = csv.DictReader(io.StringIO(exported.text.lstrip("\ufeff")))
    assert row["interview"] == "1"  # its number, as people see it: the first one there
    assert (row["currency"], row["rate_date"]) == ("INR", "2026-12-01")
    assert float(row["usd_voice"]) > 0
    async with admin_engine.connect() as conn:
        actions = await conn.scalars(
            text(
                "SELECT action FROM audit_logs WHERE organization_id = :org "
                "AND action LIKE 'costs.%' ORDER BY action"
            ),
            {"org": org},
        )
        assert actions.all() == ["costs.currency_changed", "costs.exported"]


@pytest.mark.parametrize(
    "wrong", [{"usd_rate": "0"}, {"rate_date": "2999-01-01"}, {"code": "rupee"}]
)
async def test_a_rate_that_makes_no_sense_is_refused(
    admin: AsyncClient, wrong: dict[str, str]
) -> None:
    refused = await admin.put("/api/v1/organization/costs/currency", json={**RATE, **wrong})
    assert refused.status_code == 422


async def test_another_organisation_finds_nothing(
    signed_in: Any, make_user: Any, make_organization: Any, interview: UUID
) -> None:
    other = await make_organization("Other")
    client: AsyncClient = await signed_in(other, await make_user(other, roles=["org_admin"]))
    assert (await client.get(f"/api/v1/interviews/{interview}/cost")).status_code == 404
    assert (await client.get("/api/v1/organization/costs")).json()["interviews"] == 0


async def test_a_recruiter_sees_no_costs(
    signed_in: Any, make_user: Any, org: UUID, interview: UUID
) -> None:
    client: AsyncClient = await signed_in(org, await make_user(org, roles=["recruiter"]))
    for path in (f"interviews/{interview}/cost", "organization/costs", "organization/costs/export"):
        assert (await client.get(f"/api/v1/{path}")).status_code == 403
