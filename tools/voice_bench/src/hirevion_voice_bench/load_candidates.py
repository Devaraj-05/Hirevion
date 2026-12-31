"""The candidates of `hv load-interviews` with sound (audit Q154): each signs in and starts like
the desktop app, joins the interview's LiveKit room, listens until the interviewer has finished,
thinks, answers aloud (sometimes with a pause in the middle), and at the end asks to stop. Some
lose their connection once and come back. What they hear and when is what the test reports.

    python -m hirevion_voice_bench.load_candidates PARTS_FILE API_URL"""

from __future__ import annotations

import asyncio
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from livekit import rtc

from hirevion_interview_simulator.child import Notes
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.load_part import Part, Started, begin, read_parts, start

from .load_sound import ANSWERS, CONFIRM, HEARING_RATE, STOP, sentence, words_of
from .room import AgentEar, Microphone

STATE_TOPIC = "hv.state"
QUIET_SECONDS = 1.2
"""Silence after which the candidate answers, once the screen says that it's their turn."""
NOT_TOLD_SECONDS = 8.0
"""Silence after which they speak although the screen says nothing of the kind."""
STATE_SECONDS = 0.15
"""How far a state and the sound it is about can be apart."""
CONFIRMS_MOST = 3
REPLY_SECONDS = 20.0
QUESTION_SECONDS = 12.0
GOODBYE_SECONDS = 45.0
LOOK_EVERY = 10.0
PAUSES = 0.25
"""How many answers have a pause in the middle that sounds like their end."""
FRAME_MS = 20
"""Many candidates share one processor: 16 kHz in pieces of 20 ms is less work than the
voice benchmark's 48 kHz in pieces of 10 ms, and all that the recogniser is given anyway."""


class Over(Exception):
    """The interview is over, or can't go on; the message says how."""


class Screen(AgentEar):
    """What the candidate hears and sees: the interviewer's voice, and the state it sends."""

    rate = HEARING_RATE
    frame_ms = FRAME_MS

    def __init__(self) -> None:
        super().__init__()
        self.question: str | None = None
        self.voice = ""
        self.asked: float | None = None
        """When the open question appeared on the screen."""
        self.asking: float | None = None
        """The first sound after that."""
        self._changes: list[float] = []
        """When the interviewer began or ended something it said."""

    def show(self, state: dict[str, Any], now: float) -> None:
        voice = str(state.get("voice"))
        if voice != self.voice:
            self.voice = voice
            self._changes.append(now)
        question = (state.get("question") or {}).get("id")
        if question and question != self.question:
            self.question, self.asked, self.asking = str(question), now, None

    def voiced(self, now: float) -> None:
        super().voiced(now)
        if self.asked is not None and self.asking is None and now > self.asked:
            self.asking = now

    def their_turn(self, now: float) -> bool:
        silent = now - self.last_voiced
        return silent >= (QUIET_SECONDS if self.voice == "listening" else NOT_TOLD_SECONDS)

    def holes(self) -> list[float]:
        """Silences inside the question that was just asked. Between the thanks for an answer and
        the next question the state changes: that silence is meant."""
        since = self.asking
        if since is None:
            return []
        return [
            seconds
            for at, seconds in self.silences
            if at >= since
            and not any(
                at - STATE_SECONDS <= change <= at + seconds + STATE_SECONDS
                for change in self._changes
            )
        ]


