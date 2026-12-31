"""A question that was cut off isn't answered by what cut it off (owner, 2026-12-22)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from hirevion_interview_agent.agent import Speaker
from hirevion_interview_agent.bridge import Spoken
from hirevion_interview_agent.heard import Asked, heard_enough, time_to_read

QUESTION = "What would you use Redis for in a web application?"
ASK = f"Let's move on to Redis. {QUESTION}"
ANSWER = "I built a queue for the reports service."
MORE = "And I also moved the reads to a replica."


def test_most_of_the_question_must_have_been_spoken() -> None:
    assert heard_enough(ASK, ASK)
    assert heard_enough(ASK, ASK.rsplit(" ", 2)[0])
    assert not heard_enough(ASK, "Let's move on to Redis.")
    assert not heard_enough(ASK, "")
    assert heard_enough("", "")


def test_a_question_on_the_screen_takes_a_moment_to_read() -> None:
    assert not time_to_read(QUESTION, 1.5)  # ten words
    assert not time_to_read(QUESTION, 3.4)
    assert time_to_read(QUESTION, 3.5)


class Handle:
    def __init__(self, spoken: str, *, interrupted: bool = False, done: bool = True) -> None:
        self.interrupted, self._done, self.stopped = interrupted, done, False
        self.chat_items = [SimpleNamespace(text_content=spoken)] if spoken else []

    def done(self) -> bool:
        return self._done

    def interrupt(self) -> None:
        self.stopped = True

    def add_done_callback(self, over: Any) -> None:
        if self._done:
            asyncio.get_running_loop().call_soon(over, self)


class Session:
    """Plays each thing said as the next handle says."""

    def __init__(self, handles: list[Handle]) -> None:
        self.handles = handles
        self.said: list[str] = []

    def say(self, text: str, **options: Any) -> Handle:
        self.said.append(text)
        if "audio" in options:  # an acknowledgement
            return Handle(text)
        return self.handles.pop(0)


class Bridge:
    """The first answer opens question q2; every later turn is about it."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, bool]] = []
        self.coding: str | None = None
        self.confirming = False
        self.helped = False
        self.answers_since = None
        self.last_view = SimpleNamespace(question=SimpleNamespace(id="q2"))

    async def heard(self, text: str, *, unheard: bool, **_: Any) -> Spoken:
        self.calls.append((text, unheard))
        return Spoken(ASK, {"question": {"id": "q2", "text": QUESTION}}, False)


def speaker(*handles: Handle) -> tuple[Speaker, Session, Bridge]:
    session, bridge = Session(list(handles)), Bridge()
    acks = SimpleNamespace(pick=lambda _turn: "Thanks.", audio=lambda _phrase: None)

    async def publish_data(*_: Any, **__: Any) -> None: ...

    room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=publish_data))
    made = Speaker(SimpleNamespace(room=room), session, bridge, acks)  # type: ignore[arg-type]
    return made, session, bridge


async def test_nobody_is_thanked_while_a_person_helps_them() -> None:
    made, session, bridge = speaker(Handle(ASK))
    bridge.helped = True  # live help (ADR-0116): what is said now isn't an answer
    await made.answered(ANSWER, 1.0)
    assert "Thanks." not in session.said


@pytest.mark.parametrize(
    "cut",
    [
        Handle("", interrupted=True),
        Handle("Let's move on to", interrupted=True),
        Handle("", done=False),  # still waiting to be spoken
    ],
)
async def test_words_over_an_unheard_question_go_to_the_answer_before(cut: Handle) -> None:
    made, session, bridge = speaker(cut, Handle(ASK))
    await made.answered(ANSWER, 1.0)
    await made.answered(MORE, 1.0)
    assert bridge.calls == [(ANSWER, False), (MORE, True)]
    assert session.said == ["Thanks.", ASK, ASK], "asked again, with no second thanks"
    assert cut.interrupted or cut.stopped


async def test_a_question_that_was_heard_is_answered_even_over_its_last_words() -> None:
    made, _, bridge = speaker(Handle(ASK.rsplit(" ", 1)[0], interrupted=True), Handle(ASK))
    await made.answered(ANSWER, 1.0)
    await made.answered("As a cache in front of the database.", 1.0)
    assert [unheard for _, unheard in bridge.calls] == [False, False]


async def test_a_quick_reader_may_answer_before_it_has_been_read_out() -> None:
    made, _, bridge = speaker(Handle("Let's move on to", interrupted=True), Handle(ASK))
    await made.answered(ANSWER, 1.0)
    assert made._asked is not None
    made._asked.shown_at -= timedelta(seconds=4)
    await made.answered("As a cache in front of the database.", 1.0)
    assert bridge.calls[-1][1] is False


@pytest.mark.parametrize("request_", ["I want to stop the interview", "Can you repeat that?"])
async def test_a_request_over_a_question_is_a_request(request_: str) -> None:
    made, _, bridge = speaker(Handle("Let's", interrupted=True), Handle(ASK))
    await made.answered(ANSWER, 1.0)
    await made.answered(request_, 1.0)
    assert bridge.calls[-1] == (request_, False)


@pytest.mark.parametrize("moment", ["coding", "confirming", "another question"])
async def test_only_an_answer_to_the_open_spoken_question_is_moved(moment: str) -> None:
    made, _, bridge = speaker(Handle("Let's", interrupted=True), Handle(ASK))
    await made.answered(ANSWER, 1.0)
    if moment == "coding":
        bridge.coding = "q2"
    elif moment == "confirming":
        bridge.confirming = True
    else:
        bridge.last_view = SimpleNamespace(question=SimpleNamespace(id="q3"))
    await made.answered(MORE, 1.0)
    assert bridge.calls[-1] == (MORE, False)


async def test_a_nudge_that_is_talked_over_moves_nothing() -> None:
    made, _, bridge = speaker(Handle(ASK), Handle("Are", interrupted=True), Handle(ASK))
    await made.answered(ANSWER, 1.0)
    nudge = Spoken("Are you still there?", {"question": {"id": "q2", "text": QUESTION}}, False)
    await made.say(nudge, to_silence=True)
    await made.answered("Yes, as a cache in front of the database.", 1.0)
    assert bridge.calls[-1][1] is False


def test_a_question_heard_once_stays_heard() -> None:
    now = datetime.now(UTC)
    asked = Asked("q2", QUESTION, ASK, Handle(ASK), now)
    assert asked.heard(lambda: now) and asked.done
    asked.handle = Handle("", interrupted=True)
    assert asked.heard(lambda: now) and not asked.cut_off()
