"""The marked voices of `hv load-interviews` (audit Q154): what is lost on the way is missing from
what is heard, and the interviewer takes each sentence for what it is."""

from __future__ import annotations

import numpy as np
import pytest

from hirevion_core.engine.intents import classify, confirms, wants_to_stop
from hirevion_voice_bench.audio import Samples, frame_rms
from hirevion_voice_bench.load_sound import (
    ANSWERS,
    CONFIRM,
    HEARING_RATE,
    STOP,
    WORDS_MOST,
    Ears,
    sentence,
    spoken_seconds,
    voice_loop,
    words_of,
)

SILENCE = np.zeros(HEARING_RATE // 2, dtype=np.int16)


def hear(sound: Samples, piece: int = 800) -> str:
    ears = Ears()
    found = []
    for start in range(0, len(sound), piece):
        found += ears.feed(sound[start : start + piece])
    return " ".join(word.text for word in found)


def said(number: int) -> Samples:
    return np.concatenate([SILENCE, *words_of(number, HEARING_RATE), SILENCE])


@pytest.mark.parametrize("number", range(CONFIRM + 1))
def test_every_word_is_heard_once(number: int) -> None:
    assert len(sentence(number).split()) <= WORDS_MOST
    assert hear(said(number)) == sentence(number)


def test_the_size_of_the_pieces_makes_no_difference() -> None:
    assert hear(said(4), 160) == hear(said(4), 16_000) == sentence(4)


def test_a_lost_piece_of_sound_is_a_lost_word() -> None:
    words = list(words_of(0, HEARING_RATE))
    words[6] = np.zeros_like(words[6])
    kept = sentence(0).split()
    del kept[6]
    assert hear(np.concatenate([SILENCE, *words, SILENCE])) == " ".join(kept)


def test_neither_silence_nor_the_interviewers_voice_is_a_word() -> None:
    assert hear(np.concatenate([SILENCE] * 6)) == ""
    assert hear(voice_loop(HEARING_RATE, 10)) == ""


def test_two_sentences_with_a_pause_are_both_heard() -> None:
    assert hear(np.concatenate([said(1), said(2)])) == f"{sentence(1)} {sentence(2)}"


def test_each_answer_is_an_answer_and_no_two_are_the_same() -> None:
    answers = [sentence(number) for number in range(ANSWERS)]
    assert len(set(answers)) == ANSWERS
    assert {classify(answer) for answer in answers} == {"answer"}
    with pytest.raises(ValueError, match="30 answers"):
        sentence(-1)


def test_the_last_two_sentences_end_the_interview() -> None:
    assert wants_to_stop(sentence(STOP)) == "stop"
    assert confirms(sentence(CONFIRM)) is True


def test_the_interviewers_voice_has_no_holes_of_its_own() -> None:
    sound = voice_loop(48_000, 5)
    frame = 480
    quiet = longest = 0
    for start in range(0, len(sound) - frame, frame):
        quiet = quiet + 1 if frame_rms(sound[start : start + frame]) < 0.02 else 0
        longest = max(longest, quiet)
    assert longest * 0.01 < 0.2
    assert spoken_seconds("x" * 30) == 2.0
