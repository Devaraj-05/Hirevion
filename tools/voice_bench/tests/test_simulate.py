"""The reply path's budgets hold when the vendors are slow (product audit Q22, ADR-0113)."""

from __future__ import annotations

import random

import pytest

from hirevion_core.engine import pace
from hirevion_voice_bench import simulate
from hirevion_voice_bench.delays import Delays, draw
from hirevion_voice_bench.simulate import BEFORE, NOW, reply, show, table

SLOW = Delays(transcript=2.5, connection=0.4, analysis=6.0, follow_up=6.0)
QUICK = Delays(transcript=0.3, connection=0.2, analysis=0.1, follow_up=0.1)


async def test_a_slow_vendor_no_longer_holds_up_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    now = (await reply(SLOW, NOW)).seconds
    assert now["first_sound"] <= pace.BUDGETS["first_sound"]
    assert now["analysis"] == pytest.approx(pace.ANALYSIS_SECONDS, abs=0.3)
    assert now["thinking"] <= pace.BUDGETS["thinking"]


async def test_a_quick_vendor_is_as_quick_as_before_or_quicker() -> None:
    before, now = (await reply(QUICK, BEFORE)).seconds, (await reply(QUICK, NOW)).seconds
    assert now["first_sound"] == pytest.approx(before["first_sound"], abs=0.15)
    assert now["analysis"] < before["analysis"]  # the connection was open already


def test_the_same_seed_draws_the_same_delays() -> None:
    first, second = random.Random(3), random.Random(3)  # noqa: S311 - delays, not secrets
    assert draw(first) == draw(second)


def test_the_report_says_it_is_simulated_and_whether_the_budgets_hold() -> None:
    fast = simulate.Reply({"stt": 0.6, "first_sound": 1.1, "analysis": 1.0, "thinking": 1.0})
    slow = simulate.Reply({"stt": 6.0, "first_sound": 6.1, "analysis": 4.0, "thinking": 7.0})
    lines: list[str] = []
    assert show(table([slow], [fast]), 1, lines.append)
    assert "SIMULATED" in lines[0] and "first_sound" in "".join(lines)
    assert not show(table([fast], [slow]), 1, lines.append)
