"""A candidate's code on its question's tests (C9, Q79; ADR-0141).

`tested` runs the final code once and keeps the result, so asking again (a repeated or a pinned
evaluation) gives the same one. `run_examples` is the candidate's own try during the interview:
the visible examples and nothing else. Neither ever raises because of the runner: when it is
away the result is "not run", which says nothing about the candidate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.coding.console import CODE_MAX_BYTES, offered_languages, sha256
from hirevion_core.coding.kits import CaseKind, KitCase, KitContent, job_for, ready_kit, right
from hirevion_core.coding.sandbox.jobs import CASE_MS_MAX, Job, RunResult, not_run
from hirevion_core.coding.sandbox.queue import EXAMPLES_WAIT, TESTS_WAIT, CodeRunner
from hirevion_core.db.session import Database
from hirevion_core.models import CodingRun, Interview, InterviewQuestion

RUNS_MAX = 40
"""How often a candidate may run the examples of one question."""
SHOWN_MAX = 600
CaseResultStatus = Literal[
    "passed", "wrong", "error", "timeout", "memory", "output", "crashed", "not_reached"
]


class CaseReport(BaseModel):
    """One test and how the code did."""

    name: str
    kind: CaseKind
    status: CaseResultStatus
    args: str = ""
    """What it was given, what it should give and what it gave, as text and cut to a length."""
    expected: str = ""
    got: str = ""
    error: str = ""


class TestReport(BaseModel):
    """How a piece of code did on a question's tests."""

    __test__ = False  # not a test class, whatever pytest thinks of its name

    status: Literal["ran", "compile_error", "not_run"]
    reason: str = ""
    """Why it wasn't run: `no_tests`, `runner_away`, `busy`, `language`, `runner_error`."""
    error: str = ""
    """The compiler's words, or what stopped the code before the first test."""
    cases: list[CaseReport] = Field(default_factory=list)
    passed: int = 0
    total: int = 0
    printed: str = ""
    renamed: bool = False
    kit_version: int | None = None

    def of(self, *kinds: str) -> tuple[int, int]:
        """How many tests of these kinds passed, of how many."""
        chosen = [case for case in self.cases if case.kind in kinds]
        return sum(case.status == "passed" for case in chosen), len(chosen)


def untested(reason: str) -> TestReport:
    return TestReport(status="not_run", reason=reason)


def _cut(value: Any) -> str:
    import json

    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= SHOWN_MAX else f"{text[: SHOWN_MAX - 3]}..."


def report_of(
    result: RunResult, cases: Sequence[KitCase], *, any_order: bool, kit_version: int | None
) -> TestReport:
    """The runner's untrusted answer, compared with the right results."""
    if result.status != "ran":
        # Code that doesn't start passes none of its tests, and there are that many.
        total = len(cases) if result.status == "compile_error" else 0
        return TestReport(
            status=result.status,
            reason=result.reason,
            error=result.error,
            total=total,
            printed=result.printed,
            kit_version=kit_version,
        )
    out = []
    for case, got in zip(cases, result.cases, strict=True):
        status: CaseResultStatus = got.status if got.status != "ok" else "wrong"
        if got.status == "ok" and right(case, got.value, any_order=any_order):
            status = "passed"
        out.append(
            CaseReport(
                name=case.name,
                kind=case.kind,
                status=status,
                args=_cut(case.args),
                expected=_cut(case.expected) if case.expected_sha256 is None else "",
                got=_cut(got.value) if got.status == "ok" else "",
                error=got.error,
            )
        )
    return TestReport(
        status="ran",
        cases=out,
        passed=sum(case.status == "passed" for case in out),
        total=len(out),
        printed=result.printed,
        renamed=result.renamed,
        kit_version=kit_version,
    )


async def run_cases(
    runner: CodeRunner,
    content: KitContent,
    kit_version: int,
    *,
    language: str,
    code: str,
    only: Sequence[str] = (),
    urgent: bool = False,
) -> TestReport:
    cases = [case for case in content.cases if not only or case.kind in only]
    job = job_for(content, language=language, code=code, cases=cases, urgent=urgent)
    result = await runner.run(job, wait=EXAMPLES_WAIT if urgent else TESTS_WAIT)
    if not urgent:
        result = await _slow_ones_again(runner, job, result)
    return report_of(result, cases, any_order=content.any_order, kit_version=kit_version)


async def _slow_ones_again(runner: CodeRunner, job: Job, result: RunResult) -> RunResult:
    """Tests that ran out of time get a second try with twice the time: a busy machine must not
    cost anybody a test. Code that really is too slow or never ends fails again."""
    slow = [index for index, case in enumerate(result.cases) if case.status == "timeout"]
    if result.status != "ran" or not slow:
        return result
    again = await runner.run(
        job.model_copy(
            update={
                "id": uuid4().hex,
                "cases": [job.cases[index] for index in slow],
                "shifts": [job.shifts[index] for index in slow] if job.shifts else [],
                "case_ms": min(CASE_MS_MAX, job.case_ms * 2),
            }
        ),
        wait=TESTS_WAIT,
    )
    if again.status != "ran":
        return result
    cases = list(result.cases)
    for index, case in zip(slow, again.cases, strict=True):
        if case.status != "not_reached":
            cases[index] = case
    return result.model_copy(update={"cases": cases})


