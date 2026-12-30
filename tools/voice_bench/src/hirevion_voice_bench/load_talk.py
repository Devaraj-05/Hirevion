"""The interviews of `hv load-interviews --no-sound` (audit Q154): the interviewer's own bridge,
conductor, lock, clock and nudges, with the real database and Valkey and the mock AI's delays,
but no room, no voice and no recogniser. The time people and the interviewer would speak is
waited out, so the database and Valkey see the traffic of real interviews; what sound would cost
is not in these numbers.

    python -m hirevion_voice_bench.load_talk PARTS_FILE API_URL"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from redis.asyncio import Redis

from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.db.session import create_database
from hirevion_core.engine.pace import SILENCE_SECONDS, TRANSCRIPT_SECONDS
from hirevion_core.interview_session.conductor import Conductor
from hirevion_core.interviews.lifecycle import By
from hirevion_core.settings import load_core_settings
from hirevion_interview_agent.acks import acknowledges
from hirevion_interview_agent.agent import TICK_SECONDS
from hirevion_interview_agent.bridge import InterviewBridge, Spoken, relay_nudges
from hirevion_interview_agent.lock import AgentLock
from hirevion_interview_simulator.child import Notes
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.load_part import Part, begin, read_parts, start

from .delays import draw
from .load_ai import slow_ai
from .load_candidates import own_delay
from .load_sound import ANSWERS, CONFIRM, STOP, sentence, spoken_seconds

log = logging.getLogger(__name__)
WORD_SECONDS = 0.36
ENDPOINTING_SECONDS = 0.5
"""The least the pipeline waits after the speech (`HV_ENDPOINTING_MIN_DELAY`)."""


def heard_after(rng: random.Random) -> float:
    """From the last word until the interviewer takes the answer, as the pipeline would: not
    before it is sure the speech is over, and not later than it waits for a transcript."""
    sure = SILENCE_SECONDS + ENDPOINTING_SECONDS
    return min(max(draw(rng).transcript, sure), SILENCE_SECONDS + TRANSCRIPT_SECONDS)


class Talk:
    def __init__(self, part: Part, desktop: DesktopClient, notes: Notes) -> None:
        self.part = part
        self._desktop = desktop
        self._notes = notes
        self._rng = random.Random(part.seed)  # noqa: S311 - who says what when, not secrets
        self._ids = UUID(part.organization), UUID(part.interview)
        self._over = asyncio.Event()

    def note(self, what: str, **values: Any) -> None:
        self._notes.note(what, interview=self.part.interview, **values)

    async def run(self) -> None:
        await asyncio.sleep(self.part.after)
        core = load_core_settings()
        db, redis = create_database(core, "app"), Redis.from_url(core.valkey_url())
        lock = AgentLock(redis, self._ids[1], owner=f"load-{self.part.interview}")
        aside: list[asyncio.Task[None]] = []
        try:
            began = time.perf_counter()
            started = await begin(self._desktop, self.part)
            self.note("started", seconds=time.perf_counter() - began)
            began = time.perf_counter()
            ai = slow_ai(load_ai_settings(), db, random.Random(self.part.seed))  # noqa: S311
            conductor = Conductor(db, redis, llm=ai.llm, origin=f"agent:load-{self.part.seed}")
            bridge = InterviewBridge(conductor, *self._ids, job_id="load", warm=ai.warm)
            if not await lock.acquire():
                raise RuntimeError("another interviewer holds this interview")
            self.note("job", worker=str(self._notes.path.stem))
            greeting = await bridge.begin()
            self.note("greeted", seconds=time.perf_counter() - began)
            aside += [
                asyncio.create_task(self._clock(bridge)),
                asyncio.create_task(relay_nudges(redis, bridge, self._send, self._over)),
            ]
            await self._says(bridge, greeting)
            until = time.perf_counter() + self.part.seconds
            for number in range(ANSWERS):
                if time.perf_counter() >= until or self._over.is_set():
                    break
                await self._answer(bridge, number)
                if self.part.drops and number == 1:
                    await self._drop_out(conductor, bridge, started.system_check, started.consent)
            for number in (STOP, CONFIRM):
                if not self._over.is_set():
                    await self._answer(bridge, number)
            self.note("over", how="goodbye" if self._over.is_set() else "no goodbye")
        except Exception as error:
            self.note("over", how="error", error=f"{type(error).__name__}: {error}"[:500])
        finally:
            self._over.set()
            for task in aside:
                task.cancel()
            await asyncio.gather(*aside, return_exceptions=True)
            with contextlib.suppress(Exception):
                await lock.release()
            self.note("job_over", worker=str(self._notes.path.stem))
            await redis.aclose()
            await db.dispose()

    async def _send(self, _: dict[str, Any]) -> None:
        """There is no room to send the screen's state to."""

    async def _says(self, bridge: InterviewBridge, spoken: Spoken | None) -> None:
        if spoken is None:
            raise RuntimeError("the interviewer had nothing to say")
        await bridge.voice("speaking")
        await asyncio.sleep(spoken_seconds(spoken.text))
        if spoken.completed:
            self._over.set()
        else:
            await bridge.voice("listening")

    async def _answer(self, bridge: InterviewBridge, number: int) -> None:
        text = sentence(number)
        await asyncio.sleep(self._rng.uniform(0.5, 2.0))
        began = datetime.now(UTC)
        await bridge.candidate_speaking(True)
        await asyncio.sleep(WORD_SECONDS * len(text.split()))
        ended, clock = datetime.now(UTC), time.perf_counter()
        self.note("said", number=number, text=text, pause=False)
        await bridge.candidate_speaking(False)
        await asyncio.sleep(max(0.0, heard_after(self._rng) - (time.perf_counter() - clock)))
        taken = time.perf_counter()
        await bridge.voice("thinking")
        spoken = await bridge.heard(
            text,
            started_at=began,
            ended_at=ended - timedelta(milliseconds=1),
            confidence=0.97,
            acknowledged=acknowledges(text),
            timed=True,
        )
        now = time.perf_counter()
        if spoken is None:
            self.note("no_reply", number=number)
            return
        self.note("answer", number=number, seconds=now - clock, thinking=now - taken, pause=False)
        await self._says(bridge, spoken)

    async def _drop_out(
        self, conductor: Conductor, bridge: InterviewBridge, check: str, consent: str
    ) -> None:
        """What LiveKit's webhook tells the server when the candidate's connection is lost, and
        the app starting again."""
        await conductor.interrupt(*self._ids, reason="candidate_left", by=By("system", "livekit"))
        self.note("dropped")
        await asyncio.sleep(self._rng.uniform(5.0, 9.0))
        began = time.perf_counter()
        await start(self._desktop, self.part, check, consent)
        spoken = await bridge.recap()
        self.note("back", seconds=time.perf_counter() - began)
        await self._says(bridge, spoken)

    async def _clock(self, bridge: InterviewBridge) -> None:
        """The interviewer's look at the time and at endings decided elsewhere."""
        while not self._over.is_set():
            await asyncio.sleep(TICK_SECONDS)
            try:
                await bridge.moved_on()
                await bridge.tick()
                await bridge.ended()
            except Exception:
                log.exception("Interview %s: the clock's tick failed", self.part.interview)


async def run(parts: list[Part], api: str) -> None:
    notes = Notes.of_this_process("agent")
    watching = asyncio.create_task(own_delay(notes))
    async with httpx.AsyncClient(timeout=60, trust_env=False) as http:
        await asyncio.gather(
            *(Talk(part, DesktopClient(http, base_url=api), notes).run() for part in parts)
        )
    watching.cancel()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(run(read_parts(Path(sys.argv[1])), sys.argv[2]))
