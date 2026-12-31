"""The vendors' stand-in of `hv load-interviews` (audit Q154), spoken to by the interviewer's real
plugins."""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiohttp
import numpy as np
import pytest
from aiohttp import web
from livekit import rtc
from livekit.agents import stt

from hirevion_interview_agent.settings import AgentSettings
from hirevion_interview_agent.speech import Vendors, build_hearing, build_voice
from hirevion_interview_simulator.child import Notes, read_notes
from hirevion_voice_bench import load_vendors
from hirevion_voice_bench.delays import Delays
from hirevion_voice_bench.load_sound import (
    ANSWERS,
    HEARING_RATE,
    sentence,
    spoken_seconds,
    words_of,
)

SETTINGS = AgentSettings(
    _env_file=None,  # type: ignore[call-arg]
    deepgram_api_key="stand-in",
    elevenlabs_api_key="stand-in",
    livekit_api_key="lk",
    livekit_api_secret="s" * 32,
)


@pytest.fixture
async def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[load_vendors.Vendors, Vendors]]:
    quick = Delays(transcript=0.4, connection=0, analysis=0, follow_up=None)
    monkeypatch.setattr(load_vendors, "draw", lambda _: quick)
    monkeypatch.setattr(load_vendors, "FIRST_SOUND", (0.05, 0.0))
    load_vendors.voice_loop(load_vendors.VOICE_RATE)  # takes seconds, as `serve` knows
    vendors = load_vendors.Vendors(Notes(tmp_path, "vendors"), seed=1)
    runner = web.AppRunner(vendors.app, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    at = f"http://127.0.0.1:{runner.addresses[0][1]}/v1"
    yield vendors, Vendors(elevenlabs=at, deepgram=at)
    await runner.cleanup()


@pytest.mark.parametrize(("pause", "finals"), [(0.0, 1), (0.2, 1), (1.0, 2)])
@pytest.mark.parametrize("number", range(ANSWERS))
async def test_only_a_pause_ends_a_transcript(number: int, pause: float, finals: int) -> None:
    """A word can last longer than the silence that ends a transcript: that is no pause."""
    words = list(words_of(number, HEARING_RATE))
    words.insert(len(words) // 2, np.zeros(int(pause * HEARING_RATE), dtype=np.int16))
    sound = np.concatenate([*words, np.zeros(HEARING_RATE, dtype=np.int16)])

    class Socket:
        async def send_json(self, _: Any) -> None: ...

    hearing = load_vendors.Hearing(Socket(), random.Random(1))  # type: ignore[arg-type]  # noqa: S311
    for start in range(0, len(sound), 800):
        await hearing.feed(sound[start : start + 800].tobytes())
    heard = [hearing._finals.get_nowait()[1] for _ in range(hearing._finals.qsize())]
    assert len(heard) == finals
    assert " ".join(word.text for part in heard for word in part) == sentence(number)


async def test_what_is_said_comes_back_as_the_final_transcript(stand_in: Any) -> None:
    vendors, at = stand_in
    quiet = np.zeros(HEARING_RATE, dtype=np.int16)
    sound = np.concatenate([quiet, *words_of(3, HEARING_RATE), quiet, quiet])
    finals: list[str] = []
    async with aiohttp.ClientSession() as http:
        hearing = build_hearing(SETTINGS, ["Python"], http, at)
        stream = hearing.stream()

        async def send() -> None:
            for start in range(0, len(sound), 800):
                piece = sound[start : start + 800]
                stream.push_frame(rtc.AudioFrame(piece.tobytes(), HEARING_RATE, 1, len(piece)))
                await asyncio.sleep(0.005)
            await asyncio.sleep(1.0)
            stream.end_input()

        async with asyncio.timeout(30):
            sending = asyncio.create_task(send())
            async for event in stream:
                if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                    finals.append(event.alternatives[0].text)
            await sending
        await stream.aclose()
        await hearing.aclose()
    assert " ".join(finals) == sentence(3)
    assert vendors.most == {"hearing": 1}


async def test_the_interviewers_words_become_as_much_sound_as_they_take_to_say(
    stand_in: Any, tmp_path: Path
) -> None:
    vendors, at = stand_in
    question = "How do you find out why a PostgreSQL query is slow?"
    async with aiohttp.ClientSession() as http:
        voice = build_voice(SETTINGS, http, at)
        seconds = 0.0
        async with asyncio.timeout(30), voice.stream() as stream:
            stream.push_text(question)
            stream.end_input()
            async for piece in stream:
                seconds += piece.frame.duration
        await voice.aclose()
    assert seconds == pytest.approx(spoken_seconds(question), abs=0.5)
    assert vendors.most["voice"] == 1
    assert "backup voice" not in vendors.most
    noted = {one["service"]: one["most"] for one in read_notes(tmp_path)}
    assert noted == dict(vendors.most)


async def test_a_whole_phrase_is_answered_at_once(stand_in: Any) -> None:
    """How the interviewer gets its acknowledgements when it starts."""
    _, at = stand_in
    words = "Thank you, that helps."
    async with aiohttp.ClientSession() as http:
        voice = build_voice(SETTINGS, http, at)
        sound = [event.frame async for event in voice.synthesize(words)]
    seconds = sum(frame.duration for frame in sound)
    assert seconds == pytest.approx(spoken_seconds(words), abs=0.3)


async def test_a_refused_backup_is_counted(stand_in: Any) -> None:
    vendors, at = stand_in
    async with aiohttp.ClientSession() as http:
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await http.ws_connect(f"{at.elevenlabs}/speech-to-text/realtime")
    assert vendors.most == {"backup hearing": 1}


async def test_the_delays_are_a_vendors() -> None:
    """One transcript in ten is late, which is what the interviewer has to live with."""
    rng = random.Random(5)  # noqa: S311
    late = [load_vendors.draw(rng).transcript for _ in range(1000)]
    assert 60 < sum(one >= 4 for one in late) < 140
    assert json.dumps(load_vendors.alignment("ab", 0.5, 1.0)) == json.dumps(
        {"chars": ["a", "b"], "charStartTimesMs": [500, 1000], "charDurationsMs": [500, 500]}
    )
