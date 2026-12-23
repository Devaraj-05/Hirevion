"""An interview's questions as a recruiter reviews them (C9, Q64; ADR-0108): read them with
where each comes from, reword, replace, remove, add, reorder and approve them before the
interview starts. Changing them needs `interviews.manage` on that interview; each change names
the plan version it was made against and is refused when the questions changed meanwhile."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Path, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import idempotency_scope, own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.idempotency import Idempotency, idempotency
from hirevion_api.interviews.assigned import identity_settings, locked
from hirevion_api.interviews.assigned_schemas import (
    PersonRef,
    PlannedQuestionBody,
    QuestionAddBody,
    QuestionApprovalBody,
    QuestionEditBody,
    QuestionOrderBody,
    QuestionPlanResponse,
    QuestionReason,
    QuestionReplaceBody,
    QuestionWarning,
)
from hirevion_api.interviews.routes import ai_failed, ai_services
from hirevion_api.interviews.schemas import FollowUpRule
from hirevion_api.routing import api_router
from hirevion_core.access.scope import resource_scope
from hirevion_core.ai import AiServices
from hirevion_core.ai.types import AiError
from hirevion_core.engine.context import ContextBuilder, LibraryQuestion
from hirevion_core.interviews import assignment, plan_review
from hirevion_core.interviews.plan_review import Change, Desk, NewQuestion
from hirevion_core.interviews.templates import interview_rules
from hirevion_core.models import Interview, InterviewQuestionPlan, User

router = api_router(tags=["interviews"])

Views = Annotated[Principal, requires("interviews.view")]
Manages = Annotated[Principal, requires("interviews.manage")]
Idempotent = Annotated[Idempotency, Depends(idempotency)]
Key = Annotated[str, Path(max_length=100, description="The question's `key` in the plan.")]


def _rules(rules: list[dict[str, Any]]) -> list[FollowUpRule]:
    return [
        FollowUpRule(when=rule["when"], prompt=str(rule["prompt"])[:500])
        for rule in rules
        if rule.get("when") in ("strong", "partial", "weak") and rule.get("prompt")
    ]


def _question(entry: dict[str, Any]) -> PlannedQuestionBody:
    ref = entry.get("source_ref") or {}
    code, message = plan_review.reason(entry)
    return PlannedQuestionBody(
        key=str(entry["key"]),
        skill=str(entry["skill"]),
        difficulty=str(entry["difficulty"]),
        type=str(entry["type"]),
        text=str(entry["text"]),
        concept=entry.get("concept"),
        source="recruiter"
        if ref.get("from") == "recruiter"
        else (entry.get("source") or "generated"),
        reason=QuestionReason(code=code, message=message),  # type: ignore[arg-type]
        quote=ref.get("quote"),
        original=ref.get("original"),
        expected_concepts=[str(c) for c in entry.get("expected_concepts") or []],
        follow_ups=_rules(entry.get("follow_up_rules") or []),
        languages=[str(lang) for lang in entry.get("languages") or []],
        checked=entry.get("checked"),
        warnings=[QuestionWarning(**warning) for warning in entry.get("warnings") or []],
        edited=bool(entry.get("edited")),
        added=bool(entry.get("added")),
    )


def _pinned(question: LibraryQuestion) -> PlannedQuestionBody:
    return PlannedQuestionBody(
        key=f"q:{question.question_id}:{question.version}",
        skill=question.skill_name,
        difficulty=question.difficulty,
        type=question.type,
        text=question.text,
        concept=question.topic,
        source="library",
        reason=QuestionReason(code="pinned", message="Always asked: the template pins it"),
        quote=None,
        expected_concepts=list(question.expected_concepts),
        follow_ups=_rules([dict(rule) for rule in question.follow_up_rules]),
        languages=[str(lang) for lang in (question.coding or {}).get("languages") or []],
        checked=None,
        warnings=[],
        edited=False,
        added=False,
    )


async def _plan(
    session: AsyncSession, principal: Principal, interview: Interview
) -> QuestionPlanResponse:
    plan = await session.get(InterviewQuestionPlan, interview.id, populate_existing=True)
    required = (await interview_rules(session)).plan_approval
    approval = plan_review.approval_state(
        interview,
        plan.version if plan else None,
        plan.approved_version if plan else None,
        required=required,
    )
    approver = await session.get(User, plan.approved_by) if plan and plan.approved_by else None
    skills = [str(s["name"]) for s in interview.policy.get("skills") or []]
    items = list(plan.items) if plan else []
    skills += [str(entry["skill"]) for entry in items if entry["skill"] not in skills]
    return QuestionPlanResponse(
        status=plan.status if plan else "pending",  # type: ignore[arg-type]
        version=plan.version if plan else 0,
        questions=[_question(entry) for entry in items],
        pinned=[_pinned(q) for q in await ContextBuilder().pinned(session, interview.questions)],
        skills=list(dict.fromkeys(skills)),
        approval=approval,
        approved_by=PersonRef(id=approver.id, name=approver.name) if approver else None,
        approved_at=plan.approved_at if plan else None,
        invitation_waits=plan_review.invitation_waits(interview, approval, required=required),
        can_edit="interviews.manage" in principal.permissions
        and plan is not None
        and plan.status == "ready"
        and interview.status in plan_review.EDITABLE,
    )


@router.get("/interviews/{interview_id}/question-plan")
async def get_question_plan(
    interview_id: UUID, request: Request, principal: Views
) -> QuestionPlanResponse:
    """The questions prepared for the interview from the job and the resume (C8-10), each with
    where it comes from, why it is there, what may be asked next, and whether they're approved."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(session, interview_id, scope)
        return await _plan(session, principal, interview)


