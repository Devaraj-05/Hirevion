"""The interviewer's voice and hearing with a second vendor behind each (ADR-0113), against a
local stand-in for both vendors that speaks their websocket protocols: the real plugins and the
real fallback run, and nothing is spent."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import wave
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiohttp
import pytest
from aiohttp import web
from livekit import rtc
from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError, stt, tts

from hirevion_core.ai.prices import PriceBook
from hirevion_core.interview_languages import PACKS
from hirevion_interview_agent import speech, voice_check
from hirevion_interview_agent.settings import AgentSettings
from hirevion_interview_agent.speech import (
    CONNECT,
    SpeechMeter,
    SpeechWatch,
    Vendors,
    build_hearing,
    build_voice,
    why,
)

RATE = 24_000
SECOND = b"\x01\x00" * RATE
QUESTION = "How does a connection pool help a busy service? Take your time with it."


class FakeVendors:
    """ElevenLabs and Deepgram, as far as the plugins speak to them. `trouble` says how a vendor
    behaves: `None` (well), "refused" (401), "down" (503), "credits", "silent" or "cut"."""

    def __init__(self) -> None:
        self.voice: str | None = None
        self.aura: str | None = None
        self.flux: str | None = None
        self.nova: str | None = None
        self.scribe: str | None = None
        self.said: list[tuple[str, str]] = []
        self.queries: dict[str, dict[str, str]] = {}
        self.keys: dict[str, str] = {}
        self.app = web.Application()
        self.app.router.add_get(
            "/v1/text-to-speech/{voice}/multi-stream-input", self._elevenlabs_voice
        )
        self.app.router.add_get("/v1/speak", self._deepgram_voice)
        self.app.router.add_get("/v2/speak", self._deepgram_flux)
        self.app.router.add_get("/v1/listen", self._deepgram_hearing)
        self.app.router.add_get("/v1/speech-to-text/realtime", self._elevenlabs_hearing)

    def _note(self, name: str, request: web.Request) -> None:
        self.queries[name] = dict(request.query)
        self.keys[name] = request.headers.get("xi-api-key") or request.headers.get(
            "Authorization", ""
        )

    @staticmethod
    def _at_the_door(trouble: str | None) -> None:
        if trouble == "refused":
            raise web.HTTPUnauthorized
        if trouble == "down":
            raise web.HTTPServiceUnavailable

    async def _elevenlabs_voice(self, request: web.Request) -> web.WebSocketResponse:
        self._note("voice", request)
        self._at_the_door(self.voice)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        async for message in socket:
            data = json.loads(message.data)
            context, text = data.get("context_id"), str(data.get("text", "")).strip()
            if data.get("close_context"):
                await socket.send_json({"contextId": context, "isFinal": True})
                continue
            if not text:
                continue
            self.said.append(("elevenlabs", text))
            if self.voice == "credits":
                await socket.send_json({"contextId": context, "error": "quota_exceeded"})
            elif self.voice != "silent":
                audio = base64.b64encode(SECOND).decode()
                await socket.send_json({"contextId": context, "audio": audio})
                if self.voice == "cut":
                    await asyncio.sleep(0.3)
                    await socket.close(code=1011)
        return socket

    async def _deepgram_voice(self, request: web.Request) -> web.WebSocketResponse:
        self._note("aura", request)
        self._at_the_door(self.aura)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        words: list[str] = []
        async for message in socket:
            data = json.loads(message.data)
            if data["type"] == "Speak":
                words.append(data["text"].strip())
            elif data["type"] == "Flush":
                if words:
                    self.said.append(("deepgram", " ".join(words)))
                    await socket.send_bytes(SECOND)
                words.clear()
                await socket.send_json({"type": "Flushed"})
            else:
                break
        return socket

    async def _deepgram_flux(self, request: web.Request) -> web.WebSocketResponse:
        self._note("flux", request)
        self._at_the_door(self.flux)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        words: list[str] = []
        async for message in socket:
            if message.type != aiohttp.WSMsgType.TEXT:
                break
            data = json.loads(message.data)
            if data["type"] == "Speak":
                words.append(data["text"].strip())
            elif data["type"] == "Flush":
                self.said.append(("flux", " ".join(words)))
                words.clear()
                await socket.send_bytes(SECOND)
                await socket.send_json({"type": "Flushed", "speech_id": "s"})
                await socket.send_json({"type": "SpeechMetadata", "speech_id": "s"})
            else:
                break
        return socket

    async def _deepgram_hearing(self, request: web.Request) -> web.WebSocketResponse:
        self._note("nova", request)
        self._at_the_door(self.nova)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        heard = False
        async for message in socket:
            if message.type == aiohttp.WSMsgType.BINARY and not heard:
                heard = True
                if self.nova == "cut":
                    await socket.close(code=1011)
                    break
                word = {"word": "hello", "start": 0.1, "end": 0.4, "confidence": 0.9, "speaker": 0}
                await socket.send_json(
                    {
                        "type": "Results",
                        "is_final": True,
                        "speech_final": True,
                        "metadata": {"request_id": "r"},
                        "channel": {
                            "alternatives": [
                                {"transcript": "hello", "confidence": 0.9, "words": [word]}
                            ]
                        },
                    }
                )
        return socket

    async def _elevenlabs_hearing(self, request: web.Request) -> web.WebSocketResponse:
        self._note("scribe", request)
        self._at_the_door(self.scribe)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        await socket.send_json({"message_type": "session_started", "session_id": "s"})
        heard = False
        async for _ in socket:
            if not heard:
                heard = True
                await socket.send_json(
                    {
                        "message_type": "committed_transcript_with_timestamps",
                        "text": "hello again",
                        "words": [
                            {"text": "hello", "start": 0.1, "end": 0.3, "type": "word"},
                            {"text": "again", "start": 0.4, "end": 0.7, "type": "word"},
                        ],
                    }
                )
        return socket


@pytest.fixture
async def vendors() -> AsyncIterator[tuple[FakeVendors, Vendors]]:
    fake = FakeVendors()
    runner = web.AppRunner(fake.app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    at = f"http://127.0.0.1:{port}/v1"
    yield fake, Vendors(elevenlabs=at, deepgram=at)
    await runner.cleanup()


def settings_with(**values: Any) -> AgentSettings:
    given = {
        "deepgram_api_key": "dg-test",
        "elevenlabs_api_key": "el-test",
        "livekit_api_key": "lk",
        "livekit_api_secret": "s" * 32,
    }
    return AgentSettings(_env_file=None, **{**given, **values})


@asynccontextmanager
async def voice_of(at: Vendors, **values: Any) -> AsyncIterator[tts.TTS[Any]]:
    async with aiohttp.ClientSession() as http:
        voice = build_voice(settings_with(**values), http, at)
        yield voice
        await voice.aclose()


async def speak(voice: tts.TTS[Any], text: str = QUESTION) -> float:
    """Says it as the session does, and gives the seconds of sound that came back."""
    seconds = 0.0
    async with voice.stream(conn_options=CONNECT.tts_conn_options) as stream:
        stream.push_text(text)
        stream.end_input()
        async for piece in stream:
            seconds += piece.frame.duration
    return seconds


async def eventually(true: Callable[[], bool], within: float = 5.0) -> None:
    async with asyncio.timeout(within):
        while not true():
            await asyncio.sleep(0.02)


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(speech, "VOICE_TIMEOUT_SECONDS", 0.5)


# The voice


async def test_the_owners_voice_speaks_when_all_is_well(vendors: Any) -> None:
    fake, at = vendors
    async with voice_of(at) as voice:
        assert await speak(voice) > 0.5
        assert voice.sample_rate == RATE
    assert {vendor for vendor, _ in fake.said} == {"elevenlabs"}
    assert " ".join(text for _, text in fake.said) == QUESTION
    asked = fake.queries["voice"]
    assert asked["model_id"] == "eleven_flash_v2_5" and asked["output_format"] == "pcm_24000"
    assert asked["enable_logging"] == "true"
    assert fake.keys["voice"] == "el-test"


@pytest.mark.parametrize(
    ("trouble", "reason"),
    [
        ("refused", "the key was refused"),
        ("down", "it failed on its side (HTTP 503)"),
        ("credits", "the plan's credits are used up"),
    ],
)
async def test_the_other_vendor_says_the_whole_question_when_the_first_cannot_begin(
    vendors: Any, caplog: pytest.LogCaptureFixture, trouble: str, reason: str
) -> None:
    fake, at = vendors
    fake.voice = trouble
    async with voice_of(at) as voice:
        watch = SpeechWatch(voice, build_hearing(settings_with(hv_stt_backup="none"), []))
        with caplog.at_level(logging.WARNING, logger=speech.__name__):
            assert await speak(voice) > 0.5
        await eventually(lambda: watch.voice_failures == 1)
    assert ("deepgram", QUESTION) in fake.said
    [line] = [r.getMessage() for r in caplog.records if r.name == speech.__name__]
    assert "elevenlabs failed" in line and reason in line
    assert QUESTION not in caplog.text and "el-test" not in caplog.text


async def test_a_vendor_that_says_nothing_is_not_waited_for(vendors: Any) -> None:
    fake, at = vendors
    fake.voice = "silent"
    async with voice_of(at) as voice:
        began = asyncio.get_running_loop().time()
        options = CONNECT.tts_conn_options
        assert options.timeout <= 4.0
        assert await speak(voice) > 0.5
        assert asyncio.get_running_loop().time() - began < options.timeout + 3
    assert ("deepgram", QUESTION) in fake.said


async def test_the_first_vendor_speaks_again_once_it_is_back(vendors: Any) -> None:
    fake, at = vendors
    fake.voice = "down"
    back: list[bool] = []
    async with voice_of(at) as voice:
        voice.on("tts_availability_changed", lambda event: back.append(event.available))
        await speak(voice)
        fake.voice = None
        # Beside the vendor that speaks, the adapter tries the failed one, and waits longer after
        # each try that fails (LiveKit 1.9): a few answers later it is back, as in an interview.
        async with asyncio.timeout(10):
            while back[-1:] != [True]:
                await speak(voice)
                await asyncio.sleep(0.2)
        fake.said.clear()
        await speak(voice)
    assert {vendor for vendor, _ in fake.said} == {"elevenlabs"}


async def test_without_its_key_the_backup_speaks_alone(
    vendors: Any, caplog: pytest.LogCaptureFixture
) -> None:
    fake, at = vendors
    async with voice_of(at, elevenlabs_api_key="") as voice:
        assert not isinstance(voice, tts.FallbackAdapter)
        assert await speak(voice) > 0.5
    assert fake.said == [("deepgram", QUESTION)]
    assert "ELEVENLABS_API_KEY isn't set" in caplog.text


async def test_both_vendors_down_is_an_error_not_silence(
    vendors: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, at = vendors
    fake.voice = fake.aura = "down"
    errors: list[Any] = []
    async with voice_of(at) as voice:
        voice.on("error", errors.append)
        with pytest.raises(APIConnectionError):
            await speak(voice)
    assert any(not error.recoverable for error in errors)


def test_only_an_enterprise_setting_asks_for_nothing_to_be_kept() -> None:
    voice = build_voice(settings_with(hv_elevenlabs_zero_retention=True))
    assert isinstance(voice, tts.FallbackAdapter)
    assert voice._tts_instances[0]._opts.enable_logging is False  # type: ignore[attr-defined]


# The hearing


async def listen(ears: stt.STT[Any]) -> list[stt.SpeechEvent]:
    """Two seconds of sound, as the session sends it; the final transcripts that come back."""
    finals: list[stt.SpeechEvent] = []
    stream = ears.stream(conn_options=CONNECT.stt_conn_options)

    async def send() -> None:
        while not finals:
            stream.push_frame(
                rtc.AudioFrame(
                    data=b"\x00\x00" * 1_600,
                    sample_rate=16_000,
                    num_channels=1,
                    samples_per_channel=1_600,
                )
            )
            await asyncio.sleep(0.05)

    async def receive() -> None:
        async for event in stream:
            if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                finals.append(event)
                return

    async with asyncio.timeout(15):
        await asyncio.gather(send(), receive())
    await stream.aclose()
    return finals


async def test_deepgram_listens_with_the_jobs_terms_and_tells_speakers_apart(vendors: Any) -> None:
    fake, at = vendors
    async with aiohttp.ClientSession() as http:
        ears = build_hearing(settings_with(), ["Kubernetes"], http, at)
        [event] = await listen(ears)
        await ears.aclose()
    assert event.alternatives[0].text == "hello"
    assert event.alternatives[0].speaker_id == "S0"
    assert fake.queries["nova"]["keyterm"] == "Kubernetes"
    assert fake.queries["nova"]["mip_opt_out"] == "true"
    assert "scribe" not in fake.queries


@pytest.mark.parametrize("trouble", ["refused", "down", "cut"])
async def test_the_backup_listens_when_deepgram_cannot(vendors: Any, trouble: str) -> None:
    fake, at = vendors
    fake.nova = trouble
    async with aiohttp.ClientSession() as http:
        ears = build_hearing(settings_with(), ["Kubernetes"], http, at)
        [event] = await listen(ears)
        await ears.aclose()
    heard = event.alternatives[0]
    assert heard.text == "hello again"
    assert heard.speaker_id is None  # so no second voice is ever reported from it
    # The words' times go on from where the sound began, not from the change of vendor.
    assert heard.words and 0.7 <= heard.words[-1].end_time < 2.0  # type: ignore[operator]
    assert fake.queries["scribe"]["model_id"] == "scribe_v2_realtime"


def test_no_backup_without_its_key_or_when_it_is_switched_off() -> None:
    for values in ({"elevenlabs_api_key": ""}, {"hv_stt_backup": "none"}):
        ears = build_hearing(settings_with(**values), [])
        assert not isinstance(ears, stt.FallbackAdapter)


# An interview in Hindi (ADR-0161)

HINDI = PACKS["hi"]
HINDI_QUESTION = "व्यस्त service में connection pool से क्या मदद मिलती है?"


async def test_the_same_voice_speaks_hindi(vendors: Any) -> None:
    fake, at = vendors
    async with aiohttp.ClientSession() as http:
        voice = build_voice(settings_with(), http, at, HINDI)
        assert await speak(voice, HINDI_QUESTION) > 0.5
        await voice.aclose()
    assert {vendor for vendor, _ in fake.said} == {"elevenlabs"}
    assert " ".join(text for _, text in fake.said) == HINDI_QUESTION
    assert fake.queries["voice"]["language_code"] == "hi"
    assert fake.queries["voice"]["model_id"] == "eleven_flash_v2_5"


async def test_a_voice_that_knows_hindi_takes_over_in_hindi(vendors: Any) -> None:
    fake, at = vendors
    fake.voice = "down"
    async with aiohttp.ClientSession() as http:
        voice = build_voice(settings_with(), http, at, HINDI)
        assert await speak(voice, HINDI_QUESTION) > 0.5
        await voice.aclose()
    # Aura has no Hindi voice: an English one would read the letters it knows and skip the rest.
    assert "aura" not in fake.queries
    assert fake.queries["flux"]["model"] == "flux-divya-hi"
    assert fake.queries["flux"]["mip_opt_out"] == "true"
    assert ("flux", HINDI_QUESTION) in fake.said


async def test_hindi_with_english_words_in_it_is_expected_of_both_recognisers(
    vendors: Any,
) -> None:
    fake, at = vendors
    async with aiohttp.ClientSession() as http:
        ears = build_hearing(settings_with(), ["Kubernetes"], http, at, HINDI)
        await listen(ears)
        await ears.aclose()
        asked = fake.queries["nova"]
        assert asked["language"] == "multi" and asked["model"] == "nova-3"
        assert asked["endpointing"] == "100" and asked["keyterm"] == "Kubernetes"
        fake.nova = "down"
        ears = build_hearing(settings_with(), [], http, at, HINDI)
        [event] = await listen(ears)
        await ears.aclose()
    assert event.alternatives[0].text == "hello again"
    assert fake.queries["scribe"]["language_code"] == "hi"


async def test_an_english_interview_asks_for_what_it_did_before(vendors: Any) -> None:
    fake, at = vendors
    async with aiohttp.ClientSession() as http:
        voice = build_voice(settings_with(), http, at, PACKS["en"])
        ears = build_hearing(settings_with(), [], http, at, PACKS["en"])
        await speak(voice)
        await listen(ears)
        await ears.aclose()
        await voice.aclose()
    assert fake.queries["voice"]["language_code"] == "en"
    assert fake.queries["nova"]["language"] == "en" and "flux" not in fake.queries


def test_every_language_has_prices_for_what_it_uses() -> None:
    prices = PriceBook.load()
    for pack in PACKS.values():
        live = "multi-live" if pack.speech.hearing_language == "multi" else "live"
        heard = prices.cost(f"nova-3-{live}", seconds=Decimal(60))
        spoken = prices.cost(pack.speech.backup_voice or "aura-2-thalia-en", characters=1000)
        assert heard and spoken, pack.code


# What went wrong, in words


def test_a_failure_is_named_without_the_vendors_own_text() -> None:
    said = "I worked at Example Ltd"
    refused = APIStatusError(said, status_code=401)
    wrapped = APIConnectionError("could not connect")
    wrapped.__cause__ = refused
    assert why(refused) == why(wrapped) == "the key was refused"
    assert why(APIStatusError(said, status_code=402)).startswith("the plan doesn't allow")
    assert why(APIStatusError(said, status_code=429)) == "too many requests at once"
    assert why(APIStatusError(said, status_code=1008)) == "it refused the request"
    assert why(APITimeoutError()) == "it didn't answer in time"
    assert why(APIConnectionError(said)) == "the connection failed"
    assert why(None) == "it stopped answering"


# What was used


class Recorder:
    def __init__(self) -> None:
        self.notes: list[tuple[Any, ...]] = []

    async def note(self, ctx: Any, *what: Any, latency_ms: int) -> None:
        self.notes.append((ctx, *what, latency_ms))


async def test_each_vendor_is_recorded_for_what_it_really_did(vendors: Any) -> None:
    fake, at = vendors
    recorder, organization, interview = Recorder(), uuid4(), uuid4()
    async with aiohttp.ClientSession() as http:
        ears = build_hearing(settings_with(), [], http, at)
        voice = build_voice(settings_with(), http, at)
        meter = SpeechMeter(recorder, organization, interview, voice, ears)  # type: ignore[arg-type]
        await speak(voice)
        fake.voice = "down"
        await voice.aclose()
        voice = build_voice(settings_with(), http, at)
        voice.on("metrics_collected", meter.spoke)
        await speak(voice)
        await listen(ears)
        await eventually(lambda: len(meter._used) >= 3)
        await meter.write()
        await meter.write()  # nothing twice
        await ears.aclose()
        await voice.aclose()
    used = {(note[1], note[2], note[3]): note for note in recorder.notes}
    assert set(used) == {
        ("tts", "elevenlabs", "eleven_flash_v2_5"),
        ("tts", "deepgram", "aura-2-thalia-en"),
        ("stt", "deepgram", "nova-3-live"),
    }
    prices = PriceBook.load()
    for (service, _vendor, model), note in used.items():
        ctx, usage = note[0], note[4]
        assert ctx.organization_id == organization
        assert ctx.input_refs == {"interview_id": str(interview)}
        assert usage.characters or usage.audio_seconds
        cost = prices.cost(model, characters=usage.characters, seconds=usage.audio_seconds)
        assert cost is not None and cost > Decimal(0), (service, model)


# `hv voice-check`


async def test_the_voice_check_writes_what_it_heard_and_what_it_used(
    vendors: Any, tmp_path: Path
) -> None:
    fake, at = vendors
    out = tmp_path / "voice.wav"
    checked = await voice_check.say(settings_with(), "Welcome to your interview.", out, at=at)
    assert (checked.vendor.lower(), checked.model) == ("elevenlabs", "eleven_flash_v2_5")
    assert 20 <= checked.characters <= 40 and checked.failed is None
    assert checked.cost is not None and checked.cost < Decimal("0.01")
    with wave.open(str(out)) as file:
        assert file.getframerate() == RATE and file.getnframes() > RATE / 2

    fake.voice = "credits"
    checked = await voice_check.say(settings_with(), "Welcome to your interview.", out, at=at)
    assert checked.vendor.lower() == "deepgram"
    assert checked.failed == "the plan's credits are used up"

    fake.said.clear()
    checked = await voice_check.say(settings_with(), "Welcome.", out, backup=True, at=at)
    assert checked.vendor.lower() == "deepgram" and checked.failed is None
    assert {vendor for vendor, _ in fake.said} == {"deepgram"}


@pytest.mark.parametrize("text", ["", "x" * (voice_check.LONGEST + 1)])
def test_the_voice_check_never_says_much(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("sys.argv", ["voice-check", "--text", text])

    async def never(*_: Any, **__: Any) -> None:
        raise AssertionError("a refused text must never reach a vendor")

    monkeypatch.setattr(voice_check, "say", never)
    with pytest.raises(SystemExit, match="paid service"):
        voice_check.main()
