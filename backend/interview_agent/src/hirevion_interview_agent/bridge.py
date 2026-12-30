"""Between LiveKit and the interview engine (SP-09): what the candidate said goes to the
`Conductor`, and what comes back is what the agent says, with the `hv.state` message the desktop
shows (`interview-session.md`). Nothing here touches the room, so it's tested without one."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis

from hirevion_core.access.errors import AccessError
from hirevion_core.engine.orchestrator import EARLIEST_REPLY
from hirevion_core.interview_session.conductor import Conductor, SessionView, Speech, TurnResult
from hirevion_core.interviews.lifecycle import By
from hirevion_core.proctoring import nudges

log = logging.getLogger(__name__)
MAX_BACKOFF_SECONDS = 30.0

STATE_TOPIC = "hv.state"
CONTROL_TOPIC = "hv.control"
CONTROLS = ("done_answering", "repeat", "need_a_moment")
AUDIO_GAP = "audio_gap"
HELP = "help"
"""The candidate asked a person for help, or is ready again: the API has stopped or started the
clock, and there is something to say about it (ADR-0116)."""
ENDED = ("completed", "evaluating", "evaluated", "abandoned", "cancelled", "expired")
Voice = Literal["listening", "thinking", "speaking", "waiting", "paused", "ended", "error"]


@dataclass(frozen=True, slots=True)
class Spoken:
    """What to say, and the state to show once it's said."""

    text: str
    state: dict[str, Any]
    completed: bool


def state_message(view: SessionView, voice: Voice | None = None) -> dict[str, Any]:
    question = view.question
    said = voice or view.voice
    if view.waiting_until is not None and said in ("listening", "thinking", "waiting"):
        said = "paused"  # a person is helping them: nothing they say now is for us
    return {
        "voice": said,
        "question": {
            "id": question.id,
            "index": question.index,
            "text": question.text,
            "type": question.type,
            "time_limit_seconds": question.time_limit_seconds,
            "workspace": question.workspace,
            "languages": question.languages,
        }
        if question is not None
        else None,
        "remaining_seconds": view.remaining_seconds,
        "notice": view.notice,
        "waiting_until": view.waiting_until.isoformat() if view.waiting_until else None,
        "interviewer_away": view.interviewer_away,
    }


