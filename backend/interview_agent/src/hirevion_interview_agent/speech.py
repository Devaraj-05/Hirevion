"""The interviewer's voice and its hearing, each with a second vendor behind it (ADR-0113).

- **Voice:** ElevenLabs speaks (the owner's choice of voice, 2026-12-22) and Deepgram Aura takes
  over when it can't. Without an ElevenLabs key, Aura speaks alone.
- **Hearing:** Deepgram listens, because it takes the job's own terms and tells speakers apart.
  ElevenLabs' realtime recogniser takes over when it can't; it does neither, so for that time no
  second voice is reported.

An interview's language decides what each is told (ADR-0161): its pack names the languages, and
Deepgram's voice for it, since Aura doesn't speak them all.

LiveKit's fallback adapters do the switching and go back when the first vendor answers again.
`SpeechWatch` says in the log and in the signals who took over and why: a vendor's trouble is ours,
never something about the candidate. `SpeechMeter` records what each vendor was used for.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from livekit.agents import NOT_GIVEN, APIConnectOptions, APITimeoutError, stt, tts
from livekit.agents.metrics import STTMetrics, TTSMetrics
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.plugins import deepgram, elevenlabs

from hirevion_core.ai.recorder import Recorder
from hirevion_core.ai.types import AiContext, Usage
from hirevion_core.interview_languages import LanguagePack, pack_for
from hirevion_core.observability import signals

from .settings import AgentSettings

log = logging.getLogger(__name__)

Kind = Literal["voice", "hearing"]

VOICE_TIMEOUT_SECONDS = 4.0
"""A voice that hasn't answered in this long isn't going to: the other one speaks."""
HEARING_TIMEOUT_SECONDS = 5.0
RECORD_EVERY_SECONDS = 300.0
"""How often the use so far is written down, so a crash loses little of it."""

CONNECT = SessionConnectOptions(
    tts_conn_options=APIConnectOptions(
        max_retry=2, retry_interval=1.0, timeout=VOICE_TIMEOUT_SECONDS
    ),
    stt_conn_options=APIConnectOptions(
        max_retry=2, retry_interval=1.0, timeout=HEARING_TIMEOUT_SECONDS
    ),
)
"""What happens when every vendor behind an adapter has failed: two more rounds, then the error
reaches the session, and the desktop shows that the interviewer can't be heard."""


@dataclass(frozen=True, slots=True)
class Vendors:
    """Where the two vendors answer. Tests put their own servers here."""

    elevenlabs: str = "https://api.elevenlabs.io/v1"
    deepgram: str = "https://api.deepgram.com/v1"

    @property
    def flux(self) -> str:
        """Deepgram's voices for other languages than Aura's are in the second version."""
        return f"{self.deepgram.removesuffix('/v1')}/v2/speak"


LIVE = Vendors()
ENGLISH = pack_for("en")


def build_deepgram_voice(
    settings: AgentSettings, pack: LanguagePack, http_session: Any = None, at: Vendors = LIVE
) -> tts.TTS[Any]:
    key = settings.deepgram_api_key.get_secret_value()
    if pack.speech.backup_voice is None:
        return deepgram.TTS(
            model=settings.hv_tts_voice,
            api_key=key,
            mip_opt_out=True,
            base_url=f"{at.deepgram}/speak",
            http_session=http_session,
        )
    return deepgram.TTSv2(
        model=pack.speech.backup_voice,
        encoding="linear16",
        sample_rate=24_000,
        api_key=key,
        mip_opt_out=True,
        base_url=at.flux,
        http_session=http_session,
    )


def build_voice(
    settings: AgentSettings,
    http_session: Any = None,
    at: Vendors = LIVE,
    pack: LanguagePack = ENGLISH,
) -> tts.TTS[Any]:
    """The interviewer's voice: ElevenLabs with Deepgram behind it, or Deepgram alone."""
    backup = build_deepgram_voice(settings, pack, http_session, at)
    if settings.voice_vendor != "elevenlabs":
        if settings.hv_tts_provider == "elevenlabs":
            log.warning("ELEVENLABS_API_KEY isn't set: the interviewer speaks with Deepgram")
        return backup
    pace = settings.hv_elevenlabs_speed
    first = elevenlabs.TTS(
        voice_id=settings.hv_elevenlabs_voice,
        model=settings.hv_elevenlabs_model,
        api_key=settings.elevenlabs_api_key.get_secret_value(),
        # The same rate as Aura's, uncompressed: nothing to resample, nothing to decode.
        encoding="pcm_24000",
        language=pack.speech.voice_language,
        voice_settings=NOT_GIVEN
        if pace is None
        else elevenlabs.VoiceSettings(stability=0.5, similarity_boost=0.75, speed=pace),
        # Only an enterprise plan may ask ElevenLabs to keep nothing (docs/privacy.md).
        enable_logging=not settings.hv_elevenlabs_zero_retention,
        base_url=at.elevenlabs,
        http_session=http_session,
    )
    # A retry with the same vendor is a second of silence in the conversation; the other answers.
    return tts.FallbackAdapter([first, backup], max_retry_per_tts=0)


