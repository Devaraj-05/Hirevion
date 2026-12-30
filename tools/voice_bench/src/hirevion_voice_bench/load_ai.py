"""The mock AI with a real model's delays, for `hv load-interviews` (audit Q154). It answers what
the mock always answers; only the time is added, drawn from what the live run of 2026-11-15
measured (`delays.draw`: about a second, and one call in twenty stalls for 4 to 9)."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from typing import Any

from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiContext
from hirevion_core.db.session import Database
from hirevion_core.engine import analysis, followups

from .delays import draw


class SlowRecorder:
    """The recorder of AI calls, with the vendor's time added to each call. The time is inside
    what is recorded, so `ai_invocations` shows it as it would show a vendor's."""

    def __init__(self, inner: Any, rng: random.Random) -> None:
        self._inner = inner
        self._rng = rng

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def seconds(self, purpose: str) -> float:
        drawn = draw(self._rng)
        if purpose == followups.PURPOSE:
            return 0.8 if drawn.follow_up is None else drawn.follow_up
        return drawn.analysis if purpose == analysis.PURPOSE else 1.0

    async def call(
        self,
        ctx: AiContext,
        service: Any,
        provider: str,
        model: str,
        run: Callable[[], Awaitable[Any]],
        *rest: Any,
    ) -> Any:
        async def later() -> Any:
            await asyncio.sleep(self.seconds(ctx.purpose))
            return await run()

        return await self._inner.call(ctx, service, provider, model, later, *rest)


def slow_ai(settings: AiSettings, db: Database, rng: random.Random | None = None) -> AiServices:
    """`build_ai` on the mock profile, as slow as a real vendor."""
    if settings.profile != "mock":
        raise RuntimeError("a load test never calls a real AI vendor: HV_AI_PROFILE must be mock")
    ai = build_ai(settings, db)
    if not isinstance(ai.llm, MockLLM):
        raise TypeError("the stand-in takes the mock AI's place")
    ai.llm.recorder = SlowRecorder(ai.llm.recorder, rng or random.Random())  # type: ignore[assignment]  # noqa: S311
    return ai