class InterviewBridge:
    def __init__(
        self,
        conductor: Conductor,
        organization_id: UUID,
        interview_id: UUID,
        *,
        job_id: str,
        warm: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """`warm` opens the connection to the AI vendor before an answer needs it."""
        self._warm = warm
        self.conductor = conductor
        self.organization_id = organization_id
        self.interview_id = interview_id
        self._agent = By("agent", job_id)
        self._candidate = By("candidate", "voice")
        self.last_view: SessionView | None = None
        self.coding: str | None = None
        """The open coding question, answered by voice and in the code area (ADR-0104)."""

    async def warm(self) -> None:
        if self._warm is not None:
            await self._warm()

    def _spoken(self, result: TurnResult) -> Spoken:
        self.last_view = result.view
        question = result.view.question
        self.coding = question.id if question and question.workspace == "code" else None
        return Spoken(result.say, state_message(result.view), result.completed is not None)

    async def _guard(self, call: Any) -> Spoken | None:
        try:
            return self._spoken(await call)
        except AccessError as error:
            # The interview moved on under us (interrupted, ended, another turn running).
            log.info("Interview %s: %s", self.interview_id, error.code)
            return None

    async def begin(self) -> Spoken | None:
        """The greeting and first question; after a restart, the recovery recap."""
        return await self._guard(
            self.conductor.begin(self.organization_id, self.interview_id, by=self._agent)
        )

    async def recap(self) -> Spoken | None:
        """The candidate came back after an interruption."""
        return await self._guard(
            self.conductor.recap(self.organization_id, self.interview_id, by=self._agent)
        )

    async def heard(
        self,
        text: str,
        *,
        started_at: datetime | None,
        ended_at: datetime | None,
        confidence: float | None,
        acknowledged: bool = False,
        pace: float | None = None,
        timed: bool = False,
        unheard: bool = False,
    ) -> Spoken | None:
        """`timed`: `started_at` is when the words were really spoken, not when we noticed them,
        so words from before the open question can join the answer they belong to. `unheard`: they
        were said over the open question before it was heard: they join the answer before, and
        the question is asked again."""
        return await self._guard(
            self.conductor.answer(
                self.organization_id,
                self.interview_id,
                None,
                text,
                by=self._candidate,
                speech=Speech(started_at, ended_at, confidence, pace, timed, unheard),
                acknowledged=acknowledged,
            )
        )

    @property
    def answers_since(self) -> datetime | None:
        """The earliest the open question can have been answered: words spoken before it are about
        the question before. None when none came before it (the introduction)."""
        question = self.last_view.question if self.last_view is not None else None
        if question is None or question.type == "introduction" or question.asked_at is None:
            return None
        return question.asked_at + EARLIEST_REPLY

    @property
    def confirming(self) -> bool:
        """Whether the candidate was just asked if they want to stop."""
        return self.last_view is not None and self.last_view.confirming

    @property
    def helped(self) -> bool:
        """Whether the interview waits while a person helps the candidate."""
        return self.last_view is not None and self.last_view.waiting_until is not None

    async def silence(self, quiet: float) -> Spoken | None:
        """What `quiet` seconds without a word call for (ADR-0109); None for nothing."""
        question = self.last_view.question if self.last_view is not None else None
        if question is None:
            return None
        try:
            result = await self.conductor.silence(
                self.organization_id, self.interview_id, UUID(question.id), quiet, by=self._agent
            )
        except AccessError as error:
            log.info("Interview %s: %s", self.interview_id, error.code)
            return None
        return self._spoken(result) if result is not None else None

    async def again(
        self, action: Literal["missed", "go_on", "voice_cut"], lost: float = 0.0
    ) -> Spoken | None:
        """What to say after something wasn't heard: the connection dropped for `lost` seconds,
        or the interviewer's own voice broke off (ADR-0113)."""
        return await self._guard(
            self.conductor.control(
                self.organization_id, self.interview_id, action, by=self._agent, lost=lost
            )
        )

    async def control(self, action: str) -> Spoken | None:
        if action not in ("repeat", "need_a_moment"):
            return None
        return await self._guard(
            self.conductor.control(
                self.organization_id,
                self.interview_id,
                action,  # type: ignore[arg-type]
                by=self._candidate,
            )
        )

    async def tick(self) -> Spoken | None:
        try:
            result = await self.conductor.tick(
                self.organization_id, self.interview_id, by=self._agent
            )
        except AccessError as error:
            log.info("Interview %s: %s", self.interview_id, error.code)
            return None
        return self._spoken(result) if result is not None else None

    async def moved_on(self) -> Spoken | None:
        """What to say once the candidate has submitted their code: Submit goes to the API, which
        thanks them and opens the next question, and nobody else can say so aloud. None while
        the coding question is still open, and when none was."""
        if self.coding is None:
            return None
        view = await self.conductor.session_state(self.organization_id, self.interview_id)
        if view.question is not None and view.question.id == self.coding:
            return None
        self.coding = None
        self.last_view = view
        return Spoken(view.message or "", state_message(view), view.status in ENDED)

    async def voice(self, voice: Voice) -> dict[str, Any] | None:
        """Records the voice state; the `hv.state` message to send, when there's a view."""
        await self.conductor.set_voice(self.interview_id, voice)
        return state_message(self.last_view, voice) if self.last_view is not None else None

    async def ended(self) -> bool:
        """Whether the interview ended somewhere else (the desktop, the scheduler, a recruiter)."""
        view = await self.conductor.session_state(self.organization_id, self.interview_id)
        self.last_view = view
        return view.status in ENDED

    async def candidate_speaking(self, speaking: bool) -> None:
        await self.conductor.candidate_speaking(self.interview_id, speaking)

    async def nudge(self, notice: dict[str, Any]) -> dict[str, Any]:
        """The `hv.state` message that shows a proctoring nudge at once (SP-14): the interview's
        state with the notice."""
        view = await self.conductor.session_state(self.organization_id, self.interview_id)
        self.last_view = view
        return {**state_message(view), "notice": notice}


async def relay_nudges(
    redis: Redis,
    bridge: InterviewBridge,
    publish: Callable[[dict[str, Any]], Awaitable[None]],
    stop: asyncio.Event,
    *,
    block_ms: int = 2000,
) -> None:
    """Publishes each proctoring nudge for this interview as `hv.state` until `stop` is set.
    Nudges from before the agent started are already in the state the desktop reads."""
    last = await nudges.last_id(redis, bridge.interview_id)
    delay = 1.0
    while not stop.is_set():
        try:
            for entry_id, notice in await nudges.read(
                redis, bridge.interview_id, last, block_ms=block_ms
            ):
                last = entry_id
                await publish(await bridge.nudge(notice))
            delay = 1.0
        except Exception:
            # Valkey or the database is down: wait longer each time, up to half a minute.
            log.exception("Interview %s: relaying a nudge failed", bridge.interview_id)
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)
