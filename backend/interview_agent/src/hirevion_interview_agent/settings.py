"""Typed settings for the interview agent, read from the environment or the root .env."""

from __future__ import annotations

from dataclasses import fields
from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.engine.silence import SilenceSettings

TurnDetection = Literal["vad", "multilingual", "inference"]
SpeechVendor = Literal["elevenlabs", "deepgram"]


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    livekit_url: str = "ws://127.0.0.1:7880"
    livekit_api_key: str
    livekit_api_secret: SecretStr
    # Speech runs in the agent itself. Its LLM calls go through hirevion_core's AI services,
    # routed by task (ADR-0034), so their keys live in AiSettings, not here.
    deepgram_api_key: SecretStr
    # ElevenLabs speaks (ADR-0113). Without its key the interviewer speaks with Deepgram.
    elevenlabs_api_key: SecretStr = SecretStr("")

    hv_stt_model: str = "nova-3"
    hv_stt_language: str = "en"
    # Deepgram labels each transcript's speaker, so a second voice can be flagged (C7-2).
    hv_stt_diarize: bool = True
    # Who listens when Deepgram can't: ElevenLabs' realtime recogniser, if its key is set.
    hv_stt_backup: Literal["elevenlabs", "none"] = "elevenlabs"
    # Who speaks. Deepgram's voice (`hv_tts_voice`) is the backup, or speaks alone.
    hv_tts_provider: SpeechVendor = "elevenlabs"
    hv_tts_voice: str = "aura-2-thalia-en"
    # "Monika Sogam" (English), the owner's choice of 2026-12-22.
    hv_elevenlabs_voice: str = "2zRM7PkgwBPiau2jvVXc"
    hv_elevenlabs_model: str = "eleven_flash_v2_5"
    # How fast it speaks, against the voice's own pace. Unset: the voice as its owner made it.
    hv_elevenlabs_speed: Annotated[float, Field(ge=0.8, le=1.2)] | None = None
    # Asks ElevenLabs to keep nothing of what is said; only an enterprise plan may ask.
    hv_elevenlabs_zero_retention: bool = False

    hv_turn_detection: TurnDetection = "vad"
    hv_endpointing_min_delay: float = 0.5
    # Start the LLM on interim transcripts before the turn is confirmed (lower latency, more
    # LLM calls when a turn turns out not to be over).
    hv_preemptive_generation: bool = False
    # The name the API dispatches interviews to (SP-09; explicit dispatch only).
    hv_agent_name: str = "hirevion-interviewer"
    # Sessions one worker takes before LiveKit stops sending it more (see load.py).
    hv_agent_max_sessions: PositiveInt = 10
    hv_metrics_file: str | None = None

    # Seconds of quiet before each prompt to a silent candidate (ADR-0109); what each means and
    # its default are in `SilenceSettings`.
    hv_silence_nudge: PositiveFloat | None = None
    hv_silence_repeat: PositiveFloat | None = None
    hv_silence_microphone: PositiveFloat | None = None
    hv_silence_give_up: PositiveFloat | None = None
    hv_silence_pause: PositiveFloat | None = None
    hv_silence_moment: PositiveFloat | None = None
    hv_silence_stop_confirm: PositiveFloat | None = None
    hv_silence_stop_give_up: PositiveFloat | None = None
    hv_silence_final: PositiveFloat | None = None

    @property
    def voice_vendor(self) -> SpeechVendor:
        """Who speaks first, with the keys there are."""
        if self.hv_tts_provider == "elevenlabs" and self.elevenlabs_api_key.get_secret_value():
            return "elevenlabs"
        return "deepgram"

    @property
    def hearing_backup(self) -> bool:
        return self.hv_stt_backup == "elevenlabs" and bool(
            self.elevenlabs_api_key.get_secret_value()
        )

    def silence(self) -> SilenceSettings:
        given = {f.name: getattr(self, f"hv_silence_{f.name}") for f in fields(SilenceSettings)}
        return SilenceSettings(**{name: s for name, s in given.items() if s is not None})
