"""The agent's side of a turn, without a room (ADR-0109): the last words of an answer that arrive
late join that answer (product audit Q60), and a silent candidate is prompted (Q47)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from livekit import rtc
from livekit.agents import Agent, AgentStateChangedEvent, ModelSettings, stt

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
        self.allow_interruptions = True
        self.played = asyncio.Event()
        self._over: list[Callable[[Handle], None]] = []

    async def wait_for_playout(self) -> None:
        await self.played.wait()

    def done(self) -> bool:
        return self.interrupted

    def interrupt(self) -> None:
        self.interrupted = True
        for over in self._over:
            over(self)

    def add_done_callback(self, callback: Callable[[Handle], None]) -> None:
        self._over.append(callback)


class Session:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.handles: list[Handle] = []
        self.current_speech: Handle | None = None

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

    async def again(self, action: str, lost: float = 0.0) -> Spoken | None:
        self.controls.append(f"{action} {lost:.0f}")
        return self._reply(f"Said for {action}.")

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


LISTENING = AgentStateChangedEvent(old_state="speaking", new_state="listening")


def begins(speaker: Speaker, session: Session, number: int = -1) -> None:
    """The first sound of one of the things said. `LISTENING` follows its last one."""
    session.current_speech = session.handles[number]
    speaker.agent_state(AgentStateChangedEvent(old_state="listening", new_state="speaking"))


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


class Talking(Bridge):
    """A bridge that takes its time over an answer, while the acknowledgement is played."""

    def __init__(self, view: Any, says: str | None) -> None:
        super().__init__(view)
        self.after_ack = asyncio.Event()
        self._next = says

    async def voice(self, voice: Any) -> dict[str, Any] | None:
        return state_message(self.last_view, voice)

    async def heard(self, text: str, **speech: Any) -> Spoken | None:
        await self.after_ack.wait()
        return None if self._next is None else self._reply(self._next)


@pytest.mark.parametrize("says", ["Next question.", "", None])
async def test_it_is_not_their_turn_while_their_answer_is_worked_on(says: str | None) -> None:
    """After the acknowledgement the session listens again, but the next question is still being
    prepared: whoever reads "Your turn to speak" then talks over it."""
    bridge = Talking(view_of("q2", asked_at=NOW), says)
    speaker, session, room = speaker_for(bridge)
    answer = asyncio.create_task(speaker.answered("A pool keeps connections open.", 0.9))
    await asyncio.sleep(0)
    begins(speaker, session)
    speaker.agent_state(LISTENING)  # "Thank you." has been said
    await asyncio.sleep(0.01)
    assert [state["voice"] for state in room.states] == ["speaking", "thinking"]
    bridge.after_ack.set()
    await answer
    if says:
        begins(speaker, session)
        speaker.agent_state(LISTENING)  # the next question has been asked
    await asyncio.sleep(0.01)
    assert room.states[-1]["voice"] == "listening"  # and theirs again, whatever came of it
    assert session.said == ["Thank you.", *([says] if says else [])]


@pytest.mark.parametrize("dropped", [False, True])
async def test_it_is_not_their_turn_between_two_things_the_interviewer_says(dropped: bool) -> None:
    """The next question can be ready while the acknowledgement is still played. The session
    listens for the moment between the two, and nobody should start to speak in it."""
    bridge = Talking(view_of("q2", asked_at=NOW), "Next question.")
    speaker, session, room = speaker_for(bridge)
    bridge.after_ack.set()
    await speaker.answered("A pool keeps connections open.", 0.9)
    question = session.handles[1]
    begins(speaker, session, 0)
    await asyncio.sleep(0.01)
    room.states.clear()
    speaker.agent_state(LISTENING)
    await asyncio.sleep(0.01)
    assert [state["voice"] for state in room.states] == ["thinking"]
    if dropped:  # somebody spoke before it began
        question.interrupt()
    else:
        begins(speaker, session, 1)
        speaker.agent_state(LISTENING)
    await asyncio.sleep(0.01)
    assert room.states[-1]["voice"] == "listening"


async def test_submitted_code_ends_what_is_still_said_about_it() -> None:
    """The coding question takes half a minute to read out, and a quick candidate has submitted
    by then: what comes next must not wait for the rest of it, and it isn't their turn between."""

    class Submitted(Bridge):
        async def moved_on(self) -> Spoken | None:
            return self._reply("Thanks, I have your code.") if self.controls else None

    bridge = Submitted(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    await speaker.say(bridge._reply("Next is a coding question."))
    question = session.handles[0]
    begins(speaker, session)
    question.add_done_callback(lambda _: speaker.agent_state(LISTENING))
    await speaker.moved_on()
    assert session.said == ["Next is a coding question."] and not question.interrupted
    bridge.controls.append("submitted")
    await speaker.moved_on()
    assert question.interrupted
    assert speaker._turn_waits
    assert session.said[1:] == ["Thanks, I have your code."] and not session.handles[1].interrupted


async def test_after_the_goodbye_it_is_nobodys_turn() -> None:
    """The session listens again once the last words are played. Told that it's their turn, the
    candidate starts to speak in the second before the room closes."""
    bridge = Talking(view_of("q2", asked_at=NOW), None)
    speaker, session, room = speaker_for(bridge)
    goodbye = Spoken("Thank you, and goodbye.", state_message(bridge.last_view), True)
    saying = asyncio.create_task(speaker.say(goodbye))
    await asyncio.sleep(0)
    begins(speaker, session)
    await asyncio.sleep(0.01)
    speaker.agent_state(LISTENING)
    session.handles[-1].played.set()
    await saying
    await asyncio.sleep(0.01)
    assert [state["voice"] for state in room.states[1:]] == ["speaking", "ended"]
    assert speaker.completed.is_set()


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


async def test_the_voice_is_given_respelled_terms_however_the_text_is_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    speaker, _, _ = speaker_for(Bridge(view_of("q2", asked_at=NOW)))
    interviewer = Interviewer(speaker._bridge, speaker, names=["RAVI"])
    given: list[str] = []

    async def written() -> AsyncIterator[str]:
        for piece in ("Thanks, RA", "VI. Why Postgre", "SQL, and not Node", ".js?"):
            yield piece

    async def voice(_agent: Any, text: Any, _settings: Any) -> AsyncIterator[Any]:
        given.extend([piece async for piece in text])
        yield rtc.AudioFrame(b"\0\0" * 240, 24_000, 1, 240)

    monkeypatch.setattr(Agent.default, "tts_node", voice)
    assert len([f async for f in interviewer.tts_node(written(), ModelSettings())]) == 1
    assert "".join(given) == "Thanks, Ravi. Why Postgres Q L, and not Node J S?"


async def test_what_was_said_into_a_dead_line_is_said_again() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    await speaker.say(bridge._reply("How does a pool work?"))
    speaker.gaps.interviewer(True)
    await speaker.gap(4.0)
    assert bridge.controls == ["missed 4"]
    assert session.handles[0].interrupted  # the rest of the first one isn't played on top
    assert session.said == ["How does a pool work?", "Said for missed."]
    await speaker.gap(4.0)  # the same drop, reported by LiveKit as well
    assert bridge.controls == ["missed 4"]


async def test_a_gap_while_the_answer_is_worked_on_says_nothing() -> None:
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, session, _ = speaker_for(bridge)
    speaker.gaps.interviewer(True)
    async with speaker._answering:
        await speaker.gap(4.0)
        await speaker.voice_cut()
    assert bridge.controls == [] and session.said == []


async def test_a_gap_in_an_answer_asks_them_to_carry_on_but_not_while_they_write_code() -> None:
    for coding, expected in ((None, ["go_on 4"]), ("q2", [])):
        bridge = Bridge(view_of("q2", asked_at=NOW))
        bridge.coding = coding
        speaker, _, _ = speaker_for(bridge)
        speaker.gaps.candidate(True)
        await speaker.gap(4.0)
        assert bridge.controls == expected


class Watch:
    voice_failures = 0


@pytest.mark.parametrize(("fails_after", "asks_again"), [(0, False), (1, True), (None, False)])
async def test_a_voice_that_breaks_off_in_the_middle_asks_again(
    monkeypatch: pytest.MonkeyPatch, fails_after: int | None, asks_again: bool
) -> None:
    """Before any sound the other vendor says all of it; after some, the rest is lost."""
    bridge = Bridge(view_of("q2", asked_at=NOW))
    speaker, _, _ = speaker_for(bridge)
    watch = Watch()
    speaker.watch = watch  # type: ignore[assignment]

    async def frames(_agent: Any, text: Any, _settings: Any) -> AsyncIterator[str]:
        async for _ in text:
            pass
        for index in range(3):
            if index == fails_after:
                watch.voice_failures += 1
            yield f"frame {index}"

    monkeypatch.setattr(Agent.default, "tts_node", frames)
    interviewer = Interviewer(speaker._bridge, speaker)

    async def words() -> AsyncIterator[str]:
        yield "How does a pool work?"

    heard_ = [frame async for frame in interviewer.tts_node(words(), ModelSettings())]
    assert heard_ == ["frame 0", "frame 1", "frame 2"]
    for task in list(speaker._tasks):
        await task
    assert bridge.controls == (["voice_cut 0"] if asks_again else [])


async def test_a_late_transcript_joins_its_answer_without_cutting_off_the_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Q22: the words heard so far were taken as the answer, and the next question is being
    asked when the final transcript comes."""
    bridge = Bridge(view_of("q2", asked_at=NOW), says="next")
    speaker, session, _ = speaker_for(bridge)
    turns: list[str] = []
    session.commit_user_turn = lambda **_: turns.append("taken")  # type: ignore[attr-defined]
    speaker.transcripts._seconds = 0.0

    def transcript(kind: stt.SpeechEventType, text: str) -> stt.SpeechEvent:
        data = stt.SpeechData(language="en", text=text, start_time=0.1, end_time=3.0)  # type: ignore[arg-type]
        return stt.SpeechEvent(type=kind, alternatives=[data])

    async def events(_agent: Any, audio: Any, _settings: Any) -> AsyncIterator[stt.SpeechEvent]:
        async for _ in audio:
            pass
        yield transcript(stt.SpeechEventType.INTERIM_TRANSCRIPT, "A pool keeps connections")
        speaker.transcripts.speaking(False)
        await asyncio.sleep(0.05)
        yield transcript(stt.SpeechEventType.FINAL_TRANSCRIPT, "A pool keeps connections open.")

    async def audio() -> AsyncIterator[rtc.AudioFrame]:
        yield rtc.AudioFrame(b"\x00\x00" * 1600, 16_000, 1, 1600)

    monkeypatch.setattr(Agent.default, "stt_node", events)
    monkeypatch.setattr(
        AudioTimeline, "at", lambda _self, position: NOW - timedelta(seconds=5 - position)
    )
    interviewer = Interviewer(speaker._bridge, speaker)
    passed = [e.type async for e in interviewer.stt_node(audio(), ModelSettings())]
    for task in list(speaker._tasks):
        await task
    assert turns == ["taken"]
    assert passed == [stt.SpeechEventType.INTERIM_TRANSCRIPT]  # the pipeline never sees the rest
    [turn] = bridge.heard_
    assert turn["text"] == "open." and turn["timed"] and turn["started_at"] < NOW
    assert not turn["acknowledged"]


@pytest.mark.parametrize("final", ["open for the workers.", "open for the workers. Always."])
async def test_the_end_of_a_long_answer_is_taken_with_it_when_only_its_final_transcript_is_late(
    monkeypatch: pytest.MonkeyPatch, final: str
) -> None:
    """The recogniser finishes a long answer in parts. The pipeline ends the turn with the parts
    it has, so the last one was missing, and the next question was cut off when it came (the load
    test of 2026-12-31)."""
    now = datetime.now(UTC)  # not `NOW`: in a long run that was an hour ago
    bridge = Bridge(view_of("q2", asked_at=now), says="next")
    speaker, _, _ = speaker_for(bridge)

    def transcript(kind: stt.SpeechEventType, text: str, start: float) -> stt.SpeechEvent:
        data = stt.SpeechData(language="en", text=text, start_time=start, end_time=start + 2)  # type: ignore[arg-type]
        return stt.SpeechEvent(type=kind, alternatives=[data])

    async def events(_agent: Any, audio: Any, _settings: Any) -> AsyncIterator[stt.SpeechEvent]:
        async for _ in audio:
            pass
        yield transcript(stt.SpeechEventType.FINAL_TRANSCRIPT, "A pool keeps connections", 1.0)
        yield transcript(stt.SpeechEventType.INTERIM_TRANSCRIPT, "open for the workers.", 3.0)
        speaker.transcripts.speaking(False)
        await speaker.answered("A pool keeps connections", 0.9)  # the pipeline ends the turn
        yield transcript(stt.SpeechEventType.FINAL_TRANSCRIPT, final, 3.0)

    async def audio() -> AsyncIterator[rtc.AudioFrame]:
        yield rtc.AudioFrame(b"\x00\x00" * 1600, 16_000, 1, 1600)

    monkeypatch.setattr(Agent.default, "stt_node", events)
    monkeypatch.setattr(
        AudioTimeline, "at", lambda _self, position: now + timedelta(seconds=5 + position)
    )
    passed = [e.type async for e in Interviewer(bridge, speaker).stt_node(audio(), ModelSettings())]
    speaker.transcripts.close()
    for task in list(speaker._tasks):
        await task
    first = bridge.heard_[0]
    assert first["text"] == "A pool keeps connections open for the workers."
    assert first["timed"] and first["ended_at"] == now + timedelta(seconds=10)
    # The pipeline doesn't get the last part again, or it would be the next answer.
    assert passed == [
        stt.SpeechEventType.FINAL_TRANSCRIPT,
        stt.SpeechEventType.INTERIM_TRANSCRIPT,
    ]


async def test_nobody_is_thanked_for_words_said_to_whoever_helps_them() -> None:
    """ADR-0116: while a person helps the candidate the interviewer stays out of it, and the
    "help" message makes it say at once that it waits."""
    waits = view_of("q", asked_at=NOW, waiting_until=NOW + timedelta(minutes=10))

    class Helped(Bridge):
        async def tick(self) -> Spoken | None:
            self.controls.append("tick")
            return self._reply("I'll wait here.")

    bridge = Helped(waits, says="x")
    speaker, session, room = speaker_for(bridge)
    await speaker._hear(
        Said("I can hear the fan but not the voice at all, is it the cable?", NOW, NOW, 0.9),
        timed=True,
    )
    assert "Thank you." not in session.said
    await speaker.control("help")
    assert bridge.controls == ["tick"] and session.said[-1] == "I'll wait here."
    assert room.states[-1]["voice"] == "paused"
