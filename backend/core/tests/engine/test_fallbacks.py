"""When the live model can't judge an answer or word a follow-up (ADR-0106; product audit Q62 and
Q53): what stands in for it is cautious, says that it is rough, and a provider that is down isn't
waited for turn after turn."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.ai.types import AiUnavailable, LlmResult
from hirevion_core.engine.analysis import ROUGH_CAP, AnswerAnalysis, AnswerAnalyzer
from hirevion_core.engine.breaker import Breaker
from hirevion_core.engine.followups import FollowUpGenerator, FollowUpPlan, FollowUpText

from .factory import CONCEPTS, PARTIAL, STRONG, WEAK
from .test_components import asked

STUFFED = [
    # Every expected word, and nothing said about any of them.
    ", ".join([*CONCEPTS, "connections", "database", "workers", "threads", "performance"] * 3),
    "So connection reuse. Maximum pool size. Wait timeout. Connections. Workers. Reuse. Pool "
    "size. Timeout. Database. Threads. Performance. Scaling. Production. Monitoring. Metrics.",
]


async def judge(answer: str, llm: Any = None, breaker: Breaker | None = None) -> Any:
    analyzer = AnswerAnalyzer(llm, breaker=breaker)
    return await analyzer.analyze(uuid4(), uuid4(), asked(), answer)


@pytest.mark.parametrize("answer", STUFFED)
async def test_a_list_of_the_right_words_is_not_a_strong_answer(answer: str) -> None:
    judged = await judge(answer)
    assert judged.analysis.quality == "weak" and judged.analysis.correctness <= 0.25
    # Naming a thing isn't explaining it: everything is still there to ask about.
    assert judged.analysis.missing_concepts == list(CONCEPTS)


async def test_the_same_ideas_in_other_words_count() -> None:
    judged = await judge(
        "We keep the connections we have already opened and hand them out again, because opening "
        "a new one takes several round trips. The pool has an upper limit, so that the database "
        "isn't flooded, and when all of them are busy the caller waits up to a deadline and then "
        "fails quickly instead of hanging."
    )
    assert judged.analysis.quality == "strong"


async def test_words_alone_never_prove_an_answer() -> None:
    strong = await judge(STRONG)
    assert strong.source == "heuristic" and strong.analysis.quality == "strong"
    measures = (
        strong.analysis.correctness,
        strong.analysis.completeness,
        strong.analysis.depth,
    )
    assert max(measures) <= ROUGH_CAP < 1
    assert (await judge(PARTIAL)).analysis.quality == "partial"
    assert (await judge(WEAK)).analysis.quality == "weak"


class Model:
    """A provider that is down until `up`, counting what it was asked."""

    def __init__(self) -> None:
        self.up = False
        self.calls = 0

    async def complete(self, *_: Any, **__: Any) -> Any:
        self.calls += 1
        if not self.up:
            raise AiUnavailable("down")
        analysis = AnswerAnalysis(correctness=1, completeness=1, depth=1, quality="strong")
        return LlmResult(analysis, "m", 1, 1)


async def test_a_provider_that_is_down_is_left_alone_and_then_tried_again() -> None:
    now = [0.0]
    model, breaker = Model(), Breaker(3, 60, clock=lambda: now[0])
    for _ in range(5):
        assert (await judge(STRONG, model, breaker)).source == "heuristic"
    assert model.calls == 3  # after three failures nobody waits for it
    assert breaker.change() == "unavailable" and breaker.change() is None  # said once
    now[0] = 61
    await judge(STRONG, model, breaker)
    await judge(STRONG, model, breaker)
    assert model.calls == 4  # one try, which failed: another wait
    assert breaker.change() is None  # still the same outage
    now[0], model.up = 130, True
    assert (await judge(STRONG, model, breaker)).source == "model"
    assert breaker.change() == "recovered"
    assert (await judge(STRONG, model, breaker)).source == "model" and model.calls == 6


async def test_failures_with_successes_between_them_are_not_an_outage() -> None:
    model, breaker = Model(), Breaker(3, 60)
    for up in (False, False, True, False, False, True):
        model.up = up
        await judge(STRONG, model, breaker)
    assert model.calls == 6 and breaker.change() is None


# A deeper question's wording.


class Writes:
    def __init__(self, text: str) -> None:
        self._text = text
        self.seen: dict[str, Any] = {}

    async def complete(self, context: Any, messages: Any, *_: Any, **__: Any) -> Any:
        self.seen = {
            "purpose": context.purpose,
            "version": context.prompt_version,
            "request": json.loads(messages[-1]["content"]),
        }
        return LlmResult(FollowUpText(question=self._text), "m", 1, 1)


PLAN = FollowUpPlan(
    text="You mentioned the pool. What would you change about it at ten times the load?",
    kind="deeper",
    rule=False,
    angle="scale",
    term="pool",
    avoid=("wait timeout", "database indexes"),
)


async def phrased(text: str) -> tuple[str, dict[str, Any]]:
    model = Writes(text)
    generator = FollowUpGenerator(model)  # type: ignore[arg-type]
    return await generator.phrase(uuid4(), uuid4(), asked(), STRONG, PLAN), model.seen


async def test_a_deeper_question_is_worded_from_what_the_candidate_said() -> None:
    good = "You mentioned the pool. How would you notice it had become the bottleneck?"
    said, seen = await phrased(good)
    assert said == good
    # The follow-up route and its audit purpose, with a prompt of its own.
    assert seen["purpose"] == "interview.follow_up" and seen["version"] == "interview-deeper-v1"
    assert seen["request"]["term"] == "pool" and seen["request"]["other_questions"] == [
        "wait timeout",
        "database indexes",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Great answer. How would you scale the pool further?",  # it judges
        "You mentioned the pool. What wait timeout would you set?",  # another question's subject
        "You mentioned the pool. Do you have children who depend on you?",  # personal
        "The pool is fine.",  # no question
    ],
)
async def test_a_deeper_question_that_strays_is_replaced_by_our_own(text: str) -> None:
    assert (await phrased(text))[0] == PLAN.text
