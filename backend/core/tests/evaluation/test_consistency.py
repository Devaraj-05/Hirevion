"""Scoring the same interviews again and again (ADR-0107)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from hirevion_core.ai.types import ChatMessage
from hirevion_core.evaluation import mockgrader
from hirevion_core.evaluation.consistency import (
    BANDS,
    ConsistencyThresholds,
    band,
    report_markdown,
    run_consistency,
    synthetic_interviews,
)
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.scoring import PURPOSE


def test_the_interviews_cover_every_kind_of_answer_and_some_have_code() -> None:
    interviews = synthetic_interviews()
    assert len(interviews) == 14 and all(len(item.questions) == 3 for item in interviews)
    assert sum(item.coding is not None for item in interviews) >= 4


def test_the_bands_are_the_reports() -> None:
    assert [band(score) for score in (10, 8, 7.99, 6, 4, 3.99, 0)] == [
        "strong",
        "strong",
        "good",
        "good",
        "mixed",
        "weak",
        "weak",
    ]
    assert [name for name, _ in BANDS] == ["strong", "good", "mixed", "weak"]


async def test_a_grader_that_never_wavers_has_no_spread() -> None:
    llm, recorder = offline_llm()
    run = await run_consistency(llm, runs=3, recorder_rows=recorder.rows)
    assert run.passed and set(run.metrics.values()) == {0.0}
    coding = sum(item.coding_points is not None for item in run.interviews)
    assert run.calls == 3 * (14 * 3 + coding)
    assert len(run.dimensions["correctness"]) == 14 * 3
    assert len(run.criteria["correctness"]) == coding
    text = report_markdown(run, "mock")
    assert "(mock, pipeline only)" in text and "mock/mock-llm" in text


async def test_a_grader_that_wavers_is_measured_and_blocked() -> None:
    """Every second call scores three points lower: the spread, the flips and the gate show it."""
    llm, _ = offline_llm()
    calls = 0

    def moody(messages: Sequence[ChatMessage]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        reply = mockgrader.grade_question(
            messages[0]["content"], json.loads(messages[-1]["content"])
        )
        if calls % 2 == 0:
            for value in reply.values():
                if isinstance(value, dict):
                    value["score"] = max(0.0, value["score"] - 3.0)
        return reply

    llm.scripted[PURPOSE] = moody
    [strong] = [item for item in synthetic_interviews() if item.id == "strong-2"]
    run = await run_consistency(llm, runs=4, interviews=[strong])
    [interview] = run.interviews
    assert interview.flipped and len(interview.bands) == 2
    assert run.metrics["flip_rate"] == 1.0
    assert run.metrics["dimension_spread_mean"] == 3.0
    assert interview.overall.spread >= 1.0 and interview.overall.deviation > 0
    assert not run.passed and any("flip_rate" in failure for failure in run.failures)
    text = report_markdown(run, "production")
    assert "**failed**" in text and "(flip)" in text and "(live model)" in text


async def test_the_limits_can_be_set_and_two_runs_are_the_least() -> None:
    llm, _ = offline_llm()
    strict = ConsistencyThresholds(overall_spread_mean=-0.1)
    run = await run_consistency(
        llm, runs=2, interviews=synthetic_interviews()[:1], thresholds=strict
    )
    assert run.failures == ["overall_spread_mean is 0.000, over -0.10"]
    with pytest.raises(ValueError, match="at least two"):
        await run_consistency(llm, runs=1)
