"""What the simulated candidates of `hv load-interviews` see and hear, and the AI's delays (audit
Q154). The interviews themselves are run by the command."""

from __future__ import annotations

import random
from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiContext
from hirevion_core.engine import analysis, followups
from hirevion_core.engine.pace import SILENCE_SECONDS, TRANSCRIPT_SECONDS
from hirevion_voice_bench import load_ai
from hirevion_voice_bench.delays import Delays
from hirevion_voice_bench.load_ai import SlowRecorder, slow_ai
from hirevion_voice_bench.load_candidates import NOT_TOLD_SECONDS, QUIET_SECONDS, Screen
from hirevion_voice_bench.load_talk import heard_after


def question(name: str, voice: str = "speaking") -> dict[str, Any]:
    return {"voice": voice, "question": {"id": name}}


def test_a_question_is_asked_when_its_sound_begins_not_when_it_is_shown() -> None:
    screen = Screen()
    screen.show(question("one"), 10.0)
    screen.voiced(10.4)
    screen.voiced(10.5)
    assert (screen.question, screen.asking) == ("one", 10.4)
    screen.show(question("one", "listening"), 14.0)
    assert screen.asking == 10.4
    screen.show(question("two"), 20.0)
    assert screen.asking is None
    screen.voiced(20.3)
    assert screen.asking == 20.3


def test_only_silences_inside_the_question_are_holes() -> None:
    screen = Screen()
    screen.voiced(1.0)
    screen.show(question("one"), 9.0)
    screen.voiced(10.0)  # nine seconds of silence before it
    screen.voiced(10.1)
    screen.voiced(10.6)  # half a second missing in the middle
    screen.voiced(10.7)
    assert screen.holes() == [pytest.approx(0.5)]


def test_the_moment_between_the_thanks_and_the_question_is_no_hole() -> None:
    screen = Screen()
    screen.show(question("one"), 9.0)
    screen.voiced(9.1)  # "Thank you."
    screen.show(question("one", "thinking"), 9.3)
    screen.show(question("one"), 9.9)
    for moment in (10.0, 10.2, 10.7):
        screen.voiced(moment)
    assert screen.holes() == [pytest.approx(0.5)]


def test_the_candidate_speaks_when_the_screen_says_it_is_their_turn() -> None:
    screen = Screen()
    screen.show(question("one"), 9.0)
    screen.voiced(10.0)
    assert not screen.their_turn(10.0 + QUIET_SECONDS + 1)  # a hole, or more to come
    assert screen.their_turn(10.0 + NOT_TOLD_SECONDS)  # nobody waits for ever
    screen.show(question("one", "listening"), 10.1)
    assert not screen.their_turn(10.0 + QUIET_SECONDS - 0.1)
    assert screen.their_turn(10.0 + QUIET_SECONDS + 0.1)


def test_the_state_without_a_question_changes_nothing() -> None:
    screen = Screen()
    screen.show({"voice": "ended", "question": None}, 5.0)
    assert (screen.voice, screen.question, screen.holes()) == ("ended", None, [])


def test_a_load_test_never_calls_a_real_ai() -> None:
    with pytest.raises(RuntimeError, match="never calls a real AI"):
        slow_ai(AiSettings(_env_file=None, profile="production"), object())  # type: ignore[arg-type,call-arg]


async def test_each_call_takes_the_vendors_time(monkeypatch: pytest.MonkeyPatch) -> None:
    delays = Delays(transcript=0, connection=0, analysis=1.5, follow_up=0.7)
    monkeypatch.setattr(load_ai, "draw", lambda _: delays)
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(load_ai.asyncio, "sleep", sleep)

    class Recorder:
        price = 3

        async def call(self, ctx: Any, service: Any, provider: str, model: str, run: Any) -> Any:
            return await run()

    async def answer() -> str:
        return "said"

    recorder = SlowRecorder(Recorder(), random.Random(1))  # noqa: S311
    for purpose in (analysis.PURPOSE, followups.PURPOSE):
        ctx = AiContext(organization_id=uuid4(), purpose=purpose)
        assert await recorder.call(ctx, None, "mock", "mock", answer) == "said"
    assert waited == [1.5, 0.7]
    assert recorder.price == 3


def test_without_sound_the_answer_is_taken_when_the_pipeline_would() -> None:
    rng = random.Random(3)  # noqa: S311
    waits = [heard_after(rng) for _ in range(500)]
    assert min(waits) >= SILENCE_SECONDS + 0.5
    assert max(waits) <= SILENCE_SECONDS + TRANSCRIPT_SECONDS
