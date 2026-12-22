"""How fast the interviewer replies when its vendors are slow, without calling any of them
(product audit Q22, ADR-0113).

    uv run hv-voice-bench --simulate            # 200 answers, about 20 seconds

The parts that wait are the product's own: the watch for a late transcript, the live analysis and
the follow-up's wording, with their budgets. Only the vendors are simulated, each with a delay
drawn from what the live run of 2026-11-15 measured (ADR-0005). Every answer is timed twice with
the same delays: the way it was before the budgets, and the way it is. The numbers say how the
reply path deals with slow vendors; they are not a measurement of the vendors, which only the live
bench makes.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from uuid import uuid4

from livekit.agents import stt

from hirevion_core.ai.types import LlmResult
from hirevion_core.engine import pace
from hirevion_core.engine.analysis import AnswerAnalysis, AnswerAnalyzer
from hirevion_core.engine.followups import FollowUpGenerator, FollowUpPlan, FollowUpText
from hirevion_core.engine.state import AskedQuestion
from hirevion_interview_agent.late import TranscriptWatch
from hirevion_interview_agent.latency import percentile

ENDPOINTING_SECONDS = 0.5
"""The least the pipeline waits after the speech (`HV_ENDPOINTING_MIN_DELAY`)."""
ANSWER = (
    "I would keep a fixed pool of connections, sized from load tests, and give every request a "
    "short timeout so the service fails fast when the pool is exhausted."
)
STEPS = ("stt", "first_sound", "analysis", "follow_up", "thinking")


@dataclass(frozen=True, slots=True)
class Delays:
    """One answer's vendors, in seconds."""

    transcript: float
    """From the last word to the final transcript."""
    connection: float
    """A new connection to the AI vendor: three round trips."""
    analysis: float
    follow_up: float | None
    """None when the answer gets no follow-up in the model's words."""


def draw(rng: random.Random) -> Delays:
    """As the live run of 2026-11-15 went: one transcript in ten took 4 to 8 seconds, the rest
    about 0.6; an analysis took about a second. One AI call in twenty stalls."""

    def model(median: float) -> float:
        return rng.uniform(4, 9) if rng.random() < 0.05 else rng.lognormvariate(0, 0.35) * median

    return Delays(
        transcript=rng.uniform(4, 8) if rng.random() < 0.10 else max(0.25, rng.gauss(0.6, 0.12)),
        connection=rng.uniform(0.5, 1.0),
        analysis=model(1.0),
        follow_up=model(0.8) if rng.random() < 0.5 else None,
    )


@dataclass(slots=True)
class Reply:
    seconds: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Path:
    """How the reply is made: the budgets, and what is kept ready."""

    transcript: float | None
    analysis: float
    thinking: float | None
    warm: bool


BEFORE = Path(transcript=None, analysis=4.0, thinking=None, warm=False)
NOW = Path(pace.TRANSCRIPT_SECONDS, pace.ANALYSIS_SECONDS, pace.THINKING_SECONDS, warm=True)


class SlowModel:
    """An AI vendor that takes as long as it is told, and a new connection's time when cold."""

    def __init__(self, delays: Delays, *, warm: bool) -> None:
        self._delays = delays
        self._connect = 0.0 if warm else delays.connection

    async def complete(self, _ctx: Any, _messages: Any, schema: Any, tier: str = "fast") -> Any:
        connect, self._connect = self._connect, 0.0
        if schema is AnswerAnalysis:
            await asyncio.sleep(connect + self._delays.analysis)
            value: Any = AnswerAnalysis(
                correctness=0.7, completeness=0.5, depth=0.5, quality="partial"
            )
        else:
            await asyncio.sleep(connect + (self._delays.follow_up or 0.0))
            value = FollowUpText(question="How would you choose the size of that pool?")
        return LlmResult(value, "simulated", 0, 0)


def _transcript(kind: stt.SpeechEventType) -> stt.SpeechEvent:
    return stt.SpeechEvent(type=kind, alternatives=[stt.SpeechData(language="en", text=ANSWER)])  # type: ignore[arg-type]