async def _desk(request: Request, principal: Principal, interview_id: UUID, version: int) -> Desk:
    """The questions as the AI needs them, read before anything is locked."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(session, interview_id, scope)
        return await plan_review.open_desk(session, interview, version)


def _critic(request: Request) -> AiServices | None:
    """The AI for judging a wording: without one, the plain rules judge alone."""
    ai: AiServices | None = getattr(request.app.state, "ai", None)
    return ai


@router.patch("/interviews/{interview_id}/question-plan/questions/{key}")
async def edit_planned_question(
    interview_id: UUID, key: Key, body: QuestionEditBody, request: Request, principal: Manages
) -> QuestionPlanResponse:
    """Rewords a question, or changes what a strong answer covers or what is asked next. The
    quality gate's advice comes back as `warnings`; only a question about something a hiring
    decision may not use is refused."""
    change = Change(
        text=body.text,
        expected_concepts=body.expected_concepts,
        follow_ups=body.follow_ups.model_dump() if body.follow_ups is not None else None,
    )
    desk = await _desk(request, principal, interview_id, body.version)
    judgement = await plan_review.judge_change(_critic(request), desk, key, change)
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.edit(
            session, principal.actor(request), interview, body.version, key, change, judgement
        )
        return await _plan(session, principal, interview)


@router.post("/interviews/{interview_id}/question-plan/questions/{key}/replacement")
async def replace_planned_question(
    interview_id: UUID, key: Key, body: QuestionReplaceBody, request: Request, principal: Manages
) -> QuestionPlanResponse:
    """Swaps a question for an approved one from the library, or for a new one the AI writes on
    the same skill at the same level, through the same checks as the rest."""
    desk = await _desk(request, principal, interview_id, body.version)
    judgement = None
    if body.library_question_id is None:
        try:
            new = await plan_review.another(ai_services(request), desk, key)
        except AiError as error:
            raise ai_failed(error) from error
    else:
        desk.entry(key)
        async with own_tenant(request, principal) as reading:
            new = await plan_review.from_library(
                reading, desk, body.library_question_id, instead_of=key
            )
        judgement = await plan_review.judge_library(_critic(request), desk, new, instead_of=key)
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.replace(
            session,
            principal.actor(request),
            interview,
            body.version,
            key,
            new,
            desk,
            judgement,
        )
        return await _plan(session, principal, interview)


@router.delete("/interviews/{interview_id}/question-plan/questions/{key}")
async def remove_planned_question(
    interview_id: UUID,
    key: Key,
    version: Annotated[int, Query(ge=1, description="The plan version being changed.")],
    request: Request,
    principal: Manages,
) -> QuestionPlanResponse:
    """Takes a question out. A required skill keeps at least one, so it can still be scored."""
    desk = await _desk(request, principal, interview_id, version)
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.remove(session, principal.actor(request), interview, version, key, desk)
        return await _plan(session, principal, interview)


@router.post("/interviews/{interview_id}/question-plan/questions", status_code=201)
async def add_planned_question(
    interview_id: UUID,
    body: QuestionAddBody,
    request: Request,
    principal: Manages,
    idem: Idempotent,
) -> QuestionPlanResponse:
    """Adds the recruiter's own question, or an approved one from the library. Their wording is
    checked like the AI's: the advice comes back as `warnings`."""
    async with own_tenant(request, principal) as session:

        async def create() -> QuestionPlanResponse:
            scope = await resource_scope(session, principal.user_id)
            reading = await assignment.get_interview(session, interview_id, scope)
            desk = await plan_review.open_desk(session, reading, body.version)
            if body.library_question_id is not None:
                new = await plan_review.from_library(session, desk, body.library_question_id)
                judgement = await plan_review.judge_library(_critic(request), desk, new)
            else:
                new = plan_review.written(
                    desk,
                    NewQuestion(
                        skill=body.skill or "",
                        difficulty=body.difficulty,
                        text=body.text or "",
                        type=body.type,
                        expected_concepts=body.expected_concepts,
                        follow_ups=body.follow_ups.model_dump(),
                    ),
                )
                judgement = await plan_review.judge(
                    _critic(request), desk, plan_review.wording_of(new)
                )
            session.expire_all()  # read again under the lock: nothing was held until now
            _, interview = await locked(session, principal, interview_id)
            await plan_review.add(
                session, principal.actor(request), interview, body.version, new, judgement
            )
            return await _plan(session, principal, interview)

        return await idem.run(
            session, principal.organization_id, idempotency_scope(principal), create
        )


