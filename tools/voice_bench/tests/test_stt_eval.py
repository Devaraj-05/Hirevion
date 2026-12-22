"""`hv eval-stt` (ADR-0114). No vendor is called: the recogniser is a stand-in whose mistakes are
known, so the numbers can be checked."""

from __future__ import annotations

import json
import wave
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from livekit import rtc
from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, stt

from hirevion_voice_bench.stt_eval import (
    MARKS,
    RATE,
    WAYS,
    Way,
    hear_all,
    listen,
    load,
    marks,
    report,
    script,
    script_page,
)
from hirevion_voice_bench.wer import compare

REPO = Path(__file__).resolve().parents[3]
CONSENT = "Agreed on paper on 5 January 2027"
MODELS = {"deepgram": "nova-3", "elevenlabs": "scribe_v2_realtime"}
SAID = {one.number: one.text for one in script()}


def recording(path: Path, mark: int, speaker: int = 0, seconds: float = 0.2) -> None:
    """A silent recording; its first sample says which answer it is, the next one whose."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        marks = mark.to_bytes(2, "little") + speaker.to_bytes(2, "little")
        file.writeframes(marks + b"\0\0" * int(RATE * seconds))


def make_set(folder: Path, speakers: int = 2, answers: int = 3, **more: Any) -> Path:
    people = []
    for number in range(speakers):
        name = f"s{number}"
        region = "Tamil Nadu" if number % 2 else "Punjab"
        people.append({"id": name, "consent": CONSENT, "region": region, **more})
        for answer in range(1, answers + 1):
            recording(folder / name / f"{answer:02}.wav", answer, number)
    (folder / "set.json").write_text(json.dumps({"speakers": people}), encoding="utf-8")
    return folder


class Ears:
    """Hears everything, but without key terms writes `cafe` for Kafka."""

    def __init__(self) -> None:
        self.asked: list[tuple[Way, tuple[str, ...]]] = []

    async def __call__(self, way: Way, pcm: bytes, key_terms: Sequence[str]) -> str:
        self.asked.append((way, tuple(key_terms)))
        text = SAID[int.from_bytes(pcm[:2], "little")]
        return text if key_terms else text.replace("Kafka", "cafe")


def test_the_script_has_forty_answers_full_of_terms() -> None:
    answers = script()
    assert len(answers) == 40 and len({one.text for one in answers}) == 40
    terms = [compare(one.text, one.text, [*one.skills, *one.also]).terms for one in answers]
    assert sum(terms) >= 120
    assert sum(count == 0 for count in terms) <= 6
    # What the speakers are given is this script.
    page = (REPO / "docs/evals/stt-reading-script.md").read_text(encoding="utf-8")
    assert page == script_page()


async def test_key_terms_on_and_off_are_told_apart(tmp_path: Path) -> None:
    folder = make_set(tmp_path, answers=4)
    ears = Ears()
    items = load(folder)
    assert len(items) == 8
    results = await hear_all(items, WAYS[:2], folder, ears, MODELS)
    on, off = results[WAYS[0]], results[WAYS[1]]
    assert all(one.count.wer == 0 for one in on)
    assert sum(one.count.terms_wrong for one in off) == 2  # Kafka, once for each speaker
    assert {terms for way, terms in ears.asked if way.key_terms} == {script()[0].skills}
    assert {terms for way, terms in ears.asked if not way.key_terms} == {()}
    # Counting again sends nothing.
    await hear_all(items, WAYS[:2], folder, ears, MODELS)
    assert len(ears.asked) == 16
    # Another model is another measurement.
    await hear_all(items, WAYS[:1], folder, ears, {**MODELS, "deepgram": "nova-4"})
    assert len(ears.asked) == 24


async def test_the_report_gives_groups_marks_and_confusions(tmp_path: Path) -> None:
    folder = make_set(tmp_path, speakers=4, answers=4)
    results = await hear_all(load(folder), WAYS, folder, Ears(), MODELS)
    text = report(results, MODELS, date(2027, 1, 9))
    assert "16 answers by 4 speakers" in text and "9 January 2027" in text.replace("09", "9")
    assert "| Deepgram | 0.0% (0.0% to 0.0%) |" in text
    assert "region: Punjab | 2 |" in text and "| Speakers | 4, and 20 are needed | **no** |" in text
    backup = report({WAYS[2]: results[WAYS[2]]}, MODELS, date(2027, 1, 9))
    assert "| Kafka | cafe | 4 |" in backup


async def test_generated_voices_are_never_a_result(tmp_path: Path) -> None:
    folder = make_set(tmp_path, synthetic=True)
    results = await hear_all(load(folder), WAYS[:1], folder, Ears(), MODELS)
    text = report(results, MODELS, date(2027, 1, 9))
    assert "These are generated voices" in text and "Against the marks" not in text


async def test_a_group_it_hears_badly_fails_the_marks(tmp_path: Path) -> None:
    folder = make_set(tmp_path, speakers=20, answers=2)
    results = await hear_all(load(folder), WAYS[:1], folder, Ears(), MODELS)
    heard = results[WAYS[0]]
    assert all(one.reached for one in marks(heard))
    for one in heard:
        if one.item.speaker.region == "Punjab":
            one.count.wrong += round(one.count.words * 0.2)
    found = {one.name: one for one in marks(heard)}
    assert found["Words wrong"].reached and not found["The group it works worst for"].reached
    assert "region Punjab is +9.7 points" in found["The group it works worst for"].said


def test_every_mark_has_its_reason() -> None:
    import yaml

    want = yaml.safe_load(MARKS.read_text(encoding="utf-8"))
    assert all(len(one["reason"]) > 40 for one in want.values())


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda s: s["speakers"][0].pop("consent"), "consent"),
        (lambda s: s["speakers"][0].update(consent="yes"), "consent"),
        (lambda s: s["speakers"][0].update(synthetic=True), "can't be in one set"),
        (lambda s: s["speakers"][1].update(id="s0"), "same id"),
        (
            lambda s: s.update(answers=[{"speaker": "x", "file": "a.wav", "transcript": "t"}]),
            "no speaker called x",
        ),
    ],
)
def test_a_set_that_breaks_the_rules_is_refused(tmp_path: Path, change: Any, error: str) -> None:
    folder = make_set(tmp_path)
    given = json.loads((folder / "set.json").read_text(encoding="utf-8"))
    change(given)
    (folder / "set.json").write_text(json.dumps(given), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        load(folder)


def test_answers_in_their_own_words_join_the_script(tmp_path: Path) -> None:
    folder = make_set(tmp_path, speakers=1, answers=1)
    recording(folder / "own.wav", 9)
    given = json.loads((folder / "set.json").read_text(encoding="utf-8"))
    given["answers"] = [
        {"speaker": "s0", "file": "own.wav", "transcript": "I know Go", "terms": ["Go"]}
    ]
    (folder / "set.json").write_text(json.dumps(given), encoding="utf-8")
    script_answer, own = load(folder)
    assert script_answer.read and not own.read and own.terms == ("Go",)


class Stream(stt.RecognizeStream):
    async def _run(self) -> None:
        seconds = 0.0
        async for frame in self._input_ch:
            if isinstance(frame, rtc.AudioFrame):
                seconds += frame.duration
        for text in (f"I heard {seconds:.1f}", "seconds "):
            self._event_ch.send_nowait(
                stt.SpeechEvent(
                    type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                    alternatives=[stt.SpeechData(language="en", text=text)],
                )
            )


class Recogniser(stt.STT[Any]):
    def __init__(self) -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True))

    async def _recognize_impl(self, *_: Any, **__: Any) -> stt.SpeechEvent:
        raise NotImplementedError

    def stream(self, **options: Any) -> Stream:
        return Stream(
            stt=self, conn_options=options.get("conn_options", DEFAULT_API_CONNECT_OPTIONS)
        )


async def test_the_recording_is_spoken_with_quiet_after_it() -> None:
    pcm = b"\0\0" * RATE  # one second, and half a second of quiet
    assert await listen(Recogniser(), pcm, pace=50) == "I heard 1.5 seconds"
