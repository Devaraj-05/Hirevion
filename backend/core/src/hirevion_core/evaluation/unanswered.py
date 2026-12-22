"""Questions that were put to the candidate and got no answer (ADR-0107).

Leaving them out of the score, as `evaluation-v1` did, made silence beat trying. From
`evaluation-v2` such a question counts 0 in its skill and shows as "not answered", unless the
candidate had no fair chance to answer it. It is excused, and not counted at all, when

- the interview ended while it was open (`interview_ended`),
- the interview was ended by a technical failure or because the candidate was unwell, and it is
  among the questions after the last answer (`technical`, `candidate_unwell`),
- it was asked in the interview's last moments (`last_moments`),
- an answer was given but its words were not kept (`not_recorded`), or
- it is a follow-up to a question that already counts 0 (`already_counted`): one silence is
  counted once.

An excused question lowers the coverage instead, and too little coverage gives no overall score
(`overall`), so being excused can't win anything either.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID

How = Literal["timed_out", "silence", "skipped", "open", "not_recorded"]
Excuse = Literal[
    "interview_ended",
    "technical",
    "candidate_unwell",
    "last_moments",
    "not_recorded",
    "already_counted",
]
NOT_ANSWERED = "not_answered"
"""The flag of a question that counts 0 because it wasn't answered."""
LAST_MOMENTS = timedelta(seconds=60)
"""A question asked with less than this left on the interview's clock had no fair chance."""
_SLACK = timedelta(seconds=2)
# What the live engine calls an utterance that answers (`engine.intents`): "I don't know" is an
# answer, and so is a try at instructing the interviewer. An analysed answer has no intent. Any
# other one (silence, asking to skip or to stop, a remark about the sound) answers nothing.
_ANSWER_INTENTS = frozenset({"", "answer", "dont_know", "manipulation"})
_SKIP_INTENT = "skip"
# Reasons for the end that excuse everything after the last answer.
_NOT_THEIR_FAULT: dict[str, Excuse] = {
    "technical": "technical",
    "candidate_unwell": "candidate_unwell",
}


class AskedRow(Protocol):
    """An `InterviewQuestion`, as far as this module reads it."""

    id: UUID
    kind: str
    status: str
    parent_id: UUID | None
    asked_at: datetime
    closed_at: datetime | None


class AnswerRow(Protocol):
    text: str
    analysis: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Ending:
    """How and when the interview ended."""

    at: datetime | None = None
    deadline: datetime | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class UnansweredQuestion:
    question_id: str
    kind: str
    skill: str | None
    difficulty: str | None
    text: str
    how: How
    excused: Excuse | None

    def as_json(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "kind": self.kind,
            "skill": self.skill,
            "how": self.how,
            "excused": self.excused,
        }


def _intent(answer: AnswerRow) -> str:
    return str((answer.analysis or {}).get("intent") or "")


def gave_no_answer(answers: Sequence[AnswerRow]) -> How | None:
    """What a question's recorded answers amount to when none of them answers it: `silence` or
    `skipped`; None when at least one does."""
    skipped = False
    for answer in answers:
        intent = _intent(answer)
        if intent == _SKIP_INTENT:
            skipped = True
        elif answer.text.strip() and intent in _ANSWER_INTENTS:
            return None
    return "skipped" if skipped else "silence"


def how_unanswered(question: AskedRow, answers: Sequence[AnswerRow]) -> How:
    """Why there is nothing to score for `question` (it has no answer with a transcript turn)."""
    if answers:
        # An answer with words but no transcript turn is our gap, not the candidate's silence.
        return gave_no_answer(answers) or "not_recorded"
    if question.status == "answered":
        return "not_recorded"
    if question.status in ("timed_out", "skipped"):
        return question.status  # type: ignore[return-value]
    return "open"


def _cut_short(question: AskedRow, ending: Ending) -> bool:
    """Whether the interview's end closed it. A question whose own time ran out isn't cut short,
    and neither is the one the candidate stopped answering at (`no_response`)."""
    if question.status == "timed_out" or ending.reason == "no_response":
        return False
    if question.closed_at is None:
        return True
    return ending.at is not None and question.closed_at >= ending.at - _SLACK


def excuse(
    question: AskedRow, how: How, ending: Ending, *, after_last_answer: bool
) -> Excuse | None:
    if how == "not_recorded":
        return "not_recorded"
    if after_last_answer and ending.reason in _NOT_THEIR_FAULT:
        return _NOT_THEIR_FAULT[ending.reason]
    if how == "open" and ending.reason != "no_response":
        return "interview_ended"
    if how != "silence" and _cut_short(question, ending):
        return "interview_ended"
    if ending.deadline is not None and question.asked_at > ending.deadline - LAST_MOMENTS:
        return "last_moments"
    return None


def excuses(
    questions: Sequence[AskedRow],
    unanswered: Mapping[UUID, How],
    answered: set[UUID],
    ending: Ending,
) -> dict[UUID, Excuse | None]:
    """Each unanswered question's excuse (None: it counts 0). `questions` are in the order they
    were asked; `answered` are the ids of those with an answer to score."""
    last = max((i for i, q in enumerate(questions) if q.id in answered), default=-1)
    found: dict[UUID, Excuse | None] = {}
    for index, question in enumerate(questions):
        how = unanswered.get(question.id)
        if how is None:
            continue
        reason = excuse(question, how, ending, after_last_answer=index > last)
        parent = question.parent_id
        if reason is None and parent is not None and parent in found and found[parent] is None:
            reason = "already_counted"
        found[question.id] = reason
    return found


def coding_excuse(question: AskedRow, ending: Ending) -> Excuse | None:
    """A coding question that got no code counts 0 even when the candidate ended the interview at
    it: Submit was there all along. It is excused only when the end wasn't their doing or it was
    asked too late."""
    if ending.deadline is not None and question.asked_at > ending.deadline - LAST_MOMENTS:
        return "last_moments"
    if not _cut_short(question, ending):
        return None
    if ending.reason == "left_early":  # the connection was lost and the interview closed
        return "interview_ended"
    return _NOT_THEIR_FAULT.get(ending.reason or "")