@router.put("/interviews/{interview_id}/question-plan/order")
async def order_planned_questions(
    interview_id: UUID, body: QuestionOrderBody, request: Request, principal: Manages
) -> QuestionPlanResponse:
    """Puts one skill's questions in another order. The interviewer still picks the level from
    how the answers go, and takes the questions of a level in this order."""
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.reorder(
            session,
            principal.actor(request),
            interview,
            body.version,
            body.skill,
            body.keys,
        )
        return await _plan(session, principal, interview)


@router.post("/interviews/{interview_id}/question-plan/approval")
async def approve_question_plan(
    interview_id: UUID, body: QuestionApprovalBody, request: Request, principal: Manages
) -> QuestionPlanResponse:
    """Approves the questions as they stand. When the organisation asks for approval, this also
    sends the invitation that was waiting for it."""
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.approve(
            session,
            principal.actor(request),
            interview,
            body.version,
            settings=identity_settings(request),
        )
        return await _plan(session, principal, interview)


@router.post("/interviews/{interview_id}/question-plan/retry", status_code=202)
async def retry_question_plan(
    interview_id: UUID, request: Request, principal: Manages
) -> QuestionPlanResponse:
    """Asks for the questions again after they couldn't be prepared."""
    async with own_tenant(request, principal) as session:
        _, interview = await locked(session, principal, interview_id)
        await plan_review.ask_again(session, principal.actor(request), interview)
        return await _plan(session, principal, interview)
