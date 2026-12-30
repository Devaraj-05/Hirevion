"""Budgets that count everything (audit Q159) and what an interview costs (Q161); ADR-0138."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.ai import build_ai
from hirevion_core.ai.admin import budget as budget_view
from hirevion_core.ai.budget import AI_COST_METER, this_month, warn
from hirevion_core.ai.costs import (
    CostKeeper,
    by_job_and_month,
    currency_of,
    each_interview,
    interview_cost,
    keep,
    set_currency,
)
from hirevion_core.ai.mock import MOCK_PRICES
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.recorder import Recorder
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiBudgetExceeded, AiContext, Usage
from hirevion_core.db.session import Database

pytestmark = pytest.mark.db

SETTINGS = AiSettings(profile="mock", monthly_budget_usd=Decimal(10))  # type: ignore[call-arg]
BOOK = PriceBook(
    {
        "model": {"input_per_million_tokens": "1"},
        "guess": {"input_per_million_tokens": "1", "estimated": True},
        "ears": {"per_minute": "0.01"},
        "voice": {"per_thousand_characters": "0.05"},
    },
    services=PriceBook.load().services,
    version="test-1",
)


@pytest.fixture
async def org(make_organization: Callable[[str], Awaitable[UUID]]) -> UUID:
    return await make_organization("Costs")


def spends(db: Database, prices: PriceBook = BOOK) -> Callable[..., Awaitable[None]]:
    async def spend(
        org: UUID, usd: Decimal | int, purpose: str = "resume.parse", **of: Any
    ) -> None:
        usage = Usage(input_tokens=int(Decimal(usd) * 1_000_000))
        model = of.pop("model", "model")
        await Recorder(db, prices, SETTINGS)._record(
            AiContext(org, purpose, input_refs=of), "llm", "vendor", model, usage, None, 0.0, None
        )

    return spend


async def told(admin_engine: AsyncEngine, org: UUID) -> list[tuple[str, str]]:
    async with admin_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT payload->>'to', payload->'context'->>'percent' FROM outbox_events "
                "WHERE topic = 'mail' AND payload->>'template' = 'ai_budget' "
                "AND organization_id = :org ORDER BY id"
            ),
            {"org": org},
        )
        return [(row[0], row[1]) for row in rows]


async def test_an_interviews_speech_counts_against_the_budget_and_is_never_stopped(
    app_db: Database, org: UUID
) -> None:
    recorder = Recorder(app_db, BOOK, SETTINGS)
    # 200,000 characters at 0.05 for a thousand: ten dollars, the whole budget.
    context = AiContext(org, "interview.voice", input_refs={"interview_id": "x"})
    await recorder.note(context, "tts", "vendor", "voice", Usage(characters=200_000))

    async def answer() -> str:
        return "yes"

    async def ask(purpose: str) -> str:
        return await recorder.call(
            AiContext(org, purpose), "llm", "vendor", "model", answer, lambda _: Usage(), str
        )

    with pytest.raises(AiBudgetExceeded):
        await ask("resume.parse")
    for purpose in ("interview.analyze", "interview.follow_up"):
        assert await ask(purpose) == "yes"
    await recorder.note(context, "tts", "vendor", "voice", Usage(characters=1))


async def test_a_call_without_a_price_is_named_and_counts(
    app_db: Database, admin_engine: AsyncEngine, org: UUID
) -> None:
    spend = spends(app_db)
    await spend(org, 4, model="nobody-knows")
    await spend(org, 2, model="guess")
    async with app_db.tenant(org) as session:
        found = await this_month(session, org, SETTINGS, datetime.now(UTC))
        view = await budget_view(session, org, SETTINGS, datetime.now(UTC))
    assert found.spent == Decimal(6)  # the dearest rate in the book is 1, too
    assert (view["unpriced_calls"], view["assumed_usd"], view["estimated_usd"]) == (1, 4.0, 2.0)
    async with admin_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT model, cost_usd, cost_basis, price_version, assumed_usd "
                "FROM ai_invocations WHERE organization_id = :org ORDER BY model"
            ),
            {"org": org},
        )
        assert [tuple(row) for row in rows] == [
            ("guess", Decimal(2), "estimate", "test-1", None),
            ("nobody-knows", None, "unpriced", "test-1", Decimal(4)),
        ]
        health = (await conn.execute(text("SELECT * FROM operations_health()"))).mappings().one()
    assert health["unpriced_calls_day"] >= 1 and "nobody-knows" in health["unpriced_models"]


async def test_administrators_are_warned_once_at_each_share(
    app_db: Database, admin_engine: AsyncEngine, org: UUID, make_user: Any
) -> None:
    await make_user(org, email="admin@acme.example", roles=["org_admin"])
    await make_user(org, email="recruiter@acme.example", roles=["recruiter"])
    spend, recorder = spends(app_db), Recorder(app_db, BOOK, SETTINGS)
    expected: list[tuple[str, str]] = []
    for usd, percent in ((4, None), (1, "50"), (1, None), (2, "80")):
        await spend(org, usd)
        await recorder.ensure_budget(org)
        await recorder.ensure_budget(org)
        if percent:
            expected.append(("admin@acme.example", percent))
        assert await told(admin_engine, org) == expected
    await spend(org, 2)
    with pytest.raises(AiBudgetExceeded):
        await recorder.ensure_budget(org)
    expected.append(("admin@acme.example", "100"))
    assert await told(admin_engine, org) == expected
    # A raised budget warns anew, at the highest share reached and only that one.
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO quotas (organization_id, meter, period, limit_value) "
                "VALUES (:org, :meter, 'month', 12)"
            ),
            {"org": org, "meter": AI_COST_METER},
        )
    await recorder.ensure_budget(org)
    assert await told(admin_engine, org) == [*expected, ("admin@acme.example", "80")]


async def test_the_share_an_administrator_chose_takes_the_place_of_80(
    app_db: Database, admin_engine: AsyncEngine, org: UUID, make_user: Any
) -> None:
    await make_user(org, email="owner@acme.example", roles=["org_admin"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO organization_settings (organization_id, ai) "
                "VALUES (:org, '{\"budget_alert_percent\": 70}')"
            ),
            {"org": org},
        )
    await spends(app_db)(org, Decimal("7.5"))
    now = datetime.now(UTC)
    async with app_db.tenant(org) as session:
        assert await warn(session, org, await this_month(session, org, SETTINGS, now), now) == 70
    assert await told(admin_engine, org) == [("owner@acme.example", "70")]


async def files(admin_engine: AsyncEngine, scene: Any) -> None:
    """A gigabyte of screen recording and thirty recorded minutes of conversation."""
    async with admin_engine.begin() as conn:
        for track, source, size, duration in (
            ("screen-1", "desktop", 1024**3, 3_600_000),
            ("conversation-audio-1", "egress", 1, 1_800_000),
        ):
            await conn.execute(
                text(
                    "INSERT INTO recordings (id, organization_id, interview_id, track, source, "
                    "status, assembled_bytes, duration_ms) VALUES (gen_random_uuid(), :org, :iv, "
                    ":track, :source, 'assembled', :size, :duration)"
                ),
                {
                    "org": scene.organization_id,
                    "iv": scene.interview_id,
                    "track": track,
                    "source": source,
                    "size": size,
                    "duration": duration,
                },
            )


async def test_an_interviews_cost_is_what_it_used(
    app_db: Database, admin_engine: AsyncEngine, org: UUID, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(org)
    other = await make_completed_interview(org)
    interview, spend = str(scene.interview_id), spends(app_db)
    await spend(org, Decimal("0.02"), "questions.plan", interview_id=interview)
    await spend(org, Decimal("0.01"), "interview.analyze", interview_id=interview, model="guess")
    # The evaluator names the interview in its own way.
    await spend(org, Decimal("0.03"), "evaluation.question", interview=interview)
    await spend(org, 5, "questions.plan", interview_id=str(other.interview_id))
    await spend(org, 5, "resume.parse")
    recorder = Recorder(app_db, BOOK, SETTINGS)
    spoken = AiContext(org, "interview.voice", input_refs={"interview_id": interview})
    heard = AiContext(org, "interview.hearing", input_refs={"interview_id": interview})
    await recorder.note(spoken, "tts", "vendor", "voice", Usage(characters=4000))
    await recorder.note(heard, "stt", "vendor", "ears", Usage(audio_seconds=Decimal(1800)))
    await files(admin_engine, scene)

    async with app_db.tenant(org) as session:
        costed = await interview_cost(session, scene.interview_id, BOOK)
    parts = {line.part: line for line in costed.lines}
    assert {name: line.basis for name, line in parts.items()} == {
        "questions": "priced",
        "conversation": "estimated",
        "voice": "priced",
        "hearing": "priced",
        "evaluation": "priced",
        "call": "estimated",
        "recording": "estimated",
        "storage": "estimated",
    }
    assert float(parts["voice"].usd) == pytest.approx(0.20)
    assert float(parts["hearing"].usd) == pytest.approx(0.30)
    assert float(parts["hearing"].quantity) == pytest.approx(30)
    # An hour: two sides at 0.0005 a minute, and the interviewer at 0.01.
    assert float(parts["call"].quantity) == pytest.approx(120, abs=0.1)
    assert float(parts["call"].usd) == pytest.approx(0.66, abs=0.001)
    assert float(parts["recording"].usd) == pytest.approx(0.15)
    # A gigabyte for the 90 days the organisation keeps it.
    assert float(parts["storage"].usd) == pytest.approx(0.02 * 90 / 30.4375, abs=1e-6)
    assert float(costed.usd) == pytest.approx(sum(float(line.usd) for line in costed.lines))
    assert float(costed.estimated_usd) == pytest.approx(0.01 + 0.66 + 0.15 + 0.059138, abs=0.001)
    assert costed.price_version == "test-1"


async def test_the_cost_is_kept_when_the_files_are_gone(
    app_db: Database, admin_engine: AsyncEngine, org: UUID, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(org)
    await files(admin_engine, scene)
    now = datetime.now(UTC)
    async with app_db.tenant(org) as session:
        before = await keep(session, scene.interview_id, BOOK, now)
    async with admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM recordings WHERE organization_id = :o"), {"o": org})
    async with app_db.tenant(org) as session:
        after = await keep(session, scene.interview_id, BOOK, now)
    assert after.usd == before.usd and before.usd > 0


async def test_finished_interviews_are_costed_by_themselves_then_averaged(
    app_db: Database, admin_engine: AsyncEngine, org: UUID, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(org)
    running = await make_completed_interview(org, status="in_progress")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET ended_at = NULL, completed_at = NULL WHERE id = :id"),
            {"id": running.interview_id},
        )
    keeper, now = CostKeeper(app_db, BOOK), datetime.now(UTC)
    async with app_db.tenant(org) as session:
        assert list(await keeper.due(session, now)) == [scene.interview_id]
    await keeper.run_once(now)
    async with app_db.tenant(org) as session:
        assert list(await keeper.due(session, now)) == []
        # Its evaluation ran since: looked at again after an hour, for two days.
        assert list(await keeper.due(session, now + timedelta(hours=2))) == [scene.interview_id]
        assert list(await keeper.due(session, now + timedelta(days=3))) == [scene.interview_id]
    await keeper.run_once(now + timedelta(days=3))
    async with app_db.tenant(org) as session:
        assert list(await keeper.due(session, now + timedelta(days=9))) == []
        rows = await by_job_and_month(session, now - timedelta(days=40))
        each = await each_interview(session, now - timedelta(days=40))
    assert [(row["interviews"], row["job_id"]) for row in rows] == [(1, scene.hiring.job_id)]
    assert rows[0]["average_usd"] == pytest.approx(each[0]["usd"])
    assert each[0]["parts"].keys() >= {"call", "recording", "storage"}


async def test_another_organisation_sees_none_of_it(
    app_db: Database,
    org: UUID,
    make_organization: Callable[[str], Awaitable[UUID]],
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(org)
    async with app_db.tenant(org) as session:
        await keep(session, scene.interview_id, BOOK, datetime.now(UTC))
    async with app_db.tenant(await make_organization("Others")) as session:
        assert await by_job_and_month(session, datetime.now(UTC) - timedelta(days=40)) == []
        with pytest.raises(NotFound):
            await interview_cost(session, scene.interview_id, BOOK)


async def test_the_currency_is_the_administrators_own_with_its_date(
    app_db: Database, org: UUID, make_user: Any, audit_count: Any
) -> None:
    user = await make_user(org, roles=["org_admin"])
    actor = Actor(user_id=user, organization_id=org, permissions=frozenset())
    today = date(2026, 12, 23)
    async with app_db.tenant(org) as session:
        assert (await currency_of(session, org)).code == "USD"
        await set_currency(
            session, actor, code="INR", usd_rate=Decimal("90.5"), on=today, today=today
        )
    async with app_db.tenant(org) as session:
        found = await currency_of(session, org)
        assert (found.code, found.rate_date, found.of(Decimal(2))) == ("INR", today, 181.0)
        for bad in (
            {"code": "rupee"},
            {"usd_rate": Decimal(0)},
            {"on": today + timedelta(days=2)},
            {"code": "USD"},
        ):
            values: dict[str, Any] = {"code": "INR", "usd_rate": Decimal(90), "on": today, **bad}
            with pytest.raises(Invalid):
                await set_currency(session, actor, today=today, **values)
    assert await audit_count(org, "costs.currency_changed") == 1


async def test_a_mock_interviews_evaluation_belongs_to_its_cost(
    app_db: Database, org: UUID, make_completed_interview: Any
) -> None:
    """The real evaluation, with the mock AI: its calls are found by the interview they name."""
    from hirevion_core.evaluation.service import evaluate_interview

    scene = await make_completed_interview(org)
    ai = build_ai(SETTINGS, app_db, prices=MOCK_PRICES)
    assert await evaluate_interview(app_db, ai.llm, org, scene.interview_id) is not None
    async with app_db.tenant(org) as session:
        costed = await interview_cost(session, scene.interview_id, BOOK)
    evaluation = next(line for line in costed.lines if line.part == "evaluation")
    assert evaluation.calls >= 2 and evaluation.quantity > 0 and evaluation.usd > 0