class Candidate:
    def __init__(self, part: Part, desktop: DesktopClient, notes: Notes) -> None:
        self.part = part
        self._desktop = desktop
        self._notes = notes
        self._rng = random.Random(part.seed)  # noqa: S311 - who says what when, not secrets
        self._screen = Screen()
        self._room: rtc.Room | None = None
        self._microphone: Microphone | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._started: Started | None = None

    def note(self, what: str, **values: Any) -> None:
        self._notes.note(what, interview=self.part.interview, **values)

    async def run(self) -> None:
        await asyncio.sleep(self.part.after)
        try:
            await self._interview()
        except Over as over:
            self.note("over", how=str(over))
        except Exception as error:
            self.note("over", how="error", error=f"{type(error).__name__}: {error}"[:500])
        finally:
            await self._leave()

    async def _interview(self) -> None:
        began = time.perf_counter()
        self._started = await begin(self._desktop, self.part)
        self.note("started", seconds=time.perf_counter() - began)
        await self._join(self._started)
        joined = time.perf_counter()
        await self._wait_for_the_interviewer(joined)
        self.note("greeted", seconds=time.perf_counter() - joined)
        await self._listen()
        until = time.perf_counter() + self.part.seconds
        for number in range(ANSWERS):
            if time.perf_counter() >= until:
                break
            await self._answer(number, pause=self._rng.random() < PAUSES)
            if self._drops_after(number):
                await self._drop_out()
                await self._listen()
        await self._say_goodbye()

    def _drops_after(self, number: int) -> bool:
        return self.part.drops and number == 1

    # The room

    async def _join(self, started: Started) -> None:
        room, screen = rtc.Room(), self._screen
        self._room = room

        @room.on("track_subscribed")
        def on_track(track: rtc.Track, *_: object) -> None:
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                self._keep(screen.consume(track))

        @room.on("data_received")
        def on_data(packet: rtc.DataPacket) -> None:
            if packet.topic == STATE_TOPIC:
                before = screen.voice, screen.question
                screen.show(json.loads(packet.data), time.perf_counter())
                if before != (screen.voice, screen.question):
                    self.note("sees", voice=screen.voice, question=screen.question)

        @room.on("participant_connected")
        def on_joined(_: rtc.RemoteParticipant) -> None:
            self._count_interviewers(room)

        @room.on("participant_disconnected")
        def on_left(participant: rtc.RemoteParticipant) -> None:
            if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
                self.note("interviewer_left")

        await room.connect(started.livekit_url, started.token)
        self._count_interviewers(room)
        source = rtc.AudioSource(HEARING_RATE, 1, queue_size_ms=2 * FRAME_MS)
        track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await room.local_participant.publish_track(track, options)
        self._microphone = Microphone(source, FRAME_MS, HEARING_RATE)
        self._keep(self._microphone.run())

    def _count_interviewers(self, room: rtc.Room) -> None:
        kinds = [one.kind for one in room.remote_participants.values()]
        count = kinds.count(rtc.ParticipantKind.PARTICIPANT_KIND_AGENT)
        if count:
            self.note("interviewers", count=count)

    def _keep(self, work: Any) -> None:
        task: asyncio.Task[None] = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _leave(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        room, self._room = self._room, None
        if room is not None:
            await room.disconnect()

    # The conversation

    async def _wait_for_the_interviewer(self, since: float) -> None:
        """Until the first sound. Whoever waits looks at what the app tells them meanwhile."""
        look = since + LOOK_EVERY
        while not self._screen.heard_anything.is_set():
            now = time.perf_counter()
            if now - since > self.part.patience:
                raise Over("no interviewer came")
            if now >= look:
                look = now + LOOK_EVERY
                state = await self._desktop.state(self.part.interview)
                shown = ("status", "voice", "message", "notice", "interviewer_away")
                self.note(
                    "waiting",
                    seconds=now - since,
                    **{name: state.get(name) for name in shown},
                    remaining=state.get("remaining_seconds"),
                )
            await asyncio.sleep(0.05)

    async def _until(self, true: Any, seconds: float) -> bool:
        deadline = time.perf_counter() + seconds
        while not true():
            if self._screen.voice == "ended":
                raise Over("goodbye")
            if time.perf_counter() > deadline:
                return False
            await asyncio.sleep(0.02)
        return True

    async def _quiet(self) -> None:
        """Until the interviewer has finished."""
        await self._until(lambda: self._screen.their_turn(time.perf_counter()), 120)
        if self._screen.voice != "listening":
            self.note("not_told", voice=self._screen.voice)

    async def _listen(self) -> None:
        """Until the first question, or the one asked again after a break, has been said."""
        await self._until(lambda: self._screen.asking is not None, QUESTION_SECONDS)
        await self._quiet()

    async def _speak(self, number: int, pause: bool = False) -> float:
        """Says a sentence; when its last sound went into the microphone."""
        microphone = self._microphone
        if microphone is None:
            raise Over("no microphone")
        words = list(words_of(number, HEARING_RATE))
        if pause:
            seconds = self._rng.uniform(0.7, 1.6)
            silence = np.zeros(int(seconds * HEARING_RATE), dtype=np.int16)
            words.insert(len(words) // 2, silence)
        self.note("speaks", number=number)
        microphone.say(np.concatenate(words))
        await microphone.speech_done.wait()
        self.note("said", number=number, text=sentence(number), pause=pause)
        return microphone.speech_ended_at

    async def _answer(self, number: int, *, pause: bool) -> None:
        screen = self._screen
        await asyncio.sleep(self._rng.uniform(0.3, 2.0))
        answered = screen.question
        screen.silences.clear()
        ended = await self._speak(number, pause)
        screen.watch_after(ended)
        heard = await screen.wait_for_reply(REPLY_SECONDS)
        if heard is None:
            self.note("no_reply", number=number)
            return
        if self._drops_after(number):  # in the middle of what the interviewer says
            self.note("answer", number=number, seconds=heard - ended, pause=pause)
            return
        # What comes next is another question, or after a while more about the same one.
        await self._until(
            lambda: screen.question != answered and screen.asking is not None, QUESTION_SECONDS
        )
        asking = screen.asking if screen.question != answered else None
        await self._quiet()
        holes = screen.holes() if asking is not None else []
        self.note(
            "answer",
            number=number,
            seconds=heard - ended,
            question=None if asking is None else asking - ended,
            pause=pause,
            holes=len(holes),
            longest_hole=max(holes, default=0.0),
        )

    async def _drop_out(self) -> None:
        """The connection is lost; a few seconds later the app is back in the room."""
        await self._leave()
        self.note("dropped")
        await asyncio.sleep(self._rng.uniform(5.0, 9.0))
        self._screen = Screen()
        began = time.perf_counter()
        first = self._started
        if first is None:
            raise Over("never started")
        for attempt in range(15):
            try:
                again = await start(self._desktop, self.part, first.system_check, first.consent)
                break
            except SimulatorError as error:
                if error.code != "interview-in-use" or attempt == 14:
                    raise
                await asyncio.sleep(1.0)  # the server hasn't noticed yet that they left
        await self._join(again)
        if not await self._until(self._screen.heard_anything.is_set, self.part.patience):
            raise Over("no interviewer after coming back")
        self.note("back", seconds=time.perf_counter() - began)

    async def _say_goodbye(self) -> None:
        for turn, number in enumerate((STOP, *[CONFIRM] * CONFIRMS_MOST)):
            if turn > 1:
                self.note("asked_again")
            await asyncio.sleep(0.5)
            ended = await self._speak(number)
            self._screen.watch_after(ended)
            await self._until(lambda: self._screen.first_voiced is not None, GOODBYE_SECONDS)
            await self._quiet()
        raise Over("no goodbye")


async def own_delay(notes: Notes) -> None:
    """How late this process itself runs: when it is late, so are the times it measures."""
    while True:
        worst = 0.0
        for _ in range(50):
            asked = time.perf_counter()
            await asyncio.sleep(0.1)
            worst = max(worst, time.perf_counter() - asked - 0.1)
        notes.note("late", seconds=worst)


async def run(parts: list[Part], api: str) -> None:
    notes = Notes.of_this_process("candidates")
    watching = asyncio.create_task(own_delay(notes))
    async with httpx.AsyncClient(timeout=60, trust_env=False) as http:
        await asyncio.gather(
            *(Candidate(part, DesktopClient(http, base_url=api), notes).run() for part in parts)
        )
    watching.cancel()


if __name__ == "__main__":
    asyncio.run(run(read_parts(Path(sys.argv[1])), sys.argv[2]))
