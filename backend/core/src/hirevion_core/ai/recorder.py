"""`Recorder`: the budget check and the record of every AI call (PRD §79, master plan §11).

Each call writes one `ai_invocations` row and its `usage_events` in a transaction of its own,
so money spent is recorded even when the caller's transaction later rolls back. A call is
refused before it reaches the vendor once the organisation's monthly AI spend has reached its
`ai.cost.usd` quota (or the configured default budget), unless it belongs to an interview that is
running (`ai/budget.py`). Each row says where its price comes from (`ai/prices.py`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from opentelemetry import trace

from hirevion_core.ai.budget import AI_COST_METER, LIVE_PURPOSES, Budget, this_month, warn
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiBudgetExceeded, AiContext, AiError, Service, Usage
from hirevion_core.db.session import Database
from hirevion_core.metering import record_usage
from hirevion_core.models import AiInvocation
from hirevion_core.observability import signals

log = logging.getLogger(__name__)

__all__ = ["AI_COST_METER", "Recorder"]


def _trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def _meters(
    service: Service, usage: Usage, cost: Decimal | None
) -> Iterator[tuple[str, Decimal, str]]:
    if usage.input_tokens:
        yield f"ai.{service}.input_tokens", Decimal(usage.input_tokens), "token"
    if usage.output_tokens:
        yield f"ai.{service}.output_tokens", Decimal(usage.output_tokens), "token"
    if usage.audio_seconds:
        yield f"ai.{service}.seconds", usage.audio_seconds, "second"
    if usage.characters:
        yield f"ai.{service}.characters", Decimal(usage.characters), "character"
    if cost:
        yield AI_COST_METER, cost, "usd"


class Recorder:
    def __init__(self, db: Database, prices: PriceBook, settings: AiSettings) -> None:
        self.db = db
        self.prices = prices
        self.settings = settings

    async def ensure_budget(self, organization_id: UUID) -> None:
        """Raise `AiBudgetExceeded` once this month's AI spend reaches the organisation's limit."""
        budget = await self._budget(organization_id)
        if budget.is_spent:
            raise AiBudgetExceeded(f"this month's AI budget of ${budget.limit} is spent")

    async def _budget(self, organization_id: UUID) -> Budget:
        """This month's budget, having told the administrators if a warning is due."""
        now = datetime.now(UTC)
        async with self.db.tenant(organization_id) as session:
            budget = await this_month(session, organization_id, self.settings, now)
        try:
            async with self.db.tenant(organization_id) as session:
                await warn(session, organization_id, budget, now)
        except Exception:  # an email that can't be written never stops the work
            log.exception("The AI budget warning of %s wasn't sent", organization_id)
        return budget

    async def _after_live(self, organization_id: UUID) -> None:
        """A running interview is never stopped, but what it spends is warned about."""
        try:
            await self._budget(organization_id)
        except Exception:
            log.exception("Reading the AI budget of %s failed", organization_id)

    async def call[R](
        self,
        ctx: AiContext,
        service: Service,
        provider: str,
        model: str,
        run: Callable[[], Awaitable[R]],
        usage: Callable[[R], Usage],
        output: Callable[[R], Any],
    ) -> R:
        """Check the budget, run the vendor call, and record it whether it worked or not."""
        live = ctx.purpose in LIVE_PURPOSES
        if not live:  # a running interview goes on, and a reply waits for no look at the budget
            await self.ensure_budget(ctx.organization_id)
        started = time.perf_counter()
        try:
            result = await run()
        except AiError as error:
            await self._record(
                ctx, service, provider, model, error.usage or Usage(), None, started, error.code
            )
            raise
        except Exception:
            await self._record(ctx, service, provider, model, Usage(), None, started, "internal")
            raise
        await self._record(
            ctx, service, provider, model, usage(result), output(result), started, None
        )
        return result

    async def note(
        self,
        ctx: AiContext,
        service: Service,
        provider: str,
        model: str,
        usage: Usage,
        output: Any = None,
        *,
        latency_ms: int = 0,
    ) -> None:
        """Records use that went to a vendor without passing through `call`: the live interview's
        speech, which streams through LiveKit's plugins."""
        started = time.perf_counter() - latency_ms / 1000
        await self._record(ctx, service, provider, model, usage, output, started, None)
        await self._after_live(ctx.organization_id)

    async def _record(
        self,
        ctx: AiContext,
        service: Service,
        provider: str,
        model: str,
        usage: Usage,
        output: Any,
        started: float,
        error_code: str | None,
    ) -> None:
        now = datetime.now(UTC)
        price = self.prices.price(
            model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            seconds=usage.audio_seconds,
            characters=usage.characters,
            on=now.date(),
        )
        cost = price.usd
        attributes: dict[str, Any] = {"model": model, "provider": provider}
        if price.basis == "unpriced":
            attributes["unpriced"] = True
            signals().ai_unpriced(provider)
            log.warning("No price for %s of %s (prices.yaml, HV_AI_PRICES)", model, provider)
        latency_ms = int((time.perf_counter() - started) * 1000)
        signals().ai_call(ctx.purpose, provider, ok=error_code is None, latency_ms=latency_ms)
        if usage.estimated:
            attributes["estimated"] = True
        try:
            async with self.db.tenant(ctx.organization_id) as session:
                session.add(
                    AiInvocation(
                        occurred_at=now,
                        organization_id=ctx.organization_id,
                        service=service,
                        purpose=ctx.purpose,
                        provider=provider,
                        model=model,
                        model_version=usage.model_version,
                        prompt_version=ctx.prompt_version,
                        rubric_version=ctx.rubric_version,
                        evaluation_version=ctx.evaluation_version,
                        input_refs=dict(ctx.input_refs),
                        output=output,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        audio_seconds=usage.audio_seconds,
                        characters=usage.characters,
                        latency_ms=latency_ms,
                        cost_usd=cost,
                        cost_basis=price.basis,
                        price_version=price.version,
                        assumed_usd=price.assumed_usd,
                        status="ok" if error_code is None else "error",
                        error_code=error_code,
                        trace_id=_trace_id(),
                    )
                )
                for meter, quantity, unit in _meters(service, usage, cost):
                    await record_usage(
                        session, ctx.organization_id, meter, quantity, unit, ctx.purpose, attributes
                    )
        except Exception:
            # The vendor call already happened; losing its record must not also lose its result.
            log.exception("Recording an AI %s call for %s failed", service, ctx.purpose)
