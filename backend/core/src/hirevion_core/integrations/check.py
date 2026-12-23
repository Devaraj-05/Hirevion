"""The connection test (audit Q103; ADR-0129): an adapter's smallest reads, one part at a time,
each with a plain outcome. It writes nothing, here or at the ATS."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import Literal

from hirevion_core.integrations.model import AdapterError, AtsAdapter, Part, Probed, Reason

SECONDS = 40.0
_ENDS: frozenset[Reason] = frozenset({"credentials", "address", "unreachable", "down", "busy"})
"""Trouble the next part would only repeat."""

Outcome = Literal["ok", "empty", "not_set_up"] | Reason


@dataclass(frozen=True, slots=True)
class CheckedPart:
    part: Part
    outcome: Outcome
    detail: str | None = None
    """What the call answered, for the person who looks after the ATS; no secrets."""

    @property
    def works(self) -> bool:
        return self.outcome in ("ok", "empty", "not_set_up")


async def check_connection(adapter: AtsAdapter, *, seconds: float = SECONDS) -> list[CheckedPart]:
    """What works, in the order it was tried. A missing permission doesn't end the test, so all
    of them are named at once; an ATS that can't be reached or signed in to does."""
    checked: list[CheckedPart] = []
    loop = asyncio.get_running_loop()
    until = loop.time() + seconds
    for part, probe in adapter.probes():
        try:
            async with asyncio.timeout_at(until):
                outcome: Probed = await probe()
        except TimeoutError:
            checked.append(CheckedPart(part, "unreachable", "The ATS took too long to answer"))
            break
        except AdapterError as error:
            checked.append(CheckedPart(part, error.reason, str(error)))
            if error.reason in _ENDS or part == "sign_in":
                break
            continue
        if outcome != "skip":
            checked.append(CheckedPart(part, outcome))
    if checked and all(part.outcome == "permission" for part in checked):
        # Allowed nothing at all: some ATSs answer 403 to a key they don't know.
        return [replace(checked[0], outcome="credentials")]
    return checked
