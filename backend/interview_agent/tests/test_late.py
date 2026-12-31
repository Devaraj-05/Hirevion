"""A final transcript that is slow to come (product audit Q22, ADR-0113)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from livekit.agents import stt
from livekit.agents.types import TimedString

from hirevion_interview_agent.late import TranscriptWatch, added

INTERIM = "A pool keeps a fixed number of connections"
FINAL = "A pool keeps a fixed number of connections open for the workers."
KIND = stt.SpeechEventType


def event(kind: stt.SpeechEventType, text: str) -> stt.SpeechEvent:
    words = [
        TimedString(text=word, start_time=float(index), end_time=index + 0.9)
        for index, word in enumerate(text.split())
    ]
    data = stt.SpeechData(language="en", text=text, start_time=0.0, end_time=9.0, words=words)  # type: ignore[arg-type]
    return stt.SpeechEvent(type=kind, alternatives=[data])


def watching(seconds: float = 0.03) -> tuple[TranscriptWatch, list[str]]:
    taken: list[str] = []
    return TranscriptWatch(lambda: taken.append("turn"), seconds), taken


async def test_the_words_heard_so_far_are_the_answer_when_the_final_ones_are_late() -> None:
    watch, taken = watching()
    watch.speaking(True)
    assert watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))[0] is not None
    watch.speaking(False)
    await asyncio.sleep(0.1)
    assert taken == ["turn"] and watch.times == 1


async def test_a_final_transcript_in_time_leaves_the_turn_to_the_pipeline() -> None:
    watch, taken = watching()
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))
    watch.speaking(False)
    passed, late = watch.passes(event(KIND.FINAL_TRANSCRIPT, FINAL))
    await asyncio.sleep(0.1)
    assert taken == [] and passed is not None and not late


async def test_someone_who_goes_on_speaking_is_not_cut_off() -> None:
    watch, taken = watching()
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))
    watch.speaking(False)
    watch.speaking(True)
    await asyncio.sleep(0.1)
    assert taken == []


async def test_words_that_still_arrive_are_waited_for() -> None:
    """The voice activity can lose someone in the middle of a sentence. The recogniser still
    hears them then, and half of what they say is no answer."""
    watch, taken = watching(0.2)
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, "A pool keeps"))
    watch.speaking(False)
    for more in ("A pool keeps a fixed", INTERIM):
        await asyncio.sleep(0.12)
        assert watch.passes(event(KIND.INTERIM_TRANSCRIPT, more))[0] is not None
    await asyncio.sleep(0.12)
    assert taken == []
    # The same words again are no sign of more.
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))
    await asyncio.sleep(0.14)
    assert taken == ["turn"]


async def late_final(text: str) -> tuple[stt.SpeechEvent | None, bool, TranscriptWatch]:
    watch, _ = watching(0.0)
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))
    watch.speaking(False)
    await asyncio.sleep(0.02)
    assert watch.times == 1
    return *watch.passes(event(KIND.FINAL_TRANSCRIPT, text)), watch


async def test_the_late_transcript_gives_only_what_it_adds() -> None:
    passed, late, watch = await late_final(FINAL)
    assert late and passed is not None
    rest = passed.alternatives[0]
    assert rest.text == "open for the workers."
    assert rest.start_time == 8.0  # when "open" was said
    # The next one is the next answer's.
    assert watch.passes(event(KIND.FINAL_TRANSCRIPT, INTERIM))[1] is False


async def test_what_is_still_on_its_way_when_the_turn_ends_is_taken_once() -> None:
    watch, taken = watching()
    watch.passes(event(KIND.FINAL_TRANSCRIPT, "We used Redis for sessions."))
    assert watch.outstanding() == ""
    watch.passes(event(KIND.INTERIM_TRANSCRIPT, INTERIM))
    watch.speaking(False)
    assert watch.outstanding() == INTERIM
    assert watch.outstanding() == ""
    await asyncio.sleep(0.1)
    assert taken == []  # the turn is over: nothing is left to wait for
    passed, late = watch.passes(event(KIND.FINAL_TRANSCRIPT, FINAL))
    assert late and passed is not None and passed.alternatives[0].text == "open for the workers."


async def test_the_same_words_again_are_dropped() -> None:
    passed, late, _ = await late_final("a pool keeps a fixed number of connections.")
    assert passed is None and late


async def test_another_answer_is_not_taken_for_the_late_one() -> None:
    passed, late, _ = await late_final("Retries need backoff and jitter.")
    assert not late and passed is not None
    assert passed.alternatives[0].text == "Retries need backoff and jitter."


@pytest.mark.parametrize(
    ("taken", "final", "count"),
    [
        ("we used", "we used Redis", 2),
        ("we used radish", "We used Redis.", 2),  # the last word was still being guessed
        ("we used Redis", "it was slow", None),
        ("", "anything", None),
        ("...", "...", 1),
    ],
)
def test_what_two_transcripts_of_the_same_speech_share(taken: str, final: str, count: Any) -> None:
    assert added(taken, final) == count
