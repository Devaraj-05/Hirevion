"""When the candidate spoke, and what each stretch of speech said.

`SpeechWindow`: from the first speech of the turn to its last stop. Voice activity reports a pause
mid-answer as speech stopping and starting again; the start must stay where the answer began (the
owner's run of 2026-11-21 stored each answer as only its last stretch of speech, so answers looked
short and their wait long; ADR-0047).

`AudioTimeline` and `SpeechLog` (ADR-0106; product audit Q60): the recogniser says where in the
audio each final transcript was spoken. That is what tells the slow last words of one answer from
the first words of the next, so a late transcript joins the question it was about.
"""

from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from time import time

from livekit import rtc

GAP_SECONDS = 1.0
"""Audio that arrives this much later than the audio before it says: the microphone was off, and
the recogniser's count of seconds stood still."""
SLOWEST_FINAL_SECONDS = 15.0
"""Words said to be older than this when they arrive have a time nobody can trust."""
MAX_PARTS = 200


class SpeechWindow:
    def __init__(self) -> None:
        self._started: datetime | None = None
        self._ended: datetime | None = None

    def speaking(self, now: datetime) -> None:
        if self._started is None:
            self._started = now
        self._ended = None  # still speaking: no end yet

    def stopped(self, now: datetime) -> None:
        if self._started is not None:  # a stop the last answer already counted is no one's
            self._ended = now

    def clear(self) -> None:
        """Drops speech no answer came from: a cough the recogniser left out, heard before the
        interviewer spoke again or in a turn with no words."""
        self._started = self._ended = None

    def take(self, now: datetime) -> tuple[datetime | None, datetime]:
        """The answer's start (None when no speech was heard) and end, and a fresh window."""
        window = (self._started, self._ended or now)
        self._started = self._ended = None
        return window


@dataclass(slots=True)
class _Mark:
    """The audio's second `position` was heard at the time `wall`."""

    position: float
    wall: float


class AudioTimeline:
    """Turns the recogniser's positions in the audio into times of day.

    The recogniser counts seconds of audio from a start it doesn't tell us. No word can be
    recognised before it was heard, so the latest a word has ever been ahead of the audio sent
    gives that start to within the recogniser's own delay (a few tenths of a second). The error
    always makes speech look later than it was, which leaves it with the open question."""

    def __init__(self, clock: Callable[[], float] = time) -> None:
        self._clock = clock
        self._marks: list[_Mark] = []
        self._sent = 0.0
        self._offset: float | None = None

    async def follow(self, audio: AsyncIterable[rtc.AudioFrame]) -> AsyncIterator[rtc.AudioFrame]:
        async for frame in audio:
            self.sent(frame.duration)
            yield frame

    def sent(self, seconds: float) -> None:
        now = self._clock()
        began = now - seconds
        if not self._marks:
            self._marks.append(_Mark(0.0, began))
        mark = self._marks[-1]
        behind = began - (mark.wall + self._sent - mark.position)
        if behind > GAP_SECONDS:
            self._marks.append(_Mark(self._sent, began))
        elif behind < 0:
            mark.wall += behind  # that audio had been held up; this is nearer the truth
        self._sent += seconds

    def heard(self, end: float) -> None:
        """A word ending at the recogniser's second `end` has just arrived."""
        offset = end - self._sent
        if self._offset is None or offset > self._offset:
            self._offset = offset

    def at(self, position: float) -> datetime | None:
        """The time of day of the recogniser's second `position`."""
        if self._offset is None or not self._marks:
            return None
        place = min(max(0.0, position - self._offset), self._sent)
        mark = next(m for m in reversed(self._marks) if m.position <= place)
        return datetime.fromtimestamp(mark.wall + place - mark.position, UTC)


@dataclass(frozen=True, slots=True)
class Said:
    """One final transcript, or several said to the same question."""

    text: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    confidence: float | None = None
    starts: tuple[float, ...] = ()
    """When each word began, in seconds from any one start: how even the speech was."""


class SpeechLog:
    """The final transcripts not yet handed to the interviewer, each with when it was spoken."""

    def __init__(self) -> None:
        self._parts: list[Said] = []

    def heard(self, said: Said, now: datetime) -> None:
        if said.ended_at is not None and (
            (now - said.ended_at).total_seconds() > SLOWEST_FINAL_SECONDS
        ):
            said = Said(said.text, confidence=said.confidence, starts=said.starts)
        self._parts = [*self._parts, said][-MAX_PARTS:]

    def take(self, text: str) -> list[Said]:
        """The transcripts that make up `text`, the turn the voice pipeline has finished; none
        when they don't match it (it left one out). What came after them stays for the next."""
        wanted = _plain(text)
        for first in range(len(self._parts)):
            joined = ""
            for last in range(first, len(self._parts)):
                joined = f"{joined} {_plain(self._parts[last].text)}".strip()
                if joined == wanted:
                    taken = self._parts[first : last + 1]
                    self._parts = self._parts[last + 1 :]
                    return taken
                if len(joined) > len(wanted):
                    break
        self._parts = []
        return []


def _plain(text: str) -> str:
    return " ".join(text.split())


def join(parts: Sequence[Said]) -> Said:
    """`parts` as one: from the first word to the last, as sure as they were on average."""
    sure = [p.confidence for p in parts if p.confidence is not None]
    return Said(
        " ".join(p.text for p in parts),
        parts[0].started_at if parts else None,
        parts[-1].ended_at if parts else None,
        round(sum(sure) / len(sure), 4) if sure else None,
        tuple(start for p in parts for start in p.starts),
    )


def split(parts: Sequence[Said], since: datetime | None) -> tuple[Said | None, Said | None]:
    """What was said before the open question could be answered (`since`), and what was said to
    it. The words before belong to the question before; the engine decides that, from their
    time. `since` is None when no question came before."""
    if since is None:
        return None, join(parts) if parts else None
    late = 0
    while late < len(parts):
        started = parts[late].started_at
        if started is None or started >= since:
            break
        late += 1
    before, after = parts[:late], parts[late:]
    return (join(before) if before else None), (join(after) if after else None)
