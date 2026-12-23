"""What a candidate agreed to, and taking it back (Q149, Q165; ADR-0128): the portal's own
consent routes, the public policy texts by version, and what the recruiting team sees."""

from __future__ import annotations

from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import Path, Query, Request, Response

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import client_ip, get_db, get_storage
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.portal.schemas import (
    ConsentAnswerItem,
    ConsentEffects,
    ConsentRecord,
    ConsentWithdraw,
    PolicyResponse,
    PolicyVersionItem,
)
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.access.scope import resource_scope
from hirevion_core.candidate_portal import consent, notices
from hirevion_core.candidate_portal.consent import ConsentState
from hirevion_core.governance.retention import Blobs
from hirevion_core.interviews import assignment
from hirevion_core.models import CandidateAccount
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["portal"])
team_router = api_router(tags=["interviews"])

# Taking something back deletes files and may write to the recruiters.
WITHDRAWALS_BY_ACCOUNT = RateRule("portal-consent-account", 30, 3600, fail_closed=True)

Views = Annotated[Principal, requires("interviews.view")]


def _record(state: ConsentState) -> ConsentRecord:
    row = state.consent
    return ConsentRecord(
        interview_id=state.interview.id,
        interview_reference=state.reference,
        job_title=state.job_title,
        interview_status=state.interview.status,
        notice_version=row.notice_version,
        basis=row.basis,  # type: ignore[arg-type]
        locale=row.locale,
        asked_at=state.asked_at,
        withdrawn_at=row.created_at if row.kind == "withdrawn" else None,
        items=[
            ConsentAnswerItem(
                purpose=str(item["purpose"]),
                group=item.get("group"),
                text=item.get("text"),
                required=bool(item.get("required")),
                accepted=bool(item.get("accepted")),
                withdrawn=bool(item.get("withdrawn")),
            )
            for item in row.items
        ],
        policies=row.policies,
        changed_policies=state.changed_policies,
        can_withdraw=state.can_withdraw,
        effects=ConsentEffects.model_validate(row.effects),
    )


@router.get("/portal/consent")
async def list_portal_consents(request: Request, context: CurrentCandidate) -> list[ConsentRecord]:
    """What the candidate agreed to for each interview, as it stands now."""
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        return [_record(state) for state in await consent.consents(session, account)]


@router.post("/portal/consent/{interview_id}/withdraw")
async def withdraw_portal_consent(
    interview_id: UUID,
    body: ConsentWithdraw,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> ConsentRecord:
    """Takes back one or more purposes. Before the interview they are switched off; after it, a
    recording's files are deleted at once and the rest is asked of the recruiting team
    (`effects`). 409 `interview-running` while the interview runs."""
    await enforce(request, response, WITHDRAWALS_BY_ACCOUNT, str(context.account_id))
    storage: Any = await _storage(request)
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        state = await consent.withdraw(
            session,
            account,
            interview_id,
            body.purposes,
            blobs=cast("Blobs | None", storage),
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
            settings=request.app.state.identity,
        )
        return _record(state)


async def _storage(request: Request) -> Any:
    """The file storage, or None when this API has none: the team is then asked to delete."""
    try:
        return get_storage(request)
    except ProblemError:
        return None


PolicyKey = Literal["privacy", "recording", "proctoring", "data-retention", "deletion", "support"]


@router.get("/portal/policies/{key}")
async def get_portal_policy(
    key: Annotated[PolicyKey, Path()],
    version: Annotated[str | None, Query(max_length=20, description="A listed version.")] = None,
    locale: Annotated[str | None, Query(max_length=10, description="en-IN or en-US.")] = None,
) -> PolicyResponse:
    """One policy as it is now, or as an earlier version said it, with the list of versions."""
    policy = notices.policy_text(key, version, locale)
    if policy is None:
        raise ProblemError(404, "policy-not-found", "No such policy or version")
    versions = notices.policy_versions().get(key, [])
    return PolicyResponse(
        key=policy.key,
        title=policy.title,
        body=policy.body,
        version=policy.version,
        current=bool(versions) and policy.version == versions[0].version,
        versions=[
            PolicyVersionItem(version=v.version, material=v.material, changes=v.changes)
            for v in versions
        ],
    )


@team_router.get("/interviews/{interview_id}/consent")
async def interview_consent(
    interview_id: UUID, request: Request, principal: Views
) -> ConsentRecord | None:
    """What the candidate agreed to, refused and took back for this interview; null before they
    were asked."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(session, interview_id, scope)
        state = await consent.state_of(session, interview)
        return _record(state) if state is not None else None
