"""AI configuration, usage and quotas (D5-3 SP-22; PRD §9, §79; ADR-0058).

- **What runs:** the profile and, as `build_ai` routes it, each route's provider and its fast
  and strong models (vision and page reading go with screening), the one embedding provider,
  the screening fallback and speech; set per deployment (ADR-0034), shown to administrators by
  name only (never a key).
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
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.access.platform import target_organization
from hirevion_core.ai.budget import (
    AI_COST_METER,
    COUNTED,
    DEFAULT_ALERT_PERCENT,
    alert_percent,
    month_start,
    this_month,
)
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import switch_tenant
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models import AiInvocation, Quota, UsageEvent
from hirevion_core.proctoring.admin import locked_settings

QUOTA_METERS = (AI_COST_METER, "ai.llm.input_tokens", "ai.llm.output_tokens", "storage.bytes")
MAX_QUOTA = Decimal("1000000000000")
__all__ = ["DEFAULT_ALERT_PERCENT", "month_start"]


def _models(settings: AiSettings, provider: str) -> dict[str, str]:
    """A provider's model names, as `openai_compat.endpoint` picks them (no key is touched)."""
    if provider == "openrouter":
        return {
            "fast": settings.openrouter_model_fast,
            "strong": settings.openrouter_model_strong,
            "embedding": settings.openrouter_embedding_model,
            "vision": settings.openrouter_vision_model,
        }
    if provider == "nemotron":
        return {
            "fast": settings.nemotron_model_fast,
            "strong": settings.nemotron_model_strong,
            "embedding": settings.nemotron_embedding_model,
            "vision": settings.nemotron_vision_model,
        }
    return {  # openai and gemini share the generic names
        "fast": settings.llm_model_fast,
        "strong": settings.llm_model_strong,
        "embedding": settings.embedding_model,
        "vision": settings.vision_model,
    }


def routes_view(settings: AiSettings) -> dict[str, Any]:
    """What serves each route by name, mirroring `hirevion_core.ai.build_ai` for the profile:
    `production` sends everything to OpenAI, `mock` calls nothing, `dev` (ADR-0034) sends
    screening (with vision and page reading) and interviews to their own providers and every
    vector to the one embedding provider. Keys are never read here."""
    if settings.profile == "mock":
        mock = {"provider": "mock", "fast": "mock", "strong": "mock"}
        return {
            "profile": "mock",
            "routes": {"screening": {**mock, "vision": "mock"}, "interview": mock},
            "embedding": {"provider": "mock", "model": "mock"},
            "screening_fallback": "none",
            "speech": {"stt": "mock", "tts": "mock"},
            "default_monthly_budget_usd": float(settings.monthly_budget_usd),
        }
    if settings.profile == "production":
        screening = interview = embedder = "openai"
        fallback = "none"
    else:
        screening = str(settings.screening_provider)
        interview = str(settings.interview_provider)
        embedder = str(settings.embedding_provider)
        choice = str(settings.screening_fallback)
        fallback = "none" if choice == screening else choice
    first, second = _models(settings, screening), _models(settings, interview)
    return {
        "profile": settings.profile,
        "routes": {
            "screening": {
                "provider": screening,
                "fast": first["fast"],
                "strong": first["strong"],
                "vision": first["vision"],
            },
            "interview": {
                "provider": interview,
                "fast": second["fast"],
                "strong": second["strong"],
            },
        },
        "embedding": {"provider": embedder, "model": _models(settings, embedder)["embedding"]},
        "screening_fallback": fallback,
        "speech": {"stt": settings.stt_model, "tts": settings.tts_voice},
        "default_monthly_budget_usd": float(settings.monthly_budget_usd),
    }


def _unpriced() -> Any:
    """Calls whose cost nobody knows, those from before each said so among them."""
    return func.count().filter(
        AiInvocation.cost_usd.is_(None),
        AiInvocation.status == "ok",
        AiInvocation.provider != "mock",
    )


def configured_models(settings: AiSettings) -> list[str]:
    """Every model this deployment may call, as `routes_view` names them."""
    view = routes_view(settings)
    if settings.profile == "mock":
        return []
    names = [
        route[tier] for route in view["routes"].values() for tier in route if tier != "provider"
    ]
    names += [view["embedding"]["model"], *view["speech"].values()]
    if view["screening_fallback"] != "none":
        spare = _models(settings, view["screening_fallback"])
        names += [spare["fast"], spare["strong"], spare["vision"]]
    return sorted(set(names))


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
            func.count().filter(AiInvocation.cost_basis == "estimate"),
            _unpriced(),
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
            # Why the cost isn't the vendor's own figure: an estimated price, or none at all.
            "estimated_calls": int(estimated),
            "unpriced_calls": int(unpriced),
            "models": sorted(m for m in models if m),
            "prompt_versions": sorted(v for v in versions if v),
        }
        for (
            purpose,
            calls,
            failures,
            p95,
            tokens_in,
            tokens_out,
            cost,
            estimated,
            unpriced,
            models,
            versions,
        ) in rows
    ]


async def budget(
    session: AsyncSession, organization_id: UUID, settings: AiSettings, now: datetime
) -> dict[str, Any]:
    """This month's AI budget, spend and the warning share. The spend holds a careful guess for the
    calls nobody has a price for (`assumed_usd`), and says how much rests on estimated prices."""
    found = await this_month(session, organization_id, settings, now)
    unpriced, assumed, estimated = (
        await session.execute(
            select(
                _unpriced(),
                func.coalesce(func.sum(AiInvocation.assumed_usd), 0),
                func.coalesce(
                    func.sum(AiInvocation.cost_usd).filter(AiInvocation.cost_basis == "estimate"), 0
                ),
            ).where(
                AiInvocation.organization_id == organization_id,
                AiInvocation.occurred_at >= month_start(now),
            )
        )
    ).one()
    alert = await alert_percent(session, organization_id)
    return {
        "budget_usd": float(found.limit),
        "set_by_platform": found.set_by_platform,
        "spent_usd": round(float(found.spent), 4),
        "alert_percent": alert,
        "alert": found.percent >= alert,
        "spent_up": found.is_spent,
        "estimated_usd": round(float(estimated), 4),
        "unpriced_calls": int(unpriced),
        "assumed_usd": round(float(assumed), 4),
        "without_price": PriceBook.of(settings).without_price(configured_models(settings)),
    }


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
    # The AI spend is counted per call (ai_invocations), both months, as the AI page counts it.
    spent_now, spent_before = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(COUNTED).filter(AiInvocation.occurred_at >= this_month),
                    0,
                ),
                func.coalesce(
                    func.sum(COUNTED).filter(AiInvocation.occurred_at < this_month),
                    0,
                ),
            ).where(AiInvocation.occurred_at >= last_month)
        )
    ).one()
    if AI_COST_METER in meters or spent_now or spent_before:
        entry = meters.setdefault(AI_COST_METER, {"meter": AI_COST_METER})
        entry.update(
            unit="usd",
            this_month=round(float(spent_now or 0), 4),
            last_month=round(float(spent_before or 0), 4),
        )
    for entry in meters.values():
        entry.setdefault("limit", None)
        entry["used_percent"] = used_percent(entry["this_month"], entry["limit"])
    return {"month": this_month.date().isoformat(), "meters": list(meters.values())}


def used_percent(used: float, limit: float | None) -> float | None:
    """The share of a limit used; a limit of zero is all used once anything is."""
    if limit is None:
        return None
    if limit == 0:
        return 100.0 if used > 0 else 0.0
    return round(used * 100 / limit, 1)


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
    await target_organization(session, organization_id)  # refuses the platform, 404 if none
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
