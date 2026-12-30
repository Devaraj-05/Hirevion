"""Bodies and answers of the coding console's routes (`docs/api/contracts/coding.md`)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from hirevion_api.interview_session.schemas import SessionState
from hirevion_core.models.coding import CodingLanguage as Language

EventKind = Literal["typing_started", "typing_stopped", "paste", "copy", "cut", "focus", "blur"]


class Draft(BaseModel):
    language: str | None
    content: str
    saved_at: datetime


class CodingExample(BaseModel):
    """A test the candidate may see and run: what goes in and what should come out, as JSON."""

    name: str
    args: str
    expected: str


class CodingQuestionBody(BaseModel):
    question_id: UUID
    text: str
    languages: list[Language]
    starter_code: dict[str, str]
    time_limit_seconds: int | None
    asked_at: datetime
    draft: Draft | None
    """The last text the console saved (`POST /workspace`), to restore after a restart."""
    examples: list[CodingExample] = Field(default_factory=list)
    """The examples `POST /coding/runs` runs the code on; empty when the interview doesn't let
    the candidate run it, or the question has no checked tests."""


class CodingQuestionResponse(BaseModel):
    question: CodingQuestionBody | None
    """None when the open question isn't a coding question."""


class SubmissionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    language: Language
    code: str = Field(max_length=300_000)


class Submission(BaseModel):
    id: UUID
    question_id: UUID
    language: Language
    size: int
    sha256: str
    source: Literal["submitted", "time_limit", "closed"]
    submitted_at: datetime


class SubmissionResponse(BaseModel):
    submission: Submission
    state: SessionState
    """The state already holds the next question; the agent asks it."""


class CodeRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    language: Language
    code: str = Field(max_length=300_000)


class CodeRunExample(CodingExample):
    status: Literal[
        "passed", "wrong", "error", "timeout", "memory", "output", "crashed", "not_reached"
    ]
    got: str
    error: str


class CodeRunResponse(BaseModel):
    """How the code did on the examples. `not_run` is never the candidate's fault."""

    status: Literal["ran", "compile_error", "not_run"]
    error: str
    """The compiler's words, when it didn't start."""
    printed: str
    examples: list[CodeRunExample]


class ConsoleEvent(BaseModel):
    """One console event. Paste, copy and cut carry the length of the text, never the text."""

    model_config = ConfigDict(extra="forbid")

    kind: EventKind
    at: AwareDatetime
    chars: int | None = Field(None, ge=0, le=10_000_000)


class TelemetryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    events: list[ConsoleEvent] = Field(min_length=1, max_length=200)


class TelemetryResponse(BaseModel):
    accepted: int
