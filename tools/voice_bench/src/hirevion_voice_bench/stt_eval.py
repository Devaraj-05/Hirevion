"""How well does the interview hear people (ADR-0114)?

    uv run hv eval-stt --script reading-script.md      # what the speakers read
    uv run hv eval-stt --set .ci-local/stt-set         # how long and how much; nothing is sent
    uv run hv eval-stt --set .ci-local/stt-set --yes --report docs/evals/2027-01-stt.md

It plays recordings to the recognisers the interview uses, set up as in an interview (the job's
skills as key terms), and compares what they write with what was said. Each is measured with key
terms and without. The results are by speaker, region, microphone and noise, because one average
hides the people it works badly for. What each vendor wrote is kept, so counting again is free.

A set is a folder with `set.json`; docs/evals/stt-guide.md says how to record one.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import wave
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import aiohttp
import yaml
from livekit import rtc
from livekit.agents import stt
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from hirevion_core.ai.prices import PriceBook
from hirevion_core.recordings.ffmpeg import portable_ffmpeg
from hirevion_interview_agent.settings import AgentSettings
from hirevion_interview_agent.speech import CONNECT, build_nova, build_scribe, why

from .wer import Count, Pair, compare, interval

SCRIPT = Path(__file__).with_name("stt_script.yaml")
MARKS = Path(__file__).with_name("stt_marks.yaml")
TAGS = ("region", "gender", "microphone", "noise")
AT_ONCE = 4
CHUNK_MS = 50
RATE = 16_000
MOST_KEY_TERMS = 50
"""As many as an interview gives (`phrasing.keyterms`)."""

Vendor = Literal["deepgram", "elevenlabs"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Speaker(Strict):
    id: str = Field(min_length=1)
    consent: str = Field(min_length=10)
    """When and how this person agreed. Without it their recordings aren't used."""
    region: str = "unknown"
    gender: str = "not given"
    microphone: str = "unknown"
    noise: str = "unknown"
    synthetic: bool = False
    """A generated voice: it can test the tool, never the recogniser."""


class Answer(Strict):
    """An answer in the speaker's own words, written down exactly as it was said."""

    speaker: str
    file: str
    transcript: str = Field(min_length=1)
    skills: list[str] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)


class Set(Strict):
    """`set.json`: who was recorded, and any answers that aren't from the reading script. The
    script's are found by their names: `<speaker>/01.wav` to `<speaker>/40.wav`."""

    speakers: list[Speaker] = Field(min_length=1)
    answers: list[Answer] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> Set:
        ids = [one.id for one in self.speakers]
        if len(set(ids)) < len(ids):
            raise ValueError("two speakers have the same id")
        if unknown := {one.speaker for one in self.answers} - set(ids):
            raise ValueError(f"no speaker called {', '.join(sorted(unknown))}")
        if len({one.synthetic for one in self.speakers}) > 1:
            raise ValueError("people and generated voices can't be in one set")
        return self


@dataclass(frozen=True, slots=True)
class Scripted:
    number: int
    job: str
    skills: tuple[str, ...]
    also: tuple[str, ...]
    text: str


@dataclass(frozen=True, slots=True)
class Item:
    speaker: Speaker
    path: Path
    transcript: str
    skills: tuple[str, ...]
    terms: tuple[str, ...]
    read: bool


@dataclass(frozen=True, slots=True)
class Way:
    """One recogniser, set up one way."""

    vendor: Vendor
    key_terms: bool

    @property
    def name(self) -> str:
        if self.vendor == "elevenlabs":
            return "ElevenLabs (the backup)"
        return "Deepgram" + ("" if self.key_terms else ", without key terms")


# The backup takes no key terms, so there is only one way to run it.
WAYS = (Way("deepgram", True), Way("deepgram", False), Way("elevenlabs", False))


def script(path: Path = SCRIPT) -> list[Scripted]:
    jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
    found: list[Scripted] = []
    for job in jobs:
        for text in job["answers"]:
            skills, also = tuple(job["skills"]), tuple(job["also"])
            found.append(Scripted(len(found) + 1, job["name"], skills, also, text))
    return found


def script_page() -> str:
    """The script as the speakers get it."""
    parts = [
        "# Reading script",
        "",
        "Read each answer as if you were in an interview, at your own speed and in your own way "
        "of speaking. Don't act and don't correct your accent: how you normally speak is what we "
        "need. If you slip, start that answer again.",
        "",
        "Make one recording for each answer and name it by its number: `01.wav`, `02.wav`, and "
        "so on.",
    ]
    job = ""
    for one in script():
        if one.job != job:
            job = one.job
            parts += ["", f"## {job}"]
        parts += ["", f"**{one.number:02}.** {one.text}"]
    return "\n".join(parts) + "\n"


