"""AI configuration, usage and quotas (D5-3 SP-22; ADR-0058).

- The organisation's AI page: `admin.ai.manage` (what runs, what was used, the budget, the
  warning share it sets).
- The organisation's usage against its quotas: `admin.usage.view`.
- The platform's AI view (what every organisation's calls run on): `platform.ai.manage`.
- An organisation's quotas, set by the platform: `platform.organizations.manage`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.access.platform import target_organization
from hirevion_core.ai import admin
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.ai.vectors import configured
from hirevion_core.db.session import switch_tenant
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.screening import rebuild

router = api_router(tags=["ai-admin"])

ManagesAi = Annotated[Principal, requires("admin.ai.manage")]
ViewsUsage = Annotated[Principal, requires("admin.usage.view")]
ManagesPlatformAi = Annotated[Principal, requires("platform.ai.manage")]
ManagesOrganizations = Annotated[Principal, requires("platform.organizations.manage")]

WINDOW_DAYS = 30


class Purpose(BaseModel):
    purpose: str
    calls: int
    failures: int
    p95_latency_ms: int | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    estimated_calls: int
    """Calls whose price is an estimate: the vendor publishes none."""
    unpriced_calls: int
    """Calls nobody has a price for: they are not in the cost."""
    models: list[str]
    prompt_versions: list[str]


class Budget(BaseModel):
    budget_usd: float
    set_by_platform: bool
    spent_usd: float
    """Everything that counts: the calls' costs, and `assumed_usd` for those without a price."""
    alert_percent: int
    alert: bool
    spent_up: bool
    """New AI work waits. A running interview goes on."""
    estimated_usd: float
    unpriced_calls: int
    assumed_usd: float
    without_price: list[str]
    """Models this deployment uses that nobody gave a price (HV_AI_PRICES)."""


class AiConfiguration(BaseModel):
    profile: str
    # screening: provider, fast, strong, vision (vision and page reading go with screening);
    # interview: provider, fast, strong.
    routes: dict[str, dict[str, str]]
    # Every stored vector comes from this one provider (ADR-0034): provider, model.
    embedding: dict[str, str]
    screening_fallback: str
    speech: dict[str, str]
    default_monthly_budget_usd: float


class Vectors(BaseModel):
    """The organisation's stored vectors, which matching compares (ADR-0134)."""

    model: str
    """The model every new vector comes from."""
    dimensions: int
    vectors: int
    of_another_model: int
    """Still of an earlier model: compared with nothing until they are made again."""
    status: Literal["current", "rebuilding", "waiting"]
    reason: Literal["budget-exceeded", "ai-unavailable"] | None
    """Why the rebuild waits."""
    total: int
    done: int
    refused: int
    """What the AI wouldn't take: these keep their earlier vector."""
    cost_usd: float
    estimated_usd: float | None
    started_at: datetime | None
    finished_at: datetime | None


class AiPage(BaseModel):
    configuration: AiConfiguration
    budget: Budget
    purposes: list[Purpose]
    window_days: int
    vectors: Vectors


class AiSettingsBody(BaseModel):
    budget_alert_percent: int = Field(ge=1, le=100)


class Meter(BaseModel):
    meter: str
    unit: str
    this_month: float
    last_month: float
    limit: float | None
    used_percent: float | None


class Usage(BaseModel):
    month: str
    meters: list[Meter]


class QuotaBody(BaseModel):
    """Monthly limits by meter; null removes a limit."""

    limits: dict[str, Decimal | None]


@router.get("/organization/ai")
async def get_ai(request: Request, principal: ManagesAi) -> AiPage:
    """What the organisation's AI calls run on, what they used in the last 30 days (per
    purpose, with the models and prompt versions), and this month's budget."""
    settings = load_ai_settings()
    now = datetime.now(UTC)
    async with own_tenant(request, principal) as session:
        purposes = await admin.usage_by_purpose(session, now - timedelta(days=WINDOW_DAYS))
        budget = await admin.budget(session, principal.organization_id, settings, now)
        vectors = await rebuild.state(session, rebuild.Target(*configured(settings)))
    return AiPage(
        configuration=AiConfiguration(**admin.routes_view(settings)),
        budget=Budget(**budget),
        purposes=[Purpose(**p) for p in purposes],
        window_days=WINDOW_DAYS,
        vectors=Vectors(**vectors),
    )


@router.put("/organization/ai")
async def put_ai(body: AiSettingsBody, request: Request, principal: ManagesAi) -> AiSettingsBody:
    """The share of the monthly AI budget at which administrators are warned; audited."""
    async with own_tenant(request, principal) as session:
        saved = await admin.set_ai_settings(
            session, principal.actor(request), budget_alert_percent=body.budget_alert_percent
        )
    return AiSettingsBody(budget_alert_percent=saved["budget_alert_percent"])


@router.get("/organization/usage")
async def get_usage(request: Request, principal: ViewsUsage) -> Usage:
    """Each meter this month and last, against the organisation's quotas."""
    async with own_tenant(request, principal) as session:
        summary = await admin.usage_summary(session, principal.organization_id, datetime.now(UTC))
    return Usage(month=summary["month"], meters=[Meter(**m) for m in summary["meters"]])


@router.get("/platform/ai")
async def get_platform_ai(principal: ManagesPlatformAi) -> AiConfiguration:
    """What every organisation's AI calls run on (set per deployment, ADR-0034)."""
    return AiConfiguration(**admin.routes_view(load_ai_settings()))


@router.get("/platform/organizations/{organization_id}/quotas")
async def get_quotas(
    organization_id: UUID, request: Request, principal: ManagesOrganizations
) -> Usage:
    async with own_tenant(request, principal) as session:
        await target_organization(session, organization_id)  # refuses the platform, 404 if none
        summary = await admin.usage_summary(session, organization_id, datetime.now(UTC))
        await switch_tenant(session, PLATFORM_ORGANIZATION_ID)
    return Usage(month=summary["month"], meters=[Meter(**m) for m in summary["meters"]])


@router.put("/platform/organizations/{organization_id}/quotas")
async def put_quotas(
    organization_id: UUID, body: QuotaBody, request: Request, principal: ManagesOrganizations
) -> dict[str, Any]:
    """Sets the organisation's monthly limits; recorded in its audit chain and the platform's."""
    async with own_tenant(request, principal) as session:
        stored = await admin.set_quotas(
            session, principal.actor(request), organization_id, body.limits
        )
    return {"limits": stored}
