"""The agent's side of a turn, without a room (ADR-0109): the last words of an answer that arrive
late join that answer (product audit Q60), and a silent candidate is prompted (Q47)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from livekit import rtc
from livekit.agents import Agent, ModelSettings, stt

from hirevion_core.interview_session.conductor import QuestionView, SessionView
from hirevion_interview_agent.agent import Interviewer, Speaker
from hirevion_interview_agent.bridge import InterviewBridge, Spoken, state_message
from hirevion_interview_agent.turns import AudioTimeline, Said

NOW = datetime.now(UTC)


def view_of(question_id: str, *, asked_at: datetime, type_: str = "technical", **more: Any) -> Any:
    return SessionView(
        status="in_progress",
        started_at=None,
        deadline_at=None,
        remaining_seconds=600,
        third_eye="disabled",
        workspace="none",
        question=QuestionView(
            id=question_id,
            index=2,
            text="How does a pool work?",
            type=type_,
            time_limit_seconds=180,
            workspace="none",
            languages=[],
            asked_at=asked_at,
        ),
        voice="listening",
        stage="core",
        message=None,
        notice=None,
        **more,
    )


class Handle:
    def __init__(self) -> None:
        self.interrupted = False


class Session:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.handles: list[Handle] = []

    def say(self, text: str, **_: Any) -> Handle:
        self.said.append(text)
        self.handles.append(Handle())
        return self.handles[-1]


class Room:
    def __init__(self) -> None:
        self.states: list[dict[str, Any]] = []
        self.local_participant = self

    async def publish_data(self, data: str, **_: Any) -> None:
        self.states.append(json.loads(data))


class Acks:
    def pick(self, _turn: int) -> str:
        return "Thank you."

    def audio(self, _phrase: str) -> None:
        return None


class Bridge(InterviewBridge):
    """The real bridge's own thinking, with what it would ask the conductor written down."""

    def __init__(self, view: Any, says: str = "") -> None:
        super().__init__(None, uuid4(), uuid4(), job_id="test")  # type: ignore[arg-type]
        self.last_view = view
        self.heard_: list[dict[str, Any]] = []
        self.controls: list[str] = []
        self._says = says

    def _reply(self, text: str) -> Spoken:
        assert self.last_view is not None
        return Spoken(text, state_message(self.last_view), False)

    async def heard(self, text: str, **speech: Any) -> Spoken | None:
        self.heard_.append({"text": text, **speech})
        return self._reply("" if len(self.heard_) == 1 and not self._says else "Next question.")

    async def control(self, action: str) -> Spoken | None:
        self.controls.append(action)
        return self._reply("How does a pool work?")

    async def silence(self, quiet: float) -> Spoken | None:
        return self._reply(f"Quiet for {quiet:.0f}.")


def speaker_for(bridge: Bridge) -> tuple[Speaker, Session, Room]:
    session, room = Session(), Room()
    speaker = Speaker(
        SimpleNamespace(room=room),  # type: ignore[arg-type]
        session,  # type: ignore[arg-type]
        bridge,
        Acks(),  # type: ignore[arg-type]
    )
    return speaker, session, room


def heard(speaker: Speaker, text: str, start: float, end: float, confidence: float = 0.9) -> None:
    said = Said(text, NOW + timedelta(seconds=start), NOW + timedelta(seconds=end), confidence)
    speaker._said.heard(said, NOW + timedelta(seconds=end + 1))


async def test_an_ordinary_answer_goes_in_whole_with_the_time_it_was_spoken() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW), says="next")
    speaker, session, _ = speaker_for(bridge)
    heard(speaker, "A pool keeps connections open.", 8, 11)
    heard(speaker, "Each worker borrows one.", 12, 14)
    await speaker.answered("A pool keeps connections open. Each worker borrows one.", 0.9)
    [turn] = bridge.heard_
    assert turn["text"] == "A pool keeps connections open. Each worker borrows one."
    assert turn["started_at"] == NOW + timedelta(seconds=8)
    assert turn["ended_at"] == NOW + timedelta(seconds=14)
    assert turn["timed"] and turn["acknowledged"] and turn["pace"] is None
    assert session.said == ["Thank you.", "Next question."]


async def test_the_last_words_of_an_answer_are_not_taken_for_the_next_one() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    heard(speaker, "and then it goes back to the pool.", -3, -1)
    await speaker.answered("and then it goes back to the pool.", 0.9)
    [turn] = bridge.heard_
    assert turn["timed"] and turn["started_at"] < NOW
    assert not turn["acknowledged"] and session.said == []  # nothing is said over the question
    assert bridge.controls == []


async def test_a_question_those_words_talked_over_is_asked_again() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    await speaker.say(bridge._reply("How does a pool work?"))
    session.handles[-1].interrupted = True
    heard(speaker, "and then it goes back.", -3, -1)
    await speaker.answered("and then it goes back.", 0.9)
    [turn] = bridge.heard_
    assert turn["unheard"] and not turn["acknowledged"]  # the engine asks it again


async def test_late_words_leave_a_question_that_is_being_read_out_alone() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    await speaker.say(bridge._reply("How does a pool work?"))
    heard(speaker, "and then it goes back.", -3, -1)
    await speaker.answered("and then it goes back.", 0.9)
    assert not bridge.heard_[0]["unheard"] and not session.handles[-1].interrupted


