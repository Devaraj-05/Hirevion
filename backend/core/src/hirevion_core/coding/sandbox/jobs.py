"""What goes to the runner and what comes back (ADR-0141).

A job carries the code and the inputs. It never carries the expected answers: neither the
sandbox nor the runner knows what is right, so nothing in there can be stolen or faked into a
pass. What comes back is untrusted text of a limited size.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from hirevion_core.coding.starters import Record, Signature

CODE_MAX = 256 * 1024
CASES_MAX = 60
CASE_MS_DEFAULT = 3_000
CASE_MS_MAX = 15_000
ERROR_MAX = 500
PRINTED_MAX = 4_000

CaseStatus = Literal["ok", "error", "timeout", "memory", "output", "crashed", "not_reached"]
RunStatus = Literal["ran", "compile_error", "not_run"]


class Job(BaseModel):
    id: str
    language: str
    code: str = Field(max_length=CODE_MAX)
    signature: Signature | None = None
    tables: list[Record] = Field(default_factory=list)
    """A query's tables, when there is no signature."""
    cases: list[list[Any]] = Field(max_length=CASES_MAX)
    """Each test's arguments; recipes are made into values by the runner."""
    shifts: list[int] = Field(default_factory=list)
    """Each test's shift of its recipes' seeds (none: 0)."""
    case_ms: int = Field(CASE_MS_DEFAULT, ge=100, le=CASE_MS_MAX)
    """How long one test may take, by the clock outside the sandbox."""
    urgent: bool = False
    """Somebody waits for it: a candidate running the examples."""
    expires_at: float = 0
    """When nobody waits for it any more (seconds since 1970)."""


class CaseResult(BaseModel):
    status: CaseStatus
    value: Any = None
    error: str = Field(default="", max_length=ERROR_MAX * 2)
    ms: int | None = None
    """As the sandbox told it. It can't be trusted, so nothing is decided from it."""


class RunResult(BaseModel):
    status: RunStatus
    reason: str = ""
    """Why it wasn't run (`runner_away`, `busy`, `language`, `runner_error`)."""
    cases: list[CaseResult] = Field(default_factory=list)
    error: str = Field(default="", max_length=PRINTED_MAX)
    """The compiler's words, or what stopped the code before the first test."""
    printed: str = Field(default="", max_length=PRINTED_MAX)
    renamed: bool = False
    """The function had another name than asked for, and was found all the same."""
    ms: int = 0


def not_run(reason: str) -> RunResult:
    return RunResult(status="not_run", reason=reason)
