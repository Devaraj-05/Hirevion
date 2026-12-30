"""What interviews cost (C9, audit Q161; ADR-0138), for administrators (`admin.usage.view`):
one interview's cost part by part, the averages per job and month, and both as a file. The
currency they are shown in, and its rate, need `admin.ai.manage`."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.csv_export import csv_response
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.ai import costs
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import load_ai_settings

router = api_router(tags=["costs"])

ViewsCosts = Annotated[Principal, requires("admin.usage.view")]
SetsCurrency = Annotated[Principal, requires("admin.ai.manage")]
Months = Annotated[int, Query(ge=1, le=36)]


class CostCurrency(BaseModel):
    """What the costs are shown in: one US dollar is `usd_rate` of it, as of `rate_date`."""

    code: str
    usd_rate: float
    rate_date: date | None


class CostCurrencyBody(BaseModel):
    code: str = Field(min_length=3, max_length=3)
    usd_rate: Decimal = Field(gt=0)
    rate_date: date


class CostPart(BaseModel):
    part: Literal[
        "questions",
        "conversation",
        "voice",
        "hearing",
        "evaluation",
        "call",
        "recording",
        "storage",
    ]
    quantity: float
    """Measured, always."""
    unit: Literal["tokens", "characters", "minutes", "gb_months"]
    usd: float
    amount: float
    basis: Literal["priced", "estimated", "unpriced"]
    """`estimated`: some of the price isn't the vendor's own. `unpriced`: some of the calls have
    no price, and aren't in the amount."""
    calls: int
    unpriced_calls: int
    models: list[str]


class InterviewCostView(BaseModel):
    interview_id: UUID
    currency: CostCurrency
    usd: float
    amount: float
    estimated_amount: float
    unpriced_calls: int
    price_version: str
    parts: list[CostPart]


class JobMonthCost(BaseModel):
    month: str
    job_id: UUID
    number: int
    title: str
    interviews: int
    average: float
    total: float
    estimated: float
    unpriced_calls: int


class InterviewCosts(BaseModel):
    currency: CostCurrency
    months: int
    interviews: int
    average: float | None
    rows: list[JobMonthCost]


def _currency(currency: costs.Currency) -> CostCurrency:
    return CostCurrency(
        code=currency.code, usd_rate=float(currency.usd_rate), rate_date=currency.rate_date
    )


def _since(months: int, now: datetime) -> datetime:
    """The first day of the month that many months back, this one counted."""
    back = now.year * 12 + now.month - months
    return datetime(back // 12, back % 12 + 1, 1, tzinfo=UTC)


@router.get("/interviews/{interview_id}/cost")
async def get_interview_cost(
    interview_id: UUID, request: Request, principal: ViewsCosts
) -> InterviewCostView:
    """What the interview has cost up to now, part by part: what it used is measured; where a
    price is an estimate, or missing, the part says so."""
    async with own_tenant(request, principal) as session:
        costed = await costs.interview_cost(session, interview_id, PriceBook.of(load_ai_settings()))
        currency = await costs.currency_of(session, principal.organization_id)
    return InterviewCostView(
        interview_id=interview_id,
        currency=_currency(currency),
        usd=float(costed.usd),
        amount=currency.of(costed.usd),
        estimated_amount=currency.of(costed.estimated_usd),
        unpriced_calls=costed.unpriced_calls,
        price_version=costed.price_version,
        parts=[
            CostPart(**{**line.as_json(), "usd": float(line.usd)}, amount=currency.of(line.usd))
            for line in costed.lines
        ],
    )


@router.get("/organization/costs")
async def get_costs(
    request: Request, principal: ViewsCosts, months: Months = costs.MONTHS
) -> InterviewCosts:
    """The average cost of an interview, per job and month."""
    async with own_tenant(request, principal) as session:
        rows = await costs.by_job_and_month(session, _since(months, datetime.now(UTC)))
        currency = await costs.currency_of(session, principal.organization_id)
    interviews = sum(row["interviews"] for row in rows)
    total = sum(row["total_usd"] for row in rows)
    return InterviewCosts(
        currency=_currency(currency),
        months=months,
        interviews=interviews,
        average=currency.of(total / interviews) if interviews else None,
        rows=[
            JobMonthCost(
                month=row["month"],
                job_id=row["job_id"],
                number=row["number"],
                title=row["title"],
                interviews=row["interviews"],
                average=currency.of(row["average_usd"]),
                total=currency.of(row["total_usd"]),
                estimated=currency.of(row["estimated_usd"]),
                unpriced_calls=row["unpriced_calls"],
            )
            for row in rows
        ],
    )


@router.get("/organization/costs/export", response_class=Response)
async def export_costs(
    request: Request, principal: ViewsCosts, months: Months = costs.MONTHS
) -> Response:
    """Each interview's cost as a CSV file, with the price list and the exchange rate used. It
    names the interview and the job, never the candidate. Audited."""
    async with own_tenant(request, principal) as session:
        rows = await costs.each_interview(session, _since(months, datetime.now(UTC)))
        currency = await costs.currency_of(session, principal.organization_id)
        await record(
            session,
            principal.actor(request),
            "costs.exported",
            "organization",
            principal.organization_id,
            details={"months": months, "interviews": len(rows)},
        )
    header = ["interview", "started_at", "job", "job_title", "usd", "usd_estimated"]
    header += [f"usd_{part}" for part in costs.PARTS]
    header += [
        "calls_without_price",
        "price_version",
        "currency",
        "usd_rate",
        "rate_date",
        "amount",
    ]
    return csv_response(
        "interview-costs.csv",
        header,
        [
            [
                row["interview"],
                row["started_at"].isoformat(timespec="seconds"),
                row["job"],
                row["title"],
                row["usd"],
                row["estimated_usd"],
                *(row["parts"].get(part, 0) for part in costs.PARTS),
                row["unpriced_calls"],
                row["price_version"],
                currency.code,
                currency.usd_rate,
                currency.rate_date or "",
                currency.of(row["usd"]),
            ]
            for row in rows
        ],
    )


@router.put("/organization/costs/currency")
async def put_currency(
    body: CostCurrencyBody, request: Request, principal: SetsCurrency
) -> CostCurrency:
    """The currency costs are shown in, and what a US dollar was worth in it on a day; audited."""
    async with own_tenant(request, principal) as session:
        saved = await costs.set_currency(
            session,
            principal.actor(request),
            code=body.code.upper(),
            usd_rate=body.usd_rate,
            on=body.rate_date,
            today=datetime.now(UTC).date(),
        )
    return _currency(saved)
