"""The questions a recruiter adds to one job's form, and checking what was answered.

An answer is only ever shown to the recruiter: nothing here scores it, and no answer turns anyone
away. Each application keeps the questions as they were asked, so a later change to the form
doesn't change what a person said.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from hirevion_core.access.errors import Invalid
from hirevion_core.protected_topics import protected_topic

QuestionKind = Literal["text", "choice", "number", "yes_no"]
KINDS: tuple[QuestionKind, ...] = ("text", "choice", "number", "yes_no")
MAX_QUESTIONS = 12
LABEL_MAX, OPTION_MAX, ANSWER_MAX = 300, 200, 2_000
MIN_OPTIONS, MAX_OPTIONS = 2, 20
_ID = re.compile(r"[a-z0-9]{1,24}")
_BIGGEST = Decimal(10) ** 12


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    kind: QuestionKind
    label: str
    required: bool = False
    options: tuple[str, ...] = ()

    def stored(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "required": self.required,
            "options": list(self.options),
        }


def stored_questions(stored: Sequence[Mapping[str, Any]]) -> list[Question]:
    return [
        Question(
            str(item["id"]),
            item["kind"],
            str(item["label"]),
            bool(item.get("required")),
            tuple(str(option) for option in item.get("options") or ()),
        )
        for item in stored
    ]


def _line(value: str) -> str:
    return " ".join(value.split())


def check_questions(questions: Sequence[Question]) -> list[Question]:
    """The questions as they are kept; Invalid names the one to change (`questions/2/label`)."""
    if len(questions) > MAX_QUESTIONS:
        raise Invalid("too-many", f"Ask at most {MAX_QUESTIONS} questions", field="questions")
    checked: list[Question] = []
    seen: set[str] = set()
    for number, question in enumerate(questions):
        at = f"questions/{number}"
        label = _line(question.label)
        if not label:
            raise Invalid("required", "Write the question", field=f"{at}/label")
        if len(label) > LABEL_MAX:
            raise Invalid("too-long", f"Use at most {LABEL_MAX} characters", field=f"{at}/label")
        if protected_topic(label):
            raise Invalid(
                "protected-topic",
                "This asks about a protected part of someone's life. Ask about the work instead",
                field=f"{at}/label",
            )
        if question.kind not in KINDS:
            raise Invalid("unknown-kind", "Choose a kind of answer", field=f"{at}/kind")
        if not _ID.fullmatch(question.id) or question.id in seen:
            raise Invalid("question-id", "Each question needs an id of its own", field=f"{at}/id")
        seen.add(question.id)
        options: tuple[str, ...] = ()
        if question.kind == "choice":
            options = tuple(dict.fromkeys(filter(None, map(_line, question.options))))
            if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
                raise Invalid(
                    "options",
                    f"Give {MIN_OPTIONS} to {MAX_OPTIONS} different answers to choose from",
                    field=f"{at}/options",
                )
            if any(len(option) > OPTION_MAX for option in options):
                raise Invalid(
                    "too-long", f"Use at most {OPTION_MAX} characters", field=f"{at}/options"
                )
        checked.append(Question(question.id, question.kind, label, question.required, options))
    return checked


def _number(text: str) -> str | None:
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value) >= _BIGGEST:
        return None
    return format(value.normalize(), "f")


def check_answers(
    questions: Sequence[Question], given: Mapping[str, str]
) -> list[dict[str, str | None]]:
    """Each question as it was asked with its answer (None when left out). An answer to a question
    the form doesn't have is dropped: the recruiter may have changed the form meanwhile."""
    answers: list[dict[str, str | None]] = []
    for question in questions:
        raw = (given.get(question.id) or "").replace("\r\n", "\n").strip()
        field = f"answers/{question.id}"
        answer: str | None = raw or None
        if answer is None:
            if question.required:
                raise Invalid("answer-required", "Answer this question", field=field)
        elif question.kind == "text":
            if len(raw) > ANSWER_MAX:
                raise Invalid("too-long", f"Use at most {ANSWER_MAX:,} characters", field=field)
        elif question.kind == "number":
            answer = _number(raw)
            if answer is None:
                raise Invalid("answer-number", "Give a number", field=field)
        else:
            allowed = question.options if question.kind == "choice" else ("yes", "no")
            if raw not in allowed:
                raise Invalid("answer-choice", "Choose one of the answers", field=field)
        answers.append(
            {"id": question.id, "kind": question.kind, "label": question.label, "answer": answer}
        )
    return answers
