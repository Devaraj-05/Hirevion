"""Looks after interviews whose interviewer hasn't come (audit Q154; ADR-0166).

LiveKit offers a dispatch to the agents that have a free place at that moment. When none has, it
gives the job to nobody and never looks at it again, not even when a place comes free (tried
against a real server on 2026-12-30). So every interview that was sent an interviewer is looked
at after a moment, and until one has come it is sent again every few seconds. Meanwhile the
interview's clock stands still, and the candidate is told (`SessionView.interviewer_away`).

The interviews to look at are in Valkey (`WANTED_KEY`), so any worker can do it; each takes an
interview out before it looks, so two never send the same one twice.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from hirevion_core.interview_session.conductor import Conductor

log = logging.getLogger(__name__)


class InterviewerWatch:
    def __init__(self, conductor: Conductor, *, poll: float = 2.0) -> None:
        self._conductor = conductor
        self._poll = poll

    async def run_once(self) -> int:
        """Looks at every interview that is due; returns how many had nobody."""
        away = 0
        for organization_id, interview_id in await self._conductor.interviewers_wanted():
            try:
                away += await self._conductor.look_for_agent(organization_id, interview_id)
            except Exception:
                log.exception("Looking for interview %s's interviewer failed", interview_id)
        return away

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("Listing the interviews without an interviewer failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._poll)