def load(folder: Path) -> list[Item]:
    given = Set.model_validate_json((folder / "set.json").read_text(encoding="utf-8"))
    scripted = {f"{one.number:02}": one for one in script()}
    speakers = {one.id: one for one in given.speakers}
    items: list[Item] = []
    for speaker in given.speakers:
        home = folder / speaker.id
        for path in sorted(home.iterdir()) if home.is_dir() else ():
            answer = scripted.get(path.stem)
            if answer is not None and path.suffix.lower() in SOUNDS:
                items.append(
                    Item(speaker, path, answer.text, answer.skills, answer.also, read=True)
                )
    for own in given.answers:
        path = folder / own.file
        if not path.is_file():
            raise FileNotFoundError(f"{own.file} is missing")
        items.append(
            Item(
                speakers[own.speaker],
                path,
                own.transcript,
                tuple(own.skills),
                tuple(own.terms),
                read=False,
            )
        )
    if not items:
        raise ValueError(f"no recordings in {folder}")
    return items


SOUNDS = frozenset([".wav", ".m4a", ".mp3", ".webm", ".ogg", ".opus", ".flac"])


def sound(path: Path) -> bytes:
    """The recording as 16-bit mono at 16 kHz."""
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as file:
            if (file.getnchannels(), file.getsampwidth(), file.getframerate()) == (1, 2, RATE):
                return file.readframes(file.getnframes())
    ffmpeg = os.environ.get("HV_FFMPEG_PATH") or portable_ffmpeg() or shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is needed for these recordings: run `uv run hv ffmpeg`")
    command = [ffmpeg, "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE)]
    done = subprocess.run(  # noqa: S603 - our own ffmpeg, on the owner's recordings
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args  # noqa: E501
        [*command, "-f", "s16le", "-"],
        capture_output=True,
        check=False,
    )
    if done.returncode:
        raise RuntimeError(f"{path.name} can't be read as sound")
    return done.stdout


class HearingOnly(AgentSettings):
    """Only the recognisers' keys are needed."""

    livekit_api_key: str = "not-used"
    livekit_api_secret: SecretStr = SecretStr("not-used")


Hears = Callable[[Way, bytes, Sequence[str]], Awaitable[str]]


async def listen(recogniser: stt.STT[Any], pcm: bytes, *, pace: float = 1.0) -> str:
    """What the recogniser writes when the recording is spoken to it, at the speed of speech."""
    finals: list[str] = []
    async with recogniser.stream(conn_options=CONNECT.stt_conn_options) as stream:

        async def speak() -> None:
            size = RATE * CHUNK_MS // 1000 * 2
            # Half a second of quiet at the end, as after a real answer.
            for at in range(0, len(pcm) + RATE, size):
                data = pcm[at : at + size].ljust(size, b"\0")
                stream.push_frame(rtc.AudioFrame(data, RATE, 1, size // 2))
                await asyncio.sleep(CHUNK_MS / 1000 / pace)
            stream.end_input()

        speaking = asyncio.create_task(speak())
        try:
            async for event in stream:
                if event.type is stt.SpeechEventType.FINAL_TRANSCRIPT and event.alternatives:
                    finals.append(event.alternatives[0].text)
        finally:
            speaking.cancel()
    return " ".join(" ".join(finals).split())


def live(settings: AgentSettings, http: aiohttp.ClientSession) -> Hears:
    async def hears(way: Way, pcm: bytes, key_terms: Sequence[str]) -> str:
        build = build_nova if way.vendor == "deepgram" else build_scribe
        recogniser = build(settings, key_terms, http)
        try:
            return await listen(recogniser, pcm)
        finally:
            await recogniser.aclose()

    return hears


def _kept(folder: Path, way: Way, pcm: bytes, key_terms: Sequence[str], model: str) -> Path:
    asked = json.dumps([way.vendor, model, list(key_terms)]).encode()
    return folder / "heard" / f"{hashlib.sha256(asked + pcm).hexdigest()[:24]}.txt"


@dataclass(frozen=True, slots=True)
class Heard:
    item: Item
    text: str
    count: Count


async def hear_all(
    items: Sequence[Item],
    ways: Sequence[Way],
    folder: Path,
    hears: Hears,
    models: Mapping[str, str],
) -> dict[Way, list[Heard]]:
    """Every recording heard every way, four at once. What a vendor wrote is kept beside the set."""
    (folder / "heard").mkdir(exist_ok=True)
    turns = asyncio.Semaphore(AT_ONCE)

    async def one(way: Way, item: Item) -> Heard:
        async with turns:
            pcm = await asyncio.to_thread(sound, item.path)
            key_terms = item.skills[:MOST_KEY_TERMS] if way.key_terms else ()
            kept = _kept(folder, way, pcm, key_terms, models[way.vendor])
            if kept.exists():
                text = kept.read_text(encoding="utf-8")
            else:
                text = await hears(way, pcm, key_terms)
                kept.write_text(text, encoding="utf-8")
        named = [*item.skills, *item.terms]
        return Heard(item, text, compare(item.transcript, text, named))

    results: dict[Way, list[Heard]] = {}
    async with asyncio.TaskGroup() as group:
        tasks = {way: [group.create_task(one(way, item)) for item in items] for way in ways}
    for way, done in tasks.items():
        results[way] = [task.result() for task in done]
    return results


def _wer(count: Count) -> float | None:
    return count.wer


def _term_errors(count: Count) -> float | None:
    return count.term_errors


def _by_speaker(heard: Sequence[Heard]) -> list[list[Count]]:
    groups: dict[str, list[Count]] = {}
    for one in heard:
        groups.setdefault(one.item.speaker.id, []).append(one.count)
    return list(groups.values())


def _rate(heard: Sequence[Heard], rate: Callable[[Count], float | None]) -> str:
    value = rate(Count.total(one.count for one in heard))
    if value is None:
        return "-"
    between = interval(_by_speaker(heard), rate)
    return f"{value:.1%}" + (f" ({between[0]:.1%} to {between[1]:.1%})" if between else "")


@dataclass(frozen=True, slots=True)
class Mark:
    name: str
    reached: bool
    said: str


def marks(heard: Sequence[Heard], path: Path = MARKS) -> list[Mark]:
    """The recogniser of the interview against the marks in `stt_marks.yaml`."""
    want = yaml.safe_load(path.read_text(encoding="utf-8"))
    whole = Count.total(one.count for one in heard)
    found: list[Mark] = []
    people = len({one.item.speaker.id for one in heard})
    least = int(want["speakers"]["at_least"])
    found.append(Mark("Speakers", people >= least, f"{people}, and {least} are needed"))
    for name, rate, key in (
        ("Words wrong", _wer, "word_errors"),
        ("Technical terms wrong", _term_errors, "term_errors"),
    ):
        value, most = rate(whole), float(want[key]["at_most"])
        said = "nothing to count" if value is None else f"{value:.1%}, at most {most:.0%}"
        found.append(Mark(name, value is not None and value <= most, said))
    most = float(want["group_gap"]["at_most"])
    fewest = int(want["group_gap"]["speakers_in_group"])
    gaps: list[tuple[float, str]] = []
    for tag in TAGS:
        for kind, group in _groups(heard, tag).items():
            if len(_by_speaker(group)) >= fewest and whole.wer is not None:
                wer = Count.total(one.count for one in group).wer
                if wer is not None:
                    gaps.append((wer - whole.wer, f"{tag} {kind}"))
    if gaps:
        gap, group_name = max(gaps)
        said = f"{group_name} is {gap * 100:+.1f} points from the average, at most {most * 100:.0f}"
        found.append(Mark("The group it works worst for", gap <= most, said))
    else:
        found.append(Mark("The group it works worst for", False, f"no group of {fewest} speakers"))
    return found


def _groups(heard: Sequence[Heard], tag: str) -> dict[str, list[Heard]]:
    groups: dict[str, list[Heard]] = {}
    for one in heard:
        groups.setdefault(str(getattr(one.item.speaker, tag)), []).append(one)
    return dict(sorted(groups.items()))


def _confused(pairs: Sequence[Pair], named: bool) -> list[str]:
    counted = Counter((one.said, one.heard) for one in pairs if one.said)
    rows = [
        f"| {said} | {heard or '(nothing)'} | {n} |" for (said, heard), n in counted.most_common(25)
    ]
    first = "Term" if named else "Said"
    return [f"| {first} | Written | Times |", "|---|---|---|", *rows] if rows else ["None."]


def report(results: Mapping[Way, Sequence[Heard]], models: Mapping[str, str], today: date) -> str:
    """The results as a page. With generated voices it says so first, and gives no verdict."""
    main = next(iter(results.values()))
    generated = main[0].item.speaker.synthetic
    people = {one.item.speaker.id for one in main}
    said = Count.total(one.count for one in main)
    lines = [
        f"# Speech recognition: {'a test of the tool' if generated else 'how well it hears'}",
        "",
    ]
    if generated:
        lines += [
            "**These are generated voices. The numbers show that the tool works. They say nothing "
            "about how well the interview hears people.**",
            "",
        ]
    lines += [
        f"Measured on {today:%d %B %Y} with `uv run hv eval-stt`: {len(main)} answers by "
        f"{len(people)} speakers, {said.words} words, {said.terms} technical terms. "
        + ", ".join(f"{vendor}: {model}" for vendor, model in models.items())
        + ".",
        "",
        "| Recogniser | Words wrong | Technical terms wrong | Terms nobody said, per 1,000 words |",
        "|---|---|---|---|",
    ]
    for way, heard in results.items():
        whole = Count.total(one.count for one in heard)
        invented = f"{whole.terms_invented / whole.words * 1000:.1f}" if whole.words else "-"
        lines.append(
            f"| {way.name} | {_rate(heard, _wer)} | {_rate(heard, _term_errors)} | {invented} |"
        )
    lines += [
        "",
        "In brackets: the range the true value lies in with 95% confidence, for speakers like "
        "these. It is drawn over speakers, so it needs at least two.",
    ]
    if not generated:
        lines += ["", "## Against the marks", "", "| Mark | Result | Reached |", "|---|---|---|"]
        lines += [
            f"| {one.name} | {one.said} | {'yes' if one.reached else '**no**'} |"
            for one in marks(main)
        ]
    lines += ["", "## By group", "", "| Group | Speakers | Words wrong | Terms wrong |"]
    lines.append("|---|---|---|---|")
    for tag in TAGS:
        for value, group in _groups(main, tag).items():
            lines.append(
                f"| {tag}: {value} | {len(_by_speaker(group))} | {_rate(group, _wer)} | "
                f"{_rate(group, _term_errors)} |"
            )
    for read, name in ((True, "read from the script"), (False, "in their own words")):
        if kind := [one for one in main if one.item.read is read]:
            lines.append(
                f"| {name} | {len(_by_speaker(kind))} | {_rate(kind, _wer)} | "
                f"{_rate(kind, _term_errors)} |"
            )
    known = {
        pair
        for one in main
        for pair in one.count.confusions
        if pair.said and (pair.said[:1].isupper() or not pair.said.isalpha())
    }
    pairs = [pair for one in main for pair in one.count.confusions]
    lines += ["", "## Terms it got wrong", "", *_confused([p for p in pairs if p in known], True)]
    lines += ["", "## Other words", "", *_confused([p for p in pairs if p not in known], False)]
    return "\n".join(lines) + "\n"


def minutes(items: Sequence[Item]) -> float:
    return sum(len(sound(item.path)) for item in items) / 2 / RATE / 60


def main() -> None:
    from hirevion_interview_agent.agent import repo_env_file

    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--script", type=Path, help="Write the reading script here, and stop.")
    parser.add_argument("--set", type=Path, default=Path(".ci-local/stt-set"))
    parser.add_argument("--yes", action="store_true", help="Send the recordings: a paid service.")
    parser.add_argument("--no-backup", action="store_true", help="Leave the backup out.")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.script:
        args.script.write_text(script_page(), encoding="utf-8", newline="\n")
        print(f"Written to {args.script.resolve()}")
        return
    try:
        items = load(args.set)
    except (OSError, ValueError) as error:
        raise SystemExit(f"The set can't be used: {error}") from None
    ways = [way for way in WAYS if way.vendor == "deepgram" or not args.no_backup]
    settings = HearingOnly(_env_file=repo_env_file())  # type: ignore[call-arg]
    models: dict[str, str] = {"deepgram": settings.hv_stt_model}
    if not args.no_backup:
        models["elevenlabs"] = "scribe_v2_realtime"
    try:
        long = minutes(items)
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
    prices = PriceBook.load()
    cost = sum(
        (prices.cost(models[way.vendor], seconds=long * 60) or Decimal(0) for way in ways),
        Decimal(0),
    )
    print(f"{len(items)} recordings, {long:.1f} minutes, heard {len(ways)} ways.")
    print(f"About ${cost:.2f} at list price, less what was heard before.")
    if not args.yes:
        print("Nothing was sent. Add --yes to go on.")
        return

    async def run() -> dict[Way, list[Heard]]:
        async with aiohttp.ClientSession() as http:
            return await hear_all(items, ways, args.set, live(settings, http), models)

    try:
        results = asyncio.run(run())
    except* Exception as errors:
        first = errors.exceptions[0]
        reason = str(first) if isinstance(first, RuntimeError) else why(first)
        raise SystemExit(f"Stopped: {reason}. What was heard is kept.") from None
    text = report(results, models, date.today())
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8", newline="\n")
        print(f"Written to {args.report.resolve()}")
    if items[0].speaker.synthetic or not all(one.reached for one in marks(results[ways[0]])):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
