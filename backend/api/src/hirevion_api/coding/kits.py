"""A coding question's tests and accepted approaches, for the people who ask it (C9, Q13 and Q79;
ADR-0142): read them, change them, or have them written again. A changed set is run in the sandbox
before it is used, so an answer comes back as `checking`."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import resource_scope
from hirevion_core.coding.kits import (
    Approach,
    CaseKind,
    KitCase,
    KitContent,
    ask_for,
    faults,
    kit_for,
    want_for_item,
)
from hirevion_core.coding.sandbox.jobs import CASE_MS_DEFAULT
from hirevion_core.coding.starters import Signature
from hirevion_core.engine.context import ContextBuilder
from hirevion_core.interviews import assignment, questions
from hirevion_core.models import CodingKit, InterviewQuestionPlan, User

router = api_router(tags=["coding"])

ViewsQuestions = Annotated[Principal, requires("questions.view")]
ManagesQuestions = Annotated[Principal, requires("questions.manage")]
ViewsInterviews = Annotated[Principal, requires("interviews.view")]
JSON_MAX = 20_000


class CodingApproach(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    how: str = Field(min_length=1, max_length=1_500)
    time: str = Field(min_length=1, max_length=60)
    space: str = Field(min_length=1, max_length=60)
    key_ideas: list[str] = Field(default_factory=list, max_length=8)
    mistakes: list[str] = Field(default_factory=list, max_length=8)
    solution: str = Field(min_length=1, max_length=20_000)
    """Python for a function, one SQLite query for a query, whatever the candidate may use."""


class CodingTest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    kind: CaseKind
    args: str = Field(max_length=JSON_MAX)
    """A JSON list with one value for each parameter."""
    expected: str = Field("", max_length=JSON_MAX)
    """The right result as JSON. Empty: the accepted approaches work it out."""


class CodingTestsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=0)
    any_order: bool = False
    approaches: list[CodingApproach] = Field(min_length=1, max_length=4)
    tests: list[CodingTest] = Field(min_length=1, max_length=30)


class CodingTestsResponse(BaseModel):
    id: UUID | None
    """None when nobody has asked for them (a question that isn't about code, or an old one)."""
    status: Literal["none", "wanted", "checking", "ready", "needs_person"]
    problems: list[str]
    version: int
    query: bool
    signature: Signature | None
    any_order: bool
    approaches: list[CodingApproach]
    tests: list[CodingTest]
    edited_by: str | None
    checked_at: datetime | None


NONE = CodingTestsResponse(
    id=None,
    status="none",
    problems=[],
    version=0,
    query=False,
    signature=None,
    any_order=False,
    approaches=[],
    tests=[],
    edited_by=None,
    checked_at=None,
)


async def _shown(session: AsyncSession, kit: CodingKit | None) -> CodingTestsResponse:
    if kit is None:
        return NONE
    content = KitContent.model_validate(kit.content) if kit.content else None
    editor = await session.get(User, kit.edited_by) if kit.edited_by else None
    return CodingTestsResponse(
        id=kit.id,
        status=kit.status,  # type: ignore[arg-type]
        problems=[str(item) for item in kit.problems],
        version=kit.version,
        query=bool(kit.question.get("query")),
        signature=content.signature if content else None,
        any_order=content.any_order if content else False,
        approaches=[CodingApproach(**item.model_dump()) for item in content.approaches]
        if content
        else [],
        tests=[
            CodingTest(
                name=case.name,
                kind=case.kind,
                args=json.dumps(case.args, ensure_ascii=False),
                # A long answer is kept as a digest, and worked out again after a change.
                expected=json.dumps(case.expected, ensure_ascii=False)
                if case.known and case.expected_sha256 is None
                else "",
            )
            for case in content.cases
        ]
        if content
        else [],
        edited_by=editor.name if editor else None,
        checked_at=kit.checked_at,
    )


@router.get("/questions/{question_id}/coding-tests")
async def question_coding_tests(
    question_id: UUID, request: Request, principal: ViewsQuestions
) -> CodingTestsResponse:
    """What a library question's answers are judged with: the tests and the accepted approaches."""
    async with own_tenant(request, principal) as session:
        found = await questions.get_question(session, question_id)
        return await _shown(session, await kit_for(session, found.version.text))


@router.post("/questions/{question_id}/coding-tests", status_code=202)
async def write_question_coding_tests(
    question_id: UUID, request: Request, principal: ManagesQuestions
) -> CodingTestsResponse:
    """Has a library question's tests and approaches written by the AI: for the first time, or
    again in place of the ones it has."""
    async with own_tenant(request, principal) as session:
        found = await questions.get_question(session, question_id)
        if found.version.type != "coding":
            raise Conflict("not-a-coding-question", "Only a coding question has tests")
        if not await questions.want_version_kit(session, found.version):
            kit = await kit_for(session, found.version.text)
            if kit is not None:
                await _again(session, kit)
        await record(
            session,
            principal.actor(request),
            "coding_tests.requested",
            "question",
            question_id,
        )
        return await _shown(session, await kit_for(session, found.version.text))


async def _again(session: AsyncSession, kit: CodingKit) -> None:
    kit.status, kit.problems = "wanted", []
    kit.edited_by = None
    await session.flush()
    await ask_for(session, kit.organization_id, kit.id)


@router.get("/interviews/{interview_id}/question-plan/coding-tests")
async def interview_coding_tests(
    interview_id: UUID, request: Request, principal: ViewsInterviews
) -> CodingTestsResponse:
    """The same for the coding question this interview will ask: the template's, else the one
    its plan holds."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(session, interview_id, scope)
        pinned = await ContextBuilder().pinned(session, interview.questions)
        text = next((q.text for q in pinned if q.type == "coding"), None)
        if text is None:
            plan = await session.get(InterviewQuestionPlan, interview.id)
            entry = (
                next((e for e in plan.items if e.get("type") == "coding"), None) if plan else None
            )
            if entry is None:
                return NONE
            text = str(entry["text"])
            if await kit_for(session, text) is None:
                # A plan from before there were tests: they are asked for when somebody looks.
                await want_for_item(session, interview.organization_id, entry)
        return await _shown(session, await kit_for(session, text))


def _value(text: str, where: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as error:
        raise Invalid("not-json", f"{where} isn't valid JSON", field="tests") from error


@router.put("/coding-tests/{kit_id}")
async def update_coding_tests(
    kit_id: UUID, body: CodingTestsBody, request: Request, principal: ManagesQuestions
) -> CodingTestsResponse:
    """Changes the tests and approaches. They are run in the sandbox next, and used again once
    every accepted approach has passed every test."""
    async with own_tenant(request, principal) as session:
        kit = await session.get(CodingKit, kit_id, with_for_update=True)
        if kit is None:
            raise NotFound("coding-tests-not-found", "No such tests")
        if kit.version != body.version:
            raise Conflict("coding-tests-changed", "The tests were changed after you opened them")
        old = KitContent.model_validate(kit.content) if kit.content else None
        given = kit.question.get("signature")
        cases = []
        for test in body.tests:
            args = _value(test.args, f"“{test.name}”: what the test gives")
            if not isinstance(args, list):
                raise Invalid(
                    "not-a-list", f"“{test.name}”: write the values as a JSON list", field="tests"
                )
            known = bool(test.expected.strip())
            cases.append(
                KitCase(
                    name=test.name,
                    kind=test.kind,
                    args=args,
                    expected=_value(test.expected, f"“{test.name}”: the result") if known else None,
                    known=known,
                )
            )
        content = KitContent(
            signature=old.signature if old else Signature.model_validate(given) if given else None,
            tables=old.tables if old else kit.question.get("tables") or [],
            any_order=body.any_order,
            approaches=[Approach(**item.model_dump()) for item in body.approaches],
            cases=cases,
            random_inputs=old.random_inputs if old else [],
            case_ms=old.case_ms if old else CASE_MS_DEFAULT,
        )
        found = faults(content, kit.question)
        if found:
            raise Invalid("coding-tests-invalid", found[0], field="tests")
        kit.content = content.model_dump(mode="json")
        kit.status, kit.problems = "checking", []
        kit.version += 1
        kit.edited_by = principal.user_id
        await session.flush()
        await ask_for(session, kit.organization_id, kit.id)
        await record(
            session,
            principal.actor(request),
            "coding_tests.updated",
            "coding_kit",
            kit.id,
            details={"version": kit.version, "tests": len(cases)},
        )
        return await _shown(session, kit)
