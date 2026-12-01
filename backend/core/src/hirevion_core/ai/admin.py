"""AI configuration, usage and quotas (D5-3 SP-22; PRD §9, §79; ADR-0058).

- **What runs:** the profile and, per route (screening, interview), the provider and its fast,
  strong, embedding and vision models, with speech; set per deployment (ADR-0034), shown to
  administrators by name only (never a key).
- **What was used:** per AI purpose over a window, the calls, failures, the 95th-percentile
  latency, tokens and cost, with the models and prompt versions actually used (every call is in
  `ai_invocations`, PRD §79).
- **The organisation's settings:** the share of its monthly AI budget at which administrators
  are warned. Changes are audited ("AI configuration changed", PRD §97).
- **Quotas:** the platform sets each organisation's limits, e.g. the monthly AI budget
  (`ai.cost.usd`), in that organisation's tenant; both chains record it.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.ai.recorder import AI_COST_METER
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import switch_tenant
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models import AiInvocation, Quota, UsageEvent
from hirevion_core.proctoring.admin import locked_settings

DEFAULT_ALERT_PERCENT = 80
QUOTA_METERS = (AI_COST_METER, "ai.llm.input_tokens", "ai.llm.output_tokens", "storage.bytes")
MAX_QUOTA = Decimal("1000000000000")


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def routes_view(settings: AiSettings) -> dict[str, Any]:
    """The profile and what serves each route, by name. Keys are never read here."""

    def provider(name: str) -> dict[str, str | None]:
        if name == "openrouter":
            return {
                "provider": "openrouter",
                "fast": settings.openrouter_model_fast,
                "strong": settings.openrouter_model_strong,
                "embedding": settings.openrouter_embedding_model,
                "vision": settings.openrouter_vision_model,
            }
        if name == "nemotron":
            return {
                "provider": "nemotron",
                "fast": settings.nemotron_model_fast,
                "strong": settings.nemotron_model_strong,
                "embedding": settings.nemotron_embedding_model,
                "vision": settings.nemotron_vision_model,
            }
        return {
            "provider": name,
            "fast": settings.llm_model_fast,
            "strong": settings.llm_model_strong,
            "embedding": settings.embedding_model,
            "vision": settings.vision_model,
        }

    return {
        "profile": settings.profile,
        "routes": {
            "screening": provider(str(settings.screening_provider)),
            "interview": provider(str(settings.interview_provider)),
        },
        "screening_fallback": str(settings.screening_fallback),
        "speech": {"stt": settings.stt_model, "tts": settings.tts_voice},
        "default_monthly_budget_usd": float(settings.monthly_budget_usd),
    }


async def usage_by_purpose(session: AsyncSession, since: datetime) -> list[dict[str, Any]]:
    """Per purpose since `since`: calls, failures, p95 latency, tokens, cost, models and
    prompt versions used (the tenant's own calls: row-level security)."""
    rows = await session.execute(
        select(
            AiInvocation.purpose,
            func.count(),
            func.count().filter(AiInvocation.status != "ok"),
            func.percentile_cont(0.95).within_group(AiInvocation.latency_ms),
            func.coalesce(func.sum(AiInvocation.input_tokens), 0),
            func.coalesce(func.sum(AiInvocation.output_tokens), 0),
            func.coalesce(func.sum(AiInvocation.cost_usd), 0),
            func.array_agg(func.distinct(AiInvocation.model)),
            func.array_agg(func.distinct(AiInvocation.prompt_version)),
        )
        .where(AiInvocation.occurred_at >= since)
        .group_by(AiInvocation.purpose)
        .order_by(func.count().desc(), AiInvocation.purpose)
    )
    return [
        {
            "purpose": purpose,
            "calls": int(calls),
            "failures": int(failures),
            "p95_latency_ms": None if p95 is None else round(float(p95)),
            "input_tokens": int(tokens_in),
            "output_tokens": int(tokens_out),
            "cost_usd": round(float(cost), 4),
            "models": sorted(m for m in models if m),
            "prompt_versions": sorted(v for v in versions if v),
        }
        for purpose, calls, failures, p95, tokens_in, tokens_out, cost, models, versions in rows
    ]


async def budget(
    session: AsyncSession, organization_id: UUID, settings: AiSettings, now: datetime
) -> dict[str, Any]:
    """This month's AI budget, spend and the warning share."""
    limit = await session.scalar(
        select(Quota.limit_value).where(
            Quota.organization_id == organization_id,
            Quota.meter == AI_COST_METER,
            Quota.period == "month",
        )
    )
    spent = await session.scalar(
        select(func.coalesce(func.sum(AiInvocation.cost_usd), 0)).where(
            AiInvocation.organization_id == organization_id,
            AiInvocation.occurred_at >= month_start(now),
        )
    )
    cap = Decimal(settings.monthly_budget_usd if limit is None else limit)
    alert = await alert_percent(session, organization_id)
    used = (Decimal(spent or 0) / cap) if cap > 0 else Decimal(1)
    return {
        "budget_usd": float(cap),
        "set_by_platform": limit is not None,
        "spent_usd": round(float(spent or 0), 4),
        "alert_percent": alert,
        "alert": used * 100 >= alert,
    }


async def alert_percent(session: AsyncSession, organization_id: UUID) -> int:
    from hirevion_core.models import OrganizationSettings

    row = await session.get(OrganizationSettings, organization_id)
    value = (row.ai if row is not None else {}).get("budget_alert_percent")
    return (
        value if isinstance(value, int) and not isinstance(value, bool) else DEFAULT_ALERT_PERCENT
    )


async def set_ai_settings(
    session: AsyncSession, actor: Actor, *, budget_alert_percent: int
) -> dict[str, Any]:
    if isinstance(budget_alert_percent, bool) or not 1 <= budget_alert_percent <= 100:
        raise Invalid("percent", "Give a share from 1 to 100", field="budget_alert_percent")
    row = await locked_settings(session, actor.organization_id)
    before = dict(row.ai or {})
    after = {**before, "budget_alert_percent": budget_alert_percent}
    row.ai, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "ai.configuration_changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": after},
    )
    return after