async def _heard(delays: Delays, path: Path) -> float:
    """From the last word until the answer is taken."""
    began = perf_counter()
    taken = asyncio.Event()
    watch = TranscriptWatch(taken.set, seconds=path.transcript or 3600.0)
    watch.passes(_transcript(stt.SpeechEventType.INTERIM_TRANSCRIPT))

    async def final() -> None:
        await asyncio.sleep(delays.transcript)
        passed, _ = watch.passes(_transcript(stt.SpeechEventType.FINAL_TRANSCRIPT))
        if passed is not None:
            taken.set()

    arriving = asyncio.create_task(final())
    await asyncio.sleep(pace.SILENCE_SECONDS)
    over = perf_counter()
    watch.speaking(False)
    await taken.wait()
    # Even a transcript that is early waits for the pipeline to be sure the answer is over.
    await asyncio.sleep(max(0.0, over + ENDPOINTING_SECONDS - perf_counter()))
    waited = perf_counter() - began
    await arriving
    watch.close()
    return waited


async def reply(delays: Delays, path: Path) -> Reply:
    """One answer: when it is taken, the acknowledgement, and the next question decided."""
    result = Reply()
    result.seconds["stt"] = min(delays.transcript, taken := await _heard(delays, path))
    result.seconds["first_sound"] = taken  # the acknowledgement plays from audio made before

    question = AskedQuestion(
        id=str(uuid4()),
        position=2,
        kind="main",
        stage="medium",
        text="How does a connection pool help a busy service?",
        source="library",
        skill="PostgreSQL",
        expected_concepts=["limits", "timeouts"],
        asked_at=datetime.now(UTC),
    )
    model: Any = SlowModel(delays, warm=path.warm)
    organization, interview = uuid4(), uuid4()
    began = perf_counter()
    await AnswerAnalyzer(model, budget_seconds=path.analysis).analyze(
        organization, interview, question, ANSWER
    )
    thought = result.seconds["analysis"] = perf_counter() - began
    if delays.follow_up is not None:
        plan = FollowUpPlan("targeted", "Could you say more about timeouts?", False, ["timeouts"])
        within = None if path.thinking is None else pace.follow_up_seconds(thought)
        await FollowUpGenerator(model).phrase(
            organization, interview, question, ANSWER, plan, within=within
        )
        result.seconds["follow_up"] = perf_counter() - began - thought
    result.seconds["thinking"] = perf_counter() - began
    return result


async def simulate(turns: int, seed: int) -> tuple[list[Reply], list[Reply]]:
    """The same `turns` answers before the budgets and now. They don't wait for each other, so
    they run side by side."""
    rng = random.Random(seed)  # noqa: S311 - delays, not secrets
    delays = [draw(rng) for _ in range(turns)]

    async def all_of(path: Path) -> list[Reply]:
        return list(await asyncio.gather(*(reply(one, path) for one in delays)))

    return await all_of(BEFORE), await all_of(NOW)


def table(before: Sequence[Reply], now: Sequence[Reply]) -> list[Mapping[str, Any]]:
    rows: list[Mapping[str, Any]] = []
    for step in STEPS:
        old = [r.seconds[step] for r in before if step in r.seconds]
        new = [r.seconds[step] for r in now if step in r.seconds]
        budget = pace.BUDGETS[step]
        if not old or not new:
            continue
        rows.append(
            {
                "step": step,
                "budget": budget,
                "before": (percentile(old, 50), percentile(old, 95)),
                "now": (percentile(new, 50), percentile(new, 95)),
                "met": percentile(new, 95) <= budget,
            }
        )
    return rows


def show(rows: Sequence[Mapping[str, Any]], turns: int, say: Callable[[str], None] = print) -> bool:
    """Prints the table; whether every step keeps to its budget."""
    say(f"SIMULATED vendors, {turns} answers (seconds; p50 / p95)")
    say(f"{'step':<12} {'budget':>6}   {'before':>13}   {'now':>13}")
    for row in rows:
        old, new = row["before"], row["now"]
        say(
            f"{row['step']:<12} {row['budget']:>6.2f}   {old[0]:>5.2f} / {old[1]:>5.2f}   "
            f"{new[0]:>5.2f} / {new[1]:>5.2f}   {'ok' if row['met'] else 'OVER'}"
        )
    return all(row["met"] for row in rows)


def run(turns: int, seed: int) -> bool:
    logging.disable(logging.WARNING)  # each vendor that is cut off says so: that is the point
    before, now = asyncio.run(simulate(turns, seed))
    return show(table(before, now), turns)
