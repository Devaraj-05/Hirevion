"""The interviewer's side of a simulated interview: the engine calls the voice agent makes in the
room, without the room. The persona's words reach the engine as speech does, so a simulated
interview takes the path a real one takes (ADR-0104: every answer is spoken)."""

from __future__ import annotations

from uuid import UUID

from hirevion_core.interview_session.conductor import Conductor, Speech
from hirevion_core.interviews.lifecycle import By


class Interviewer:
    def __init__(self, conductor: Conductor, organization_id: UUID, interview_id: UUID) -> None:
        self._conductor = conductor
        self._organization_id = organization_id
        self._interview_id = interview_id
        self._agent = By("agent", "simulator")
        self._candidate = By("candidate", "voice")

    async def begin(self) -> None:
        """The greeting and the first question."""
        await self._conductor.begin(self._organization_id, self._interview_id, by=self._agent)

    async def hears(self, text: str) -> None:
        """What the candidate said: an answer, or thinking aloud while a coding question is open."""
        await self._conductor.answer(
            self._organization_id,
            self._interview_id,
            None,
            text,
            by=self._candidate,
            speech=Speech(confidence=0.95),
        )
