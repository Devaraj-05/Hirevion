"""An answer's time is from its first speech to its last (the owner's run of 2026-11-21: each
pause mid-answer moved its start, so answers were stored as only their last stretch of speech;
ADR-0047)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from livekit import rtc

from hirevion_interview_agent.turns import AudioTimeline, Said, SpeechLog, SpeechWindow, split

T0 = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def test_a_pause_mid_answer_never_moves_its_start() -> None:
    window = SpeechWindow()
    window.speaking(at(0))
    window.stopped(at(4))
    window.speaking(at(6))  # the candidate goes on after a pause
    window.stopped(at(15))
    assert window.take(at(16)) == (at(0), at(15))


def test_taking_the_window_starts_the_next_answer_afresh() -> None:
    window = SpeechWindow()
    window.speaking(at(0))
    window.stopped(at(3))
    window.take(at(4))
    window.speaking(at(20))
    assert window.take(at(25)) == (at(20), at(25))  # not stopped yet: up to now


def test_no_speech_heard_has_no_start() -> None:
    assert SpeechWindow().take(at(5)) == (None, at(5))


def test_speech_that_resumes_has_no_end_until_it_stops_again() -> None:
    # "Done answering" can take the window while the candidate still speaks (review, 2026-11-21).
    window = SpeechWindow()
    window.speaking(at(0))
    window.stopped(at(4))
    window.speaking(at(6))
    assert window.take(at(12)) == (at(0), at(12))


def test_a_stop_without_a_start_belongs_to_no_answer() -> None:
    window = SpeechWindow()
    window.stopped(at(13))  # the end of speech the last take() already counted
    window.speaking(at(40))
    assert window.take(at(45)) == (at(40), at(45))


def test_clearing_drops_a_sound_no_answer_came_from() -> None:
    # A cough during the question: speech the recogniser dropped mustn't start the next answer.
    window = SpeechWindow()
    window.speaking(at(30))
    window.stopped(at(31))
    window.clear()
    window.speaking(at(45))
    window.stopped(at(75))
    assert window.take(at(76)) == (at(45), at(75))


# When each transcript was spoken, from the recogniser's own positions (ADR-0109; audit Q60).


class Clock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def play(timeline: AudioTimeline, clock: Clock, seconds: float, step: float = 0.1) -> None:
    for _ in range(round(seconds / step)):
        clock.now += step
        timeline.sent(step)


def when(moment: datetime | None) -> float:
    assert moment is not None
    return round(moment.timestamp(), 1)


def test_a_position_in_the_audio_becomes_a_time_of_day() -> None:
    clock = Clock()
    timeline = AudioTimeline(clock)
    assert timeline.at(3.0) is None  # nothing heard yet
    # The recogniser counts from a start it doesn't tell: its second 107 is our second 7.
    play(timeline, clock, 5)
    timeline.heard(104.5)
    play(timeline, clock, 5)
    timeline.heard(109.8)  # the freshest word yet: 0.2 s behind the audio
    assert when(timeline.at(107.0)) == 1007.2  # out by that delay, and always late


def test_time_with_the_microphone_off_is_not_lost() -> None:
    clock = Clock()
    timeline = AudioTimeline(clock)
    play(timeline, clock, 5)
    timeline.heard(5.0)
    clock.now += 30  # no audio at all: the recogniser's seconds stood still
    play(timeline, clock, 5)
    assert when(timeline.at(4.0)) == 1004.0
    assert when(timeline.at(6.0)) == 1036.0


def test_audio_that_was_held_up_does_not_move_what_follows() -> None:
    clock = Clock()
    timeline = AudioTimeline(clock)
    play(timeline, clock, 5)
    timeline.heard(5.0)
    clock.now += 2
    for _ in range(20):  # two seconds of audio at once, after a stall
        timeline.sent(0.1)
    play(timeline, clock, 3)
    assert when(timeline.at(8.0)) == 1008.0


def said(text: str, start: float, end: float, confidence: float = 0.9) -> Said:
    return Said(text, at(start), at(end), confidence)


def test_a_turn_is_matched_to_the_transcripts_it_is_made_of() -> None:
    log = SpeechLog()
    log.heard(said("Dropped by the pipeline.", 0, 1), at(1))
    log.heard(said("I would use a pool.", 2, 4), at(5))
    log.heard(said("Of ten connections.", 5, 7), at(8))
    log.heard(said("Next one.", 9, 10), at(11))  # arrived while the turn was being closed
    parts = log.take("I would use a pool.  Of ten connections.")
    assert [p.text for p in parts] == ["I would use a pool.", "Of ten connections."]
    assert [p.text for p in log.take("Next one.")] == ["Next one."]
    log.heard(said("Something else.", 12, 13), at(14))
    assert log.take("Not what was heard") == []
    assert log.take("Something else.") == []  # nothing old is ever matched to a later turn


def test_a_transcript_with_an_impossible_time_has_none() -> None:
    log = SpeechLog()
    log.heard(said("I would use a pool.", 2, 4), at(60))
    [part] = log.take("I would use a pool.")
    assert part.started_at is None and part.ended_at is None


def test_words_from_before_the_question_are_kept_apart() -> None:
    tail, answer = said("and a timeout", 8, 9.5, 0.8), said("An index is a tree", 20, 24, 0.9)
    before, after = split([tail, answer], at(11.5))
    assert before == tail and after == answer
    assert split([answer], at(11.5)) == (None, answer)
    assert split([tail], at(11.5)) == (tail, None)
    # The introduction has no question before it.
    whole = split([tail, answer], None)[1]
    assert whole is not None and whole.text == "and a timeout An index is a tree"
    assert (whole.started_at, whole.ended_at, whole.confidence) == (at(8), at(24), 0.85)


async def test_the_audio_passes_through_unchanged_while_it_is_timed() -> None:
    clock = Clock()
    frame = rtc.AudioFrame(
        data=b"\0\0" * 480, sample_rate=48_000, num_channels=1, samples_per_channel=480
    )

    async def audio() -> AsyncIterator[rtc.AudioFrame]:
        for _ in range(100):
            clock.now += 0.01
            yield frame

    timeline = AudioTimeline(clock)
    assert [f async for f in timeline.follow(audio())] == [frame] * 100
    timeline.heard(1.0)
    assert when(timeline.at(0.5)) == 1000.5