def _row(
    organization_id: UUID,
    interview_id: UUID,
    question_id: UUID,
    kind: str,
    language: str,
    code: str,
    report: TestReport,
) -> CodingRun:
    return CodingRun(
        organization_id=organization_id,
        interview_id=interview_id,
        question_id=question_id,
        kind=kind,
        language=language,
        code_sha256=sha256(code),
        kit_version=report.kit_version,
        status=report.status,
        passed=report.passed,
        total=report.total,
        report=report.model_dump(mode="json"),
    )


@dataclass(frozen=True, slots=True)
class Tester:
    """Runs one interview's code answers and keeps what came out."""

    db: Database
    runner: CodeRunner
    organization_id: UUID
    interview_id: UUID

    async def kit(self, text: str) -> tuple[KitContent, int] | None:
        async with self.db.tenant(self.organization_id) as session:
            found = await ready_kit(session, text)
        return (found[1], found[0].version) if found else None

    async def tested(
        self,
        question_id: UUID,
        text: str,
        *,
        language: str,
        code: str,
        kind: Literal["tests", "repaired"] = "tests",
    ) -> TestReport:
        """The code's results on every test: the ones kept for this very code, else new ones."""
        async with self.db.tenant(self.organization_id) as session:
            kept = await session.scalar(
                select(CodingRun)
                .where(
                    CodingRun.interview_id == self.interview_id,
                    CodingRun.question_id == question_id,
                    CodingRun.kind == kind,
                    CodingRun.language == language,
                    CodingRun.code_sha256 == sha256(code),
                    CodingRun.status != "not_run",
                )
                .order_by(CodingRun.created_at.desc())
                .limit(1)
            )
            if kept is not None:
                return TestReport.model_validate(kept.report)
            found = await ready_kit(session, text)
        if found is None:
            return untested("no_tests")
        kit, content = found
        report = await run_cases(self.runner, content, kit.version, language=language, code=code)
        async with self.db.tenant(self.organization_id) as session:
            session.add(
                _row(
                    self.organization_id,
                    self.interview_id,
                    question_id,
                    kind,
                    language,
                    code,
                    report,
                )
            )
        return report


# The candidate's own runs


def examples_allowed(interview: Interview) -> bool:
    """The interview's setting; on unless it was turned off."""
    return bool(((interview.policy or {}).get("coding") or {}).get("run_examples", True))


async def _question(
    session: AsyncSession, interview_id: UUID, question_id: UUID
) -> tuple[Interview, InterviewQuestion]:
    interview = await session.get(Interview, interview_id)
    if interview is None:
        raise NotFound("interview-not-found", "No such interview")
    question = await session.get(InterviewQuestion, question_id)
    if question is None or question.interview_id != interview.id or question.kind != "coding":
        raise NotFound("question-not-found", "No such coding question in this interview")
    return interview, question


async def examples(session: AsyncSession, interview: Interview, text: str) -> list[KitCase]:
    """The tests the candidate may see and run; none when the question has no checked tests."""
    if not examples_allowed(interview):
        return []
    found = await ready_kit(session, text)
    return [case for case in found[1].cases if case.kind == "visible"] if found else []


async def run_examples(
    db: Database,
    runner: CodeRunner,
    organization_id: UUID,
    interview_id: UUID,
    question_id: UUID,
    *,
    language: str,
    code: str,
) -> TestReport:
    """The candidate runs the visible examples while the question is open."""
    async with db.tenant(organization_id) as session:
        interview, question = await _question(session, interview_id, question_id)
        if interview.status != "in_progress":
            raise Conflict("interview-not-in-progress", f"The interview is {interview.status}")
        if question.closed_at is not None:
            raise Conflict("question-not-current", "That question is closed")
        if not examples_allowed(interview):
            raise Conflict("examples-off", "This interview doesn't run code")
        if language not in offered_languages(question.languages):
            raise Invalid("language-not-offered", "Choose one of the languages", field="language")
        if len(code.encode("utf-8")) > CODE_MAX_BYTES:
            raise Invalid("code-too-large", "The code is too long", field="code")
        runs = await session.scalar(
            select(func.count()).where(
                CodingRun.question_id == question_id, CodingRun.kind == "examples"
            )
        )
        if int(runs or 0) >= RUNS_MAX:
            raise Conflict("too-many-runs", f"The examples can be run {RUNS_MAX} times")
        found = await ready_kit(session, question.text)
    if found is None:
        report = untested("no_tests")
    elif not code.strip():
        report = report_of(not_run("empty"), [], any_order=False, kit_version=None)
    else:
        kit, content = found
        report = await run_cases(
            runner,
            content,
            kit.version,
            language=language,
            code=code,
            only=("visible",),
            urgent=True,
        )
    async with db.tenant(organization_id) as session:
        session.add(
            _row(organization_id, interview_id, question_id, "examples", language, code, report)
        )
    return report
