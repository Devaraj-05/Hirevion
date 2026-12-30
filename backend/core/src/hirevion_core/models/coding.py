"""The coding answers (SP-16; PRD §45, §47, §48; ADR-0033): every submission of a coding question,
the integrity events of the text console it was typed in, the tests and accepted approaches it is
judged with, and each time it was run in the sandbox (ADR-0141, ADR-0142).

Submissions, events and runs are insert-only. A telemetry event carries the length of what was
pasted, copied or cut, never the text, and there are no keystrokes (§48: no unnecessary raw
keystroke storage).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

CodingLanguage = Literal["python", "javascript", "typescript", "sql", "java", "csharp", "cpp", "go"]
CODING_LANGUAGES: tuple[str, ...] = get_args(CodingLanguage)
"""The languages a coding question can be answered in (PRD §45; C9 added Java, C#, C++ and Go).
The one list: everything in Python imports it or its type. A new language also needs a
migration, for `coding_submissions`' check, and the web and desktop apps' own lists."""
LANGUAGE_NAMES: dict[str, str] = {
    "python": "Python",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "sql": "SQL",
    "java": "Java",
    "csharp": "C#",
    "cpp": "C++",
    "go": "Go",
}
"""The name people read, in reports, emails, prompts and errors."""
CODING_WEIGHT_DEFAULT, CODING_WEIGHT_MAX = 0, 50
"""How much the coding score may count in the overall score, in percent. 0 keeps it beside the
overall score, as every interview before C9 has it."""
SUBMISSION_SOURCES = ("submitted", "time_limit", "closed")
"""`submitted`: the candidate pressed Submit. `time_limit`: the question's time ran out and the
last saved text was kept. `closed`: the question ended another way (a spoken answer, the
interview ending) and the last saved text was kept."""
TELEMETRY_KINDS = ("typing_started", "typing_stopped", "paste", "copy", "cut", "focus", "blur")
CLIPBOARD_KINDS = ("paste", "copy", "cut")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _question_fks() -> tuple[ForeignKeyConstraint, ForeignKeyConstraint]:
    return (
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "question_id"],
            ["interview_questions.organization_id", "interview_questions.id"],
            ondelete="CASCADE",
        ),
    )


class CodingSubmission(IdMixin, TenantMixin, Base):
    """The code given for a coding question. The latest one is the question's final code."""

    __tablename__ = "coding_submissions"
    __table_args__ = (
        *_question_fks(),
        CheckConstraint(_in("language", CODING_LANGUAGES), name="language"),
        CheckConstraint(_in("source", SUBMISSION_SOURCES), name="source"),
        CheckConstraint("size >= 0", name="size"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        Index("ix_coding_submissions_interview_id", "interview_id", "created_at"),
    )

    interview_id: Mapped[UUID]
    question_id: Mapped[UUID]
    language: Mapped[str] = mapped_column(Text)
    code: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class CodingTelemetry(IdMixin, TenantMixin, Base):
    """One integrity event from the coding console (§48), with the time the desktop saw it."""

    __tablename__ = "coding_telemetry"
    __table_args__ = (
        *_question_fks(),
        CheckConstraint(_in("kind", TELEMETRY_KINDS), name="kind"),
        CheckConstraint(
            f"({_in('kind', CLIPBOARD_KINDS)} AND chars IS NOT NULL AND chars >= 0) OR "
            f"(NOT {_in('kind', CLIPBOARD_KINDS)} AND chars IS NULL)",
            name="chars",
        ),
        Index("ix_coding_telemetry_interview_id", "interview_id", "occurred_at"),
    )

    interview_id: Mapped[UUID]
    question_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    chars: Mapped[int | None] = mapped_column(Integer)
    """Paste, copy and cut: how many characters; the text itself is never sent."""
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())


KIT_STATUSES = ("wanted", "checking", "ready", "needs_person")
"""`wanted`: the AI still has to write it. `checking`: written or edited, and not yet run in the
sandbox. `ready`: every accepted approach passed every test. `needs_person`: it didn't pass."""
RUN_KINDS = ("examples", "tests", "repaired")
RUN_STATUSES = ("ran", "compile_error", "not_run")


class CodingKit(IdMixin, TenantMixin, Base):
    """What a coding question is judged with (ADR-0142): its accepted approaches, each with a
    solution, and its tests. It belongs to the question's exact words, so a library question, the
    interviews that ask it and a question the plan wrote all find it by `text_sha256`, and a
    reworded question needs its own. Only a `ready` one is ever used."""

    __tablename__ = "coding_kits"
    __table_args__ = (
        UniqueConstraint("organization_id", "text_sha256"),
        CheckConstraint(_in("status", KIT_STATUSES), name="status"),
        CheckConstraint("text_sha256 ~ '^[0-9a-f]{64}$'", name="text_sha256"),
        CheckConstraint("version >= 0", name="version"),
    )

    text_sha256: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    question: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """What the writer is told: skill, level, languages, signature, tables, starter code."""
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """`coding.kits.KitContent`; none until it is written."""
    status: Mapped[str] = mapped_column(Text, server_default="wanted")
    problems: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    """Why it isn't ready, for a person."""
    version: Mapped[int] = mapped_column(Integer, server_default="0")
    """Goes up with every change of the content; a run says which version it used."""
    model: Mapped[str | None] = mapped_column(Text)
    edited_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    checked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CodingRun(IdMixin, TenantMixin, Base):
    """One time a candidate's code was run, or couldn't be (ADR-0141). Insert-only."""

    __tablename__ = "coding_runs"
    __table_args__ = (
        *_question_fks(),
        CheckConstraint(_in("kind", RUN_KINDS), name="kind"),
        CheckConstraint(_in("status", RUN_STATUSES), name="status"),
        CheckConstraint(_in("language", CODING_LANGUAGES), name="language"),
        CheckConstraint("passed >= 0 AND passed <= total", name="passed"),
        Index("ix_coding_runs_interview_id", "interview_id", "question_id", "created_at"),
    )

    interview_id: Mapped[UUID]
    question_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    """`examples`: the candidate ran the visible examples. `tests`: the final code on every test.
    `repaired`: the same after the smallest repair, which never counts as the candidate's own."""
    language: Mapped[str] = mapped_column(Text)
    code_sha256: Mapped[str] = mapped_column(Text)
    kit_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    passed: Mapped[int] = mapped_column(Integer, server_default="0")
    total: Mapped[int] = mapped_column(Integer, server_default="0")
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    """`coding.testing.TestReport`."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
