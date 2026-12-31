"""The speech vendors' stand-in for `hv load-interviews` (audit Q154): Deepgram's and ElevenLabs'
websockets as far as LiveKit's plugins speak to them, so the interviewer runs with its real
plugins and its real fallback, and nothing is spent.

It takes a vendor's time: the final transcript comes as late as the live run of 2026-11-15
measured (one in ten takes 4 to 8 seconds, `delays.draw`), and the voice's first sound a few
tenths of a second after the text. What it "hears" it reads out of the audio it is sent
(`load_sound.Ears`). It counts the connections open at the same time, because that is what a
vendor's plan limits.

    python -m hirevion_voice_bench.load_vendors PORT SEED"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import math
import random
import sys
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import aiohttp
import numpy as np
from aiohttp import web

from hirevion_interview_simulator.child import Notes

from .delays import draw
from .load_sound import HEARING_RATE, Ears, HeardWord, spoken_seconds, voice_loop

VOICE_RATE = 24_000
FIRST_SOUND = (0.3, 0.3)
"""The voice's usual time to its first sound in seconds, and how far it spreads."""
FASTER_THAN_SPEECH = 8.0
CHUNK_SECONDS = 0.25
PAUSE_SECONDS = 0.3
"""Silence after the last word before a transcript is final."""
INTERIM_SECONDS = 0.15


def alignment(text: str, began: float, seconds: float) -> dict[str, list[Any]]:
    """When each character is spoken, as ElevenLabs sends it."""
    each = 1000 * seconds / max(1, len(text))
    return {
        "chars": list(text),
        "charStartTimesMs": [int(1000 * began + each * n) for n in range(len(text))],
        "charDurationsMs": [int(each)] * len(text),
    }


def results(words: list[HeardWord], *, final: bool) -> dict[str, Any]:
    """Deepgram's message for what was heard."""
    said = [
        {
            "word": word.text.strip(".,").lower(),
            "punctuated_word": word.text,
            "start": round(word.start, 3),
            "end": round(word.end, 3),
            "confidence": 0.97,
            "speaker": 0,
        }
        for word in words
    ]
    transcript = " ".join(word.text for word in words)
    return {
        "type": "Results",
        "is_final": final,
        "speech_final": final,
        "metadata": {"request_id": "stand-in"},
        "channel": {
            "alternatives": [{"transcript": transcript, "confidence": 0.97, "words": said}]
        },
    }


class Hearing:
    """One recogniser connection: what it has heard since its last final transcript."""

    def __init__(self, socket: web.WebSocketResponse, rng: random.Random) -> None:
        self._socket = socket
        self._rng = rng
        self._ears = Ears()
        self._words: list[HeardWord] = []
        self._told = 0
        self._finals: asyncio.Queue[tuple[float, list[HeardWord]]] = asyncio.Queue()
        self._later: set[asyncio.Task[None]] = set()

    async def feed(self, audio: bytes) -> None:
        new = self._ears.feed(np.frombuffer(audio, dtype=np.int16))
        if new and not self._words:
            await self._send({"type": "SpeechStarted"})
        self._words += new
        if len(self._words) >= self._told + 2:
            self._told = len(self._words)
            self._after(INTERIM_SECONDS, results(self._words, final=False))
        silent = self._ears.silent_since
        if self._words and silent is not None and silent >= PAUSE_SECONDS:
            self.finish()

    def finish(self) -> None:
        """The words so far are a whole: their final transcript is on its way."""
        if not self._words:
            return
        late = max(0.0, draw(self._rng).transcript - PAUSE_SECONDS)
        self._finals.put_nowait((asyncio.get_running_loop().time() + late, self._words))
        self._words, self._told = [], 0

    async def send_finals(self) -> None:
        """In the order they were spoken, each when its time has come."""
        while True:
            due, words = await self._finals.get()
            await asyncio.sleep(max(0.0, due - asyncio.get_running_loop().time()))
            await self._send(results(words, final=True))

    def _after(self, seconds: float, message: dict[str, Any]) -> None:
        async def send() -> None:
            await asyncio.sleep(seconds)
            await self._send(message)

        task = asyncio.create_task(send())
        self._later.add(task)
        task.add_done_callback(self._later.discard)

    async def _send(self, message: dict[str, Any]) -> None:
        with contextlib.suppress(ConnectionError, RuntimeError):
            await self._socket.send_json(message)