def build_nova(
    settings: AgentSettings,
    terms: Sequence[str],
    http_session: Any = None,
    at: Vendors = LIVE,
    pack: LanguagePack = ENGLISH,
) -> stt.STT[Any]:
    """Deepgram, which listens first. `terms`: the words of this job, which it then expects."""
    pause = pack.speech.endpointing_ms
    own: dict[str, Any] = {} if pause is None else {"endpointing_ms": pause}
    return deepgram.STT(
        model=settings.hv_stt_model,
        language=pack.speech.hearing_language or settings.hv_stt_language,
        **own,
        api_key=settings.deepgram_api_key.get_secret_value(),
        keyterm=list(terms),
        mip_opt_out=True,
        enable_diarization=settings.hv_stt_diarize,
        base_url=f"{at.deepgram}/listen",
        http_session=http_session,
    )


def build_scribe(
    settings: AgentSettings,
    terms: Sequence[str] = (),
    http_session: Any = None,
    at: Vendors = LIVE,
    pack: LanguagePack = ENGLISH,
) -> stt.STT[Any]:
    """ElevenLabs' realtime recogniser, the backup. It takes no key terms."""
    also = pack.speech.backup_hearing_also
    own: dict[str, Any] = {"secondary_languages": list(also)} if also else {}
    return elevenlabs.STT(
        model="scribe_v2_realtime",
        language_code=pack.speech.backup_hearing_language or settings.hv_stt_language,
        **own,
        api_key=settings.elevenlabs_api_key.get_secret_value(),
        # Words' times, which tell a late answer from the next one (Q60).
        include_timestamps=True,
        tag_audio_events=False,
        enable_logging=not settings.hv_elevenlabs_zero_retention,
        base_url=at.elevenlabs,
        http_session=http_session,
    )


def build_hearing(
    settings: AgentSettings,
    terms: Sequence[str],
    http_session: Any = None,
    at: Vendors = LIVE,
    pack: LanguagePack = ENGLISH,
) -> stt.STT[Any]:
    """The interviewer's hearing: Deepgram, with ElevenLabs' realtime recogniser behind it."""
    nova = build_nova(settings, terms, http_session, at, pack)
    if not settings.hearing_backup:
        return nova
    return stt.FallbackAdapter(
        [nova, build_scribe(settings, terms, http_session, at, pack)],
        attempt_timeout=HEARING_TIMEOUT_SECONDS,
        max_retry_per_stt=1,
        retry_interval=0.5,
    )


def _chain(error: BaseException | None) -> list[BaseException]:
    """The error and what caused it: the plugins wrap the vendor's own answer."""
    found: list[BaseException] = []
    while error is not None and error not in found:
        found.append(error)
        error = error.__cause__
    return found


def why(error: Exception | None) -> str:
    """A vendor's failure in plain words, for the person who runs the platform. Never the
    vendor's own text: it can hold what was being said."""
    chain = _chain(error)
    text = " ".join(str(part) for part in chain).lower()
    codes = [getattr(part, "status_code", None) or getattr(part, "status", None) for part in chain]
    status = next((code for code in codes if isinstance(code, int) and code > 0), None)
    if status == 401:
        return "the key was refused"
    if status == 402 or "paid_plan" in text or "payment" in text:
        return "the plan doesn't allow this voice, or a payment is due"
    if "quota" in text or "credit" in text:
        return "the plan's credits are used up"
    if status == 429 or "too_many" in text or "concurren" in text:
        return "too many requests at once"
    if status == 404 or "voice_not_found" in text:
        return "the voice wasn't found"
    if any(isinstance(part, APITimeoutError | TimeoutError) for part in chain):
        return "it didn't answer in time"
    if status == 1008:  # a websocket closed for "policy": the plan, the voice or the request
        return "it refused the request"
    if status is not None and 500 <= status < 600:
        return f"it failed on its side (HTTP {status})"
    return "the connection failed" if error is not None else "it stopped answering"


def _name(part: Any) -> str:
    return str(getattr(part, "provider", "") or "unknown").lower()


