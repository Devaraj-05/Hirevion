"""A simulated candidate's microphone and ears in a LiveKit room: what the voice benchmark and
the load test of interviews at once (`hv load-interviews`) measure with."""

from __future__ import annotations

import asyncio
import time
from collections import deque

import numpy as np
from livekit import rtc

from .audio import Samples, frame_rms, split_frames

RATE = 48_000
FRAME_MS = 10
VOICED_RMS = 0.02
QUIET_SECONDS = 1.5
FIRST_AUDIO_TIMEOUT = 30.0
HOLE_SECONDS = 0.25
"""Silence this long inside something the interviewer says is a hole in the sound."""


class Microphone:
    """Feeds real-time audio: queued speech, otherwise silence."""

    def __init__(self, source: rtc.AudioSource, frame_ms: int = FRAME_MS, rate: int = RATE) -> None:
        self._source = source
        self._frame_ms = frame_ms
        self._rate = rate
        self._pending: deque[Samples] = deque()
        self._silence = np.zeros(rate * frame_ms // 1000, dtype=np.int16)
        self.speech_done = asyncio.Event()
        self.speech_ended_at = 0.0

    def say(self, samples: Samples) -> None:
        self.speech_done.clear()
        self._pending.extend(split_frames(samples, self._rate, self._frame_ms))

    async def run(self) -> None:
        while True:
            frame = self._pending.popleft() if self._pending else self._silence
            finished_speech = frame is not self._silence and not self._pending
            await self._source.capture_frame(
                rtc.AudioFrame(frame.tobytes(), self._rate, 1, len(frame))
            )
            if finished_speech:
                self.speech_ended_at = time.perf_counter()
                self.speech_done.set()


class AgentEar:
    """Listens to the agent's audio and timestamps voiced frames."""

    rate = RATE
    frame_ms = FRAME_MS

    def __init__(self) -> None:
        self.last_voiced = 0.0
        self.heard_anything = asyncio.Event()
        self._watch_from: float | None = None
        self.first_voiced: float | None = None
        self.silences: list[tuple[float, float]] = []
        """Silences between two pieces of voice, `HOLE_SECONDS` or longer: when, how long."""
        # Set when the agent leaves the room: the interview has ended.
        self.left = asyncio.Event()

    def watch_after(self, moment: float) -> None:
        self._watch_from = moment
        self.first_voiced = None

    def voiced(self, now: float) -> None:
        if self.last_voiced and now - self.last_voiced >= HOLE_SECONDS:
            self.silences.append((self.last_voiced, now - self.last_voiced))
        self.last_voiced = now
        self.heard_anything.set()
        watching = self._watch_from is not None and now > self._watch_from
        if watching and self.first_voiced is None:
            self.first_voiced = now

    async def consume(self, track: rtc.Track) -> None:
        stream = rtc.AudioStream(
            track, sample_rate=self.rate, num_channels=1, frame_size_ms=self.frame_ms
        )
        async for event in stream:
            now = time.perf_counter()
            if frame_rms(np.frombuffer(event.frame.data, dtype=np.int16)) >= VOICED_RMS:
                self.voiced(now)

    async def wait_until_quiet(
        self,
        first_audio_timeout: float = FIRST_AUDIO_TIMEOUT,
        quiet_seconds: float = QUIET_SECONDS,
    ) -> None:
        try:
            await asyncio.wait_for(self.heard_anything.wait(), first_audio_timeout)
        except TimeoutError:
            raise TimeoutError(
                "the agent never spoke: is a worker running, and available? "
                "(`agent start` stops taking sessions above 70% CPU; use `agent dev` locally)"
            ) from None
        while time.perf_counter() - self.last_voiced < quiet_seconds:
            await asyncio.sleep(0.05)

    async def wait_for_reply(self, timeout: float) -> float | None:
        deadline = time.perf_counter() + timeout
        while (
            self.first_voiced is None and not self.left.is_set() and time.perf_counter() < deadline
        ):
            await asyncio.sleep(0.005)
        return self.first_voiced