class Vendors:
    def __init__(self, notes: Notes, seed: int) -> None:
        self._notes = notes
        self._rng = random.Random(seed)  # noqa: S311 - delays, not secrets
        self._place = 0
        self.open: Counter[str] = Counter()
        self.most: Counter[str] = Counter()
        self.app = web.Application()
        self.app.router.add_get("/v1/listen", self._listen)
        self.app.router.add_get(
            "/v1/text-to-speech/{voice}/multi-stream-input", self._elevenlabs_voice
        )
        self.app.router.add_post("/v1/text-to-speech/{voice}/stream", self._elevenlabs_phrase)
        self.app.router.add_get("/v1/speak", self._deepgram_voice)
        self.app.router.add_get("/v1/speech-to-text/realtime", self._no_backup)

    @contextmanager
    def _counting(self, what: str) -> Iterator[None]:
        """One more connection, or one more piece of speech being made, while it lasts."""
        self.open[what] += 1
        if self.open[what] > self.most[what]:
            self.most[what] = self.open[what]
            self._notes.note("vendor", service=what, most=self.most[what])
        try:
            yield
        finally:
            self.open[what] -= 1

    async def _listen(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        if int(request.query.get("sample_rate", HEARING_RATE)) != HEARING_RATE:
            raise web.HTTPBadRequest(text="the stand-in hears 16 kHz only")
        hearing = Hearing(socket, self._rng)
        finals = asyncio.create_task(hearing.send_finals())
        with self._counting("hearing"):
            try:
                async for message in socket:
                    if message.type == aiohttp.WSMsgType.BINARY:
                        await hearing.feed(message.data)
                    elif message.type == aiohttp.WSMsgType.TEXT:
                        kind = json.loads(message.data).get("type")
                        if kind == "Finalize":
                            hearing.finish()
                        elif kind == "CloseStream":
                            break
            finally:
                finals.cancel()
        return socket

    async def _speech(self, text: str, *, first: bool) -> AsyncIterator[bytes]:
        """`text` as sound, piece by piece, faster than it is spoken."""
        if first:
            usual, spread = FIRST_SOUND
            await asyncio.sleep(usual * math.exp(self._rng.gauss(0, spread)))
        sound = voice_loop(VOICE_RATE)
        size = int(CHUNK_SECONDS * VOICE_RATE)
        for start in range(0, int(spoken_seconds(text) * VOICE_RATE), size):
            at = (self._place + start) % (len(sound) - size)
            yield sound[at : at + size].tobytes()
            await asyncio.sleep(CHUNK_SECONDS / FASTER_THAN_SPEECH)
        self._place = (self._place + 5 * VOICE_RATE) % len(sound)

    async def _elevenlabs_phrase(self, request: web.Request) -> web.StreamResponse:
        """A whole phrase asked for at once, as the interviewer asks for its acknowledgements
        when it starts."""
        text = str((await request.json())["text"])
        answer = web.StreamResponse(headers={"Content-Type": "audio/pcm"})
        with self._counting("voice"):
            await answer.prepare(request)
            async for piece in self._speech(text, first=True):
                await answer.write(piece)
            await answer.write_eof()
        return answer

    async def _elevenlabs_voice(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        texts: dict[str, asyncio.Queue[str | None]] = {}
        speaking: set[asyncio.Task[None]] = set()

        async def speak(context: str, queue: asyncio.Queue[str | None]) -> None:
            began = 0.0
            with self._counting("voice, speaking"):
                while (text := await queue.get()) is not None:
                    seconds = spoken_seconds(text)
                    about: dict[str, Any] = {"normalizedAlignment": alignment(text, began, seconds)}
                    async for piece in self._speech(text, first=began == 0.0):
                        audio = base64.b64encode(piece).decode()
                        await socket.send_json({"contextId": context, "audio": audio, **about})
                        about = {}
                    began += seconds
                await socket.send_json({"contextId": context, "isFinal": True})

        with self._counting("voice"):
            try:
                async for message in socket:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        break
                    data = json.loads(message.data)
                    context, text = str(data.get("context_id")), str(data.get("text", ""))
                    if data.get("close_context"):
                        if (queue := texts.pop(context, None)) is not None:
                            queue.put_nowait(None)
                        continue
                    if context not in texts:
                        texts[context] = asyncio.Queue()
                        task = asyncio.create_task(speak(context, texts[context]))
                        speaking.add(task)
                        task.add_done_callback(speaking.discard)
                    if text.strip():
                        texts[context].put_nowait(text)
            finally:
                for task in speaking:
                    task.cancel()
        return socket

    async def _deepgram_voice(self, request: web.Request) -> web.WebSocketResponse:
        """The voice's backup. It works, but nobody should need it: each use is counted."""
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        words: list[str] = []
        with self._counting("backup voice"):
            async for message in socket:
                if message.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(message.data)
                if data["type"] == "Speak":
                    words.append(data["text"])
                elif data["type"] == "Flush":
                    async for piece in self._speech(" ".join(words), first=True):
                        await socket.send_bytes(piece)
                    words.clear()
                    await socket.send_json({"type": "Flushed"})
                else:
                    break
        return socket

    async def _no_backup(self, _: web.Request) -> web.WebSocketResponse:
        """The hearing's backup is only asked when the first recogniser failed, which this one
        does only when the machine is overloaded: refused, and counted."""
        with self._counting("backup hearing"):
            raise web.HTTPServiceUnavailable


async def serve(port: int, seed: int) -> None:
    notes = Notes.of_this_process("vendors")
    voice_loop(VOICE_RATE)  # made once, before anybody waits for it
    vendors = Vendors(notes, seed)
    runner = web.AppRunner(vendors.app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    notes.note("ready")
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(serve(int(sys.argv[1]), int(sys.argv[2])))