class SpeechWatch:
    """Notes every change of vendor, and whether the voice broke off in the middle of something."""

    def __init__(self, voice: tts.TTS[Any], hearing: stt.STT[Any]) -> None:
        self.voice_failures = 0
        self._reasons: dict[int, Exception] = {}
        for service in (voice, hearing):
            for part in _parts(service):
                part.on("error", self._note_reason(part))
        if isinstance(voice, tts.FallbackAdapter):
            voice.on("tts_availability_changed", self._voice_changed)
        if isinstance(hearing, stt.FallbackAdapter):
            hearing.on("stt_availability_changed", self._hearing_changed)

    def _note_reason(self, part: Any) -> Callable[[Any], None]:
        def note(event: Any) -> None:
            error = getattr(event, "error", None)
            if isinstance(error, Exception):
                self._reasons[id(part)] = error

        return note

    def _voice_changed(self, event: tts.AvailabilityChangedEvent) -> None:
        if not event.available:
            self.voice_failures += 1
        self._changed("voice", event.tts, event.available)

    def _hearing_changed(self, event: stt.AvailabilityChangedEvent) -> None:
        self._changed("hearing", event.stt, event.available)

    def _changed(self, kind: Kind, part: Any, available: bool) -> None:
        vendor = _name(part)
        signals().speech_vendor(kind, vendor, available=available)
        if available:
            log.info("The interviewer's %s: %s answers again", kind, vendor)
            return
        reason = why(self._reasons.pop(id(part), None))
        log.warning(
            "The interviewer's %s: %s failed (%s): the backup is used",
            kind,
            vendor,
            reason,
        )


def _parts(service: Any) -> list[Any]:
    """The vendors behind a fallback adapter, or the one vendor."""
    return list(
        getattr(service, "_tts_instances", None)
        or getattr(service, "_stt_instances", None)
        or [service]
    )


@dataclass(slots=True)
class _Use:
    characters: int = 0
    seconds: float = 0.0
    first_audio: float = 0.0
    requests: int = 0


class SpeechMeter:
    """What the voice and the hearing used, for the vendor that really served, written as AI
    calls of the interview (PRD §79). The recogniser is billed by the second of audio sent, and
    the voice by the character."""

    def __init__(
        self,
        recorder: Recorder,
        organization_id: UUID,
        interview_id: UUID,
        voice: tts.TTS[Any],
        hearing: stt.STT[Any],
        pack: LanguagePack = ENGLISH,
    ) -> None:
        self._recorder = recorder
        # Live recognition has its own price, and more than one language at once another one
        # (prices.yaml).
        self._live = "multi-live" if pack.speech.hearing_language == "multi" else "live"
        self._organization_id = organization_id
        self._interview_id = interview_id
        self._used: dict[tuple[Literal["tts", "stt"], str, str], _Use] = {}
        voice.on("metrics_collected", self.spoke)
        hearing.on("metrics_collected", self.listened)

    def _of(self, service: Literal["tts", "stt"], metric: TTSMetrics | STTMetrics) -> _Use:
        about = metric.metadata
        vendor = (about.model_provider if about else None) or "unknown"
        model = (about.model_name if about else None) or "unknown"
        return self._used.setdefault((service, vendor.lower(), model), _Use())

    def spoke(self, metric: TTSMetrics) -> None:
        use = self._of("tts", metric)
        use.characters += metric.characters_count
        use.seconds += metric.audio_duration
        use.first_audio += max(0.0, metric.ttfb)
        use.requests += 1

    def listened(self, metric: STTMetrics) -> None:
        use = self._of("stt", metric)
        use.seconds += metric.audio_duration
        use.requests += 1

    async def write(self) -> None:
        """Records what was used since the last time. A failure to write never stops a call."""
        used, self._used = self._used, {}
        for (service, vendor, model), use in used.items():
            if not use.characters and not use.seconds:
                continue
            await self._recorder.note(
                AiContext(
                    self._organization_id,
                    f"interview.{'voice' if service == 'tts' else 'hearing'}",
                    input_refs={"interview_id": str(self._interview_id)},
                ),
                service,
                vendor,
                f"{model}-{self._live}" if service == "stt" and vendor == "deepgram" else model,
                Usage(
                    characters=use.characters,
                    audio_seconds=Decimal(str(round(use.seconds, 3))),
                    model_version=model,
                ),
                {"requests": use.requests},
                latency_ms=int(1000 * use.first_audio / use.requests) if service == "tts" else 0,
            )

    async def keep_writing(self) -> None:
        while True:
            await asyncio.sleep(RECORD_EVERY_SECONDS)
            await self.write()