async def usage_summary(
    session: AsyncSession, organization_id: UUID, now: datetime
) -> dict[str, Any]:
    """Each meter this month and last, against the organisation's quotas."""
    this_month = month_start(now)
    last_month = month_start(this_month - timedelta(days=1))
    rows = await session.execute(
        select(
            UsageEvent.meter,
            UsageEvent.unit,
            func.coalesce(
                func.sum(UsageEvent.quantity).filter(UsageEvent.occurred_at >= this_month), 0
            ),
            func.coalesce(
                func.sum(UsageEvent.quantity).filter(
                    UsageEvent.occurred_at >= last_month, UsageEvent.occurred_at < this_month
                ),
                0,
            ),
        )
        .where(UsageEvent.occurred_at >= last_month)
        .group_by(UsageEvent.meter, UsageEvent.unit)
        .order_by(UsageEvent.meter)
    )
    meters: dict[str, dict[str, Any]] = {
        meter: {
            "meter": meter,
            "unit": unit,
            "this_month": float(now_q),
            "last_month": float(prev_q),
        }
        for meter, unit, now_q, prev_q in rows
    }
    quotas = (
        await session.scalars(select(Quota).where(Quota.organization_id == organization_id))
    ).all()
    for quota in quotas:
        entry = meters.setdefault(
            quota.meter,
            {"meter": quota.meter, "unit": "", "this_month": 0.0, "last_month": 0.0},
        )
        entry["limit"] = float(quota.limit_value)
    # The AI budget is spent per call (ai_invocations), whatever the usage meters say.
    if AI_COST_METER in meters or quotas:
        spent = await session.scalar(
            select(func.coalesce(func.sum(AiInvocation.cost_usd), 0)).where(
                AiInvocation.occurred_at >= this_month
            )
        )
        meters.setdefault(
            AI_COST_METER,
            {"meter": AI_COST_METER, "unit": "usd", "this_month": 0.0, "last_month": 0.0},
        )["this_month"] = round(float(spent or 0), 4)
    for entry in meters.values():
        limit = entry.get("limit")
        entry["used_percent"] = (
            None if not limit else round(entry["this_month"] * 100 / float(limit), 1)
        )
        entry.setdefault("limit", None)
    return {"month": this_month.date().isoformat(), "meters": list(meters.values())}


async def set_quotas(
    session: AsyncSession,
    actor: Actor,
    organization_id: UUID,
    limits: Mapping[str, Decimal | None],
) -> dict[str, float]:
    """The platform sets an organisation's monthly limits (None removes one); recorded in the
    organisation's chain and the platform's. Runs in the organisation's tenant, then returns."""
    unknown = sorted(set(limits) - set(QUOTA_METERS))
    if unknown:
        raise Invalid("meter", f"Unknown meter: {unknown[0][:40]}", field=unknown[0])
    for meter, limit in limits.items():
        if limit is not None and not Decimal(0) <= Decimal(limit) <= MAX_QUOTA:
            raise Invalid("limit", "A limit is zero or more", field=meter)
    await switch_tenant(session, organization_id)
    for meter, limit in limits.items():
        if limit is None:
            existing = await session.get(Quota, (organization_id, meter, "month"))
            if existing is not None:
                await session.delete(existing)
            continue
        await session.execute(
            pg_insert(Quota)
            .values(organization_id=organization_id, meter=meter, period="month", limit_value=limit)
            .on_conflict_do_update(
                index_elements=["organization_id", "meter", "period"],
                set_={"limit_value": limit, "updated_at": func.now()},
            )
        )
    await session.flush()
    stored = {
        quota.meter: float(quota.limit_value)
        for quota in (
            await session.scalars(select(Quota).where(Quota.organization_id == organization_id))
        ).all()
    }
    details = {"limits": {k: (None if v is None else str(v)) for k, v in limits.items()}}
    await record(
        session,
        actor,
        "platform.quotas_changed",
        "organization",
        organization_id,
        organization_id=organization_id,
        details={**details, "via": "platform"},
    )
    await switch_tenant(session, PLATFORM_ORGANIZATION_ID)
    await record(
        session, actor, "platform.quotas_changed", "organization", organization_id, details=details
    )
    return stored
