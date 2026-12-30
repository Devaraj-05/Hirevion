"""Says one sentence with the interviewer's voice and writes it to a file (ADR-0113).

    uv run hv voice-check                       # the voice as an interview would use it
    uv run hv voice-check --backup              # Deepgram's voice, which takes over from it
    uv run hv voice-check --text "Welcome to your interview."
    uv run hv voice-check --language hi         # in Hindi, with the voices of that language

It speaks through the interviewer's own code, so it proves the key, the plan, the voice and the
backup at once, and it says what it used: one short sentence, never more than `LONGEST` characters.
"""

from __future__ import annotations

import argparse
import asyncio
import wave
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from tempfile import gettempdir
from time import perf_counter

import aiohttp
from livekit.agents import APIConnectionError
from livekit.agents.metrics import TTSMetrics
from pydantic import SecretStr

from hirevion_core.ai.prices import PriceBook
from hirevion_core.engine.pronunciation import pronounce
from hirevion_core.interview_languages import CODES, LanguagePack, pack_for

from .settings import AgentSettings
from .speech import CONNECT, ENGLISH, LIVE, Vendors, build_voice, why

LONGEST = 120
SENTENCES = {
    "en": "Hello, and welcome to your interview. Could you tell me how a connection pool works?",
    "hi": "नमस्ते, इंटरव्यू में आपका स्वागत है। बताइए, connection pool कैसे काम करता है?",
}


class VoiceOnly(AgentSettings):
    """Only the voice's own keys are needed; a vendor without one simply can't speak."""

    deepgram_api_key: SecretStr = SecretStr("not-set")
    livekit_api_key: str = "not-used"
    livekit_api_secret: SecretStr = SecretStr("not-used")


@dataclass(frozen=True, slots=True)
class Checked:
    vendor: str
    model: str
    characters: int
    first_sound: float
    seconds: float
    cost: Decimal | None
    failed: str | None
    """Why the first vendor didn't speak, when the backup did."""


async def say(
    settings: AgentSettings,
    text: str,
    out: Path,
    *,
    backup: bool = False,
    at: Vendors = LIVE,
    pack: LanguagePack = ENGLISH,
) -> Checked:
    """Speaks `text`, respelled as in an interview (ADR-0114), and writes it to `out`; raises when
    neither vendor could."""
    if backup:
        settings = settings.model_copy(update={"hv_tts_provider": "deepgram"})
    used: list[TTSMetrics] = []
    failures: list[Exception] = []
    async with aiohttp.ClientSession() as http:
        voice = build_voice(settings, http, at, pack)
        voice.on("metrics_collected", used.append)
        for part in getattr(voice, "_tts_instances", [voice]):
            part.on("error", lambda event: failures.append(event.error))
        began = perf_counter()
        first: float | None = None
        sound = bytearray()
        try:
            async with voice.stream(conn_options=CONNECT.tts_conn_options) as stream:
                stream.push_text(pack.speech.prepare(pronounce(text)))
                stream.end_input()
                async for piece in stream:
                    first = first if first is not None else perf_counter() - began
                    sound += piece.frame.data.tobytes()
            rate = voice.sample_rate
        finally:
            await voice.aclose()
    if first is None or not used:
        raise APIConnectionError("no sound came back")
    with wave.open(str(out), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(bytes(sound))
    spoke = used[-1].metadata
    model = (spoke.model_name if spoke else None) or "unknown"
    characters = sum(metric.characters_count for metric in used)
    return Checked(
        vendor=(spoke.model_provider if spoke else None) or "unknown",
        model=model,
        characters=characters,
        first_sound=first,
        seconds=len(sound) / 2 / rate,
        cost=PriceBook.load().cost(model, characters=characters),
        failed=why(failures[0]) if failures else None,
    )


def main() -> None:
    from .agent import repo_env_file

    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--text")
    parser.add_argument("--language", choices=CODES, default=ENGLISH.code)
    parser.add_argument("--out", type=Path, default=Path(gettempdir()) / "hirevion-voice.wav")
    parser.add_argument("--backup", action="store_true", help="Only the backup vendor speaks.")
    args = parser.parse_args()
    pack = pack_for(args.language)
    # Only a text that wasn't given gets the usual one: an empty one is refused below.
    given = SENTENCES[pack.code] if args.text is None else str(args.text)
    text = " ".join(given.split())
    if not text or len(pronounce(text)) > LONGEST:
        raise SystemExit(f"Give 1 to {LONGEST} characters: this is a paid service.")
    settings = VoiceOnly(_env_file=repo_env_file())  # type: ignore[call-arg]
    try:
        checked = asyncio.run(say(settings, text, args.out, backup=args.backup, pack=pack))
    except Exception as error:
        raise SystemExit(f"Nobody spoke: {why(error)}.") from None
    if checked.failed is not None:
        print(f"The first vendor failed ({checked.failed}), so the backup spoke.")
    cost = "" if checked.cost is None else f", about ${checked.cost:.4f} at list price"
    print(f"{checked.vendor} spoke ({checked.model}): {checked.characters} characters{cost}.")
    print(f"First sound after {checked.first_sound * 1000:.0f} ms; {checked.seconds:.1f} s long.")
    print(f"Listen to it: {args.out.resolve()}")
    if checked.failed is not None:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