async def test_a_late_tail_and_an_answer_in_one_turn_are_told_apart() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    heard(speaker, "and then it goes back.", -3, -1)
    heard(speaker, "An index is a sorted structure.", 9, 13)
    await speaker.answered("and then it goes back. An index is a sorted structure.", 0.9)
    assert [t["text"] for t in bridge.heard_] == [
        "and then it goes back.",
        "An index is a sorted structure.",
    ]
    assert [t["acknowledged"] for t in bridge.heard_] == [False, True]
    assert session.said == ["Thank you.", "Next question."]


async def test_words_nobody_timed_stay_with_the_open_question() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW), says="next")
    speaker, _, _ = speaker_for(bridge)
    speaker._said.heard(Said("A pool keeps them open."), NOW)
    await speaker.answered("A pool keeps them open.", 0.7)
    [turn] = bridge.heard_
    assert not turn["timed"] and turn["confidence"] == 0.7 and turn["acknowledged"]


async def test_a_reply_about_stopping_is_not_thanked_like_an_answer() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW, confirming=True), says="bye")
    speaker, session, _ = speaker_for(bridge)
    await speaker.answered("Yes I would like to end it there", None)
    assert not bridge.heard_[0]["acknowledged"] and session.said == ["Next question."]


async def test_a_quiet_candidate_is_prompted_and_the_desktop_is_told() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW, silence_after=12.0))
    speaker, session, room = speaker_for(bridge)
    now = [0.0]
    speaker.quiet._now = lambda: now[0]
    speaker.quiet.said()
    speaker.quiet.interviewer(True)
    speaker.quiet.interviewer(False)
    now[0] = 11.0
    await speaker.silence()
    assert session.said == []
    now[0] = 12.0
    await speaker.silence()
    assert session.said == ["Quiet for 12."]
    assert room.states[-1]["question"]["id"] == "q2"


def event(kind: stt.SpeechEventType, text: str, start: float, end: float) -> stt.SpeechEvent:
    words = [
        SimpleNamespace(start_time=start + index * 0.3) for index, _ in enumerate(text.split())
    ]
    return stt.SpeechEvent(
        type=kind,
        alternatives=[
            stt.SpeechData(
                language="en",  # type: ignore[arg-type]
                text=text,
                start_time=start,
                end_time=end,
                confidence=0.8,
                words=words,  # type: ignore[arg-type]
            )
        ],
    )


async def test_transcripts_are_timed_as_the_recogniser_gives_them() -> None:
    speaker, _, _ = speaker_for(Bridge(view_of("q2", asked_at=NOW)))
    now = datetime.now(UTC)
    clock = [now.timestamp() - 10]
    timeline = AudioTimeline(lambda: clock[0])
    for _ in range(100):
        clock[0] += 0.1
        timeline.sent(0.1)
    final, interim = stt.SpeechEventType.FINAL_TRANSCRIPT, stt.SpeechEventType.INTERIM_TRANSCRIPT
    speaker.recognised(event(interim, "a pool", 8.0, 10.0), timeline)
    speaker.recognised(event(final, "a pool keeps", 8.0, 9.0), timeline)
    speaker.recognised(event(final, "", 0.0, 0.0), timeline)
    speaker.recognised(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH), timeline)
    [said] = speaker._said.take("a pool keeps")
    assert said.started_at is not None
    assert abs((said.started_at - (now - timedelta(seconds=2))).total_seconds()) < 0.05
    assert [round(s, 1) for s in said.starts] == [8.0, 8.3, 8.6]


async def test_a_transcript_whose_times_cannot_be_read_still_counts() -> None:
    speaker, _, _ = speaker_for(Bridge(view_of("q2", asked_at=NOW)))

    class Broken(AudioTimeline):
        def heard(self, end: float) -> None:
            raise RuntimeError("no such position")

    speaker.recognised(
        event(stt.SpeechEventType.FINAL_TRANSCRIPT, "a pool keeps", 8.0, 9.0), Broken()
    )
    [said] = speaker._said.take("a pool keeps")
    assert said.started_at is None and said.confidence == 0.8


async def test_the_pipelines_recogniser_is_listened_in_on_and_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    speaker, _, _ = speaker_for(Bridge(view_of("q2", asked_at=NOW)))
    interviewer = Interviewer(speaker._bridge, speaker)
    frame = rtc.AudioFrame(
        data=b"\0\0" * 480, sample_rate=48_000, num_channels=1, samples_per_channel=480
    )
    sent = event(stt.SpeechEventType.FINAL_TRANSCRIPT, "a pool keeps", 0.1, 0.5)

    async def audio() -> AsyncIterator[rtc.AudioFrame]:
        for _ in range(60):
            yield frame

    async def recogniser(_agent: Any, frames: Any, _settings: Any) -> AsyncIterator[Any]:
        assert len([f async for f in frames]) == 60
        yield sent

    monkeypatch.setattr(Agent.default, "stt_node", recogniser)
    assert [e async for e in interviewer.stt_node(audio(), ModelSettings())] == [sent]
    [said] = speaker._said.take("a pool keeps")
    assert said.started_at is not None
