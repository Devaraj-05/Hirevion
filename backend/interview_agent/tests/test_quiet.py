"""Noticing that a candidate has gone quiet (ADR-0109; product audit Q47): only real quiet counts,
from the end of the interviewer's words. The engine decides what to do about it; this proves the
agent asks it at the right moment, with a clock the test moves."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from hirevion_core.interview_session.conductor import QuestionView, SessionView
from hirevion_interview_agent.bridge import Spoken, state_message
from hirevion_interview_agent.quiet import (
    RETRY_SECONDS,
    UNHEARD_SECONDS,
    WORDLESS_SECONDS,
    SilenceWatch,
)

STEPS = (12.0, 30.0, 60.0, 90.0)


def view_of(question_id: str | None, silence_after: float | None = 12.0) -> SessionView:
    question = (
        QuestionView(
            id=question_id,
            index=2,
            text="How does a pool work?",
            type="technical",
            time_limit_seconds=180,
            workspace="none",
            languages=[],
        )
        if question_id
        else None
    )
    return SessionView(
        status="in_progress",
        started_at=None,
        deadline_at=None,
        remaining_seconds=600,
        third_eye="disabled",
        workspace="none",
        question=question,
        voice="listening",
        stage="core",
        message=None,
        notice=None,
        silence_after=silence_after,
    )


class Bridge:
    """The engine's side: a ladder of steps, then the next question."""

    def __init__(self, *, answers: bool = True) -> None:
        self.last_view: SessionView | None = view_of(str(uuid4()))
        self.asked: list[float] = []
        self._answers = answers

    async def silence(self, quiet: float) -> Spoken | None:
        self.asked.append(quiet)
        if not self._answers:
            return None
        step = len(self.asked)
        assert self.last_view is not None and self.last_view.question is not None
        same = self.last_view.question.id
        question_id = same if step < len(STEPS) else str(uuid4())
        self.last_view = view_of(question_id, STEPS[step % len(STEPS)])
        return Spoken("Take your time.", state_message(self.last_view), False)


class Room:
    """Moves the clock a second at a time, asking the watch what a second's tick would."""

    def __init__(self, bridge: Any) -> None:
        self.now = 100.0
        self.bridge = bridge
        self.watch = SilenceWatch(bridge, lambda: self.now)
        self.prompts: list[float] = []

    async def pass_(self, seconds: float, *, speaking: float = 0.0) -> None:
        for _ in range(int(seconds)):
            self.now += 1
            if await self.watch.check() is not None:
                self.prompts.append(self.now)
                if speaking:
                    self.watch.interviewer(True)
                    self.now += speaking
                    self.watch.interviewer(False)

    def asks(self, seconds: float = 6.0) -> None:
        self.watch.said()
        self.watch.interviewer(True)
        self.now += seconds
        self.watch.interviewer(False)


async def test_prompts_come_at_each_step_of_real_quiet() -> None:
    room = Room(Bridge())
    room.asks()
    asked_at = room.now
    await room.pass_(11)
    assert room.prompts == []
    await room.pass_(100, speaking=3)
    # The interviewer's own three seconds for each prompt don't count as the candidate's quiet.
    # The fourth moves on: the next question's count starts from the end of that question.
    assert [at - asked_at for at in room.prompts] == [12, 33, 66, 99, 99 + 3 + 12]


async def test_an_answer_is_never_talked_over() -> None:
    bridge = Bridge()
    room = Room(bridge)
    room.asks()
    await room.pass_(11)
    room.watch.candidate(True)  # they begin just before the prompt was due
    room.watch.words()
    for _ in range(15):  # a long answer, words arriving all along
        await room.pass_(4)
        room.watch.words()
    assert room.prompts == []
    room.watch.candidate(False)
    await room.pass_(11)
    assert room.prompts == []  # a pause to think starts a fresh count
    await room.pass_(1)
    assert len(room.prompts) == 1


async def test_the_wait_for_our_own_answer_is_not_their_silence() -> None:
    room = Room(Bridge())
    room.asks()
    room.watch.working(True)
    await room.pass_(60)
    assert room.prompts == []
    room.watch.working(False)
    await room.pass_(12)
    assert len(room.prompts) == 1


async def test_nobody_is_prompted_while_away_or_writing_code() -> None:
    bridge = Bridge()
    room = Room(bridge)
    room.asks()
    room.watch.present(False)
    await room.pass_(300)
    room.watch.present(True)
    assert room.prompts == []
    bridge.last_view = view_of("code", None)  # the coding question: no silence at all
    room.asks()
    await room.pass_(600)
    bridge.last_view = view_of(None, None)  # between questions
    await room.pass_(60)
    assert room.prompts == [] and bridge.asked == []


async def test_noise_without_words_is_not_an_answer() -> None:
    room = Room(Bridge())
    room.asks()
    began = room.now
    room.watch.candidate(True)  # a fan, or a microphone nobody can be understood through
    await room.pass_(WORDLESS_SECONDS + 12)
    assert room.prompts == []
    await room.pass_(5)
    assert len(room.prompts) == 1 and room.prompts[0] - began >= WORDLESS_SECONDS + 12


async def test_a_question_the_voice_never_spoke_still_starts_the_count() -> None:
    room = Room(Bridge())
    room.watch.said()  # and the interviewer's voice failed: no start, no end
    await room.pass_(UNHEARD_SECONDS + 12)
    assert room.prompts == []
    await room.pass_(3)
    assert len(room.prompts) == 1


async def test_a_question_that_was_already_answered_is_not_asked_about_every_second() -> None:
    bridge = Bridge(answers=False)
    room = Room(bridge)
    room.asks()
    await room.pass_(12 + 2 * RETRY_SECONDS)
    assert len(bridge.asked) == 3 and room.prompts == []


async def test_the_question_is_named_so_a_late_prompt_cannot_close_the_next_one() -> None:
    class Conductor:
        calls: list[tuple[UUID, float]] = []  # noqa: RUF012

        async def silence(
            self, _org: UUID, _interview: UUID, question: UUID, quiet: float, *, by: Any
        ) -> None:
            Conductor.calls.append((question, quiet))

    from hirevion_interview_agent.bridge import InterviewBridge

    bridge = InterviewBridge(
        Conductor(),  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        job_id="job",
    )
    assert await bridge.silence(12.0) is None and Conductor.calls == []  # nothing open yet
    question = uuid4()
    bridge.last_view = view_of(str(question))
    assert await bridge.silence(12.0) is None
    assert Conductor.calls == [(question, 12.0)]
