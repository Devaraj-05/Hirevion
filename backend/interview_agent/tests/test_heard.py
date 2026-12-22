"""A question that was cut off isn't answered by what cut it off (owner, 2026-12-22)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from hirevion_interview_agent.agent import Speaker
from hirevion_interview_agent.bridge import Spoken
from hirevion_interview_agent.heard import heard_enough

ASK = "Let's move on to Redis. What would you use Redis for in a web application?"


def test_most_of_the_question_must_have_been_spoken() -> None:
    assert heard_enough(ASK, ASK)
    assert heard_enough(ASK, ASK.rsplit(" ", 2)[0])
    assert not heard_enough(ASK, "Let's move on to Redis.")
    assert not heard_enough(ASK, "")
    assert heard_enough("", "")


class Handle:
    def __init__(self, spoken: str, *, interrupted: bool, done: bool = True) -> None:
        self.interrupted, self._done, self.stopped = interrupted, done, False
        self.chat_items = [SimpleNamespace(text_content=spoken)] if spoken else []

    def done(self) -> bool:
        return self._done

    def interrupt(self) -> None:
        self.stopped = True


class Session:
    """Plays each thing said as the next handle says."""

    def __init__(self, handles: list[Handle]) -> None:
        self.handles, self.said = handles, []
        self.input = SimpleNamespace(set_audio_enabled=lambda _on: None)

    def say(self, text: str, **options: Any) -> Handle:
        self.said.append(text)
        if "audio" in options:  # an acknowledgement
            return Handle(text, interrupted=False)
        return self.handles.pop(0)


class Bridge:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.coding = None

    async def heard(self, text: str, **_: Any) -> Spoken:
        self.calls.append(("answer", text))
        return Spoken(ASK, {}, False)

    async def unheard(self, text: str, **_: Any) -> Spoken:
        self.calls.append(("addition", text))
        return Spoken(ASK, {}, False)


def speaker(*handles: Handle) -> tuple[Speaker, Session, Bridge]:
    session, bridge = Session(list(handles)), Bridge()
    acks = SimpleNamespace(pick=lambda _turn: "Thanks.", audio=lambda _phrase: None)

    async def publish_data(*_: Any, **__: Any) -> None: ...

    room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=publish_data))
    made = Speaker(SimpleNamespace(room=room), session, bridge, acks)  # type: ignore[arg-type]
    return made, session, bridge


@pytest.mark.parametrize(
    "cut",
    [
        Handle("", interrupted=True),
        Handle("Let's move on to", interrupted=True),
        Handle("", interrupted=False, done=False),  # still waiting to be spoken
    ],
)
async def test_words_over_an_unheard_question_go_to_the_answer_before(cut: Handle) -> None:
    made, session, bridge = speaker(cut, Handle(ASK, interrupted=False))
    await made.answered("I built a queue for the reports service.", 1.0)
    await made.answered("And I also moved the reads to a replica.", 1.0)
    assert [kind for kind, _ in bridge.calls] == ["answer", "addition"]
    assert session.said == ["Thanks.", ASK, ASK], "asked again, with no second thanks"
    assert cut.interrupted or cut.stopped


async def test_a_question_that_was_heard_is_answered_even_over_its_last_words() -> None:
    made, _, bridge = speaker(
        Handle(ASK.rsplit(" ", 1)[0], interrupted=True), Handle(ASK, interrupted=False)
    )
    await made.answered("I built a queue for the reports service.", 1.0)
    await made.answered("As a cache in front of the database.", 1.0)
    assert [kind for kind, _ in bridge.calls] == ["answer", "answer"]
