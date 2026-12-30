"""One sync of an integration (D6-2; ADR-0064): pull jobs and candidates, push results.

- **Idempotent:** every external record is found again through `integration_links`
  (integration, kind, external id) before anything is created, so a second run creates nothing
  and only updates what changed.
- **Jobs:** a new one is created as a draft (a recruiter completes it before screening); later
  runs keep its title, location and description in step. Hirevion's own status is left alone.
- **Candidates:** matched by link, then by email or phone (the same rule as resumes), else
  created; each application is linked and created with `source = 'ats'` at the `uploaded`
  stage (screening waits for a resume).
- **Results:** for each linked application whose interview has a newer ready evaluation than
  the one pushed, the scores as the portal shows them go to the ATS.
- **One run at a time** per integration (its row is locked); every run is recorded, with an
  `AdapterError` stored on the run and the integration rather than raised.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.candidates.dedupe import match
from hirevion_core.candidates.search import refresh as refresh_search
from hirevion_core.documents.pii import normalise_phone
from hirevion_core.hiring.scores import latest_evaluation, score_view
from hirevion_core.integrations.model import (
    AdapterError,
    AtsAdapter,
    ExternalCandidate,
    ExternalJob,
    OutboundResult,
)
from hirevion_core.jobs.jobs import JobChanges, create_job, update_job
from hirevion_core.models import (
    Application,
    Candidate,
    Integration,
    IntegrationLink,
    IntegrationRun,
    Interview,
    Job,
)
from hirevion_core.notifications.events import connection_failing
from hirevion_core.webhooks.events import announce, application_data

EXTERNAL_ID_MAX = 200
DESCRIPTION_MAX = 50_000


class _Links:
    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        self.session = session
        self.integration = integration

    async def find(self, kind: str, external_id: str) -> IntegrationLink | None:
        return await self.session.scalar(
            select(IntegrationLink).where(
                IntegrationLink.integration_id == self.integration.id,
                IntegrationLink.kind == kind,
                IntegrationLink.external_id == external_id,
            )
        )

    async def put(self, kind: str, external_id: str, local_id: UUID) -> IntegrationLink:
        link = await self.find(kind, external_id)
        if link is None:
            link = IntegrationLink(
                organization_id=self.integration.organization_id,
                integration_id=self.integration.id,
                kind=kind,
                external_id=external_id,
                local_id=local_id,
            )
            self.session.add(link)
        else:
            link.local_id, link.synced_at = local_id, datetime.now(UTC)
        await self.session.flush()
        return link


async def _job(
    session: AsyncSession, actor: Actor, links: _Links, external: ExternalJob, counts: Counter[str]
) -> Job:
    link = await links.find("job", external.external_id)
    job = await session.get(Job, link.local_id) if link is not None else None
    if job is None:
        job = await create_job(
            session,
            actor,
            JobChanges(
                title=external.title[:200],
                location=external.location,
                description=(external.description or "")[:DESCRIPTION_MAX],
            ),
        )
        await links.put("job", external.external_id, job.id)
        counts["jobs_created"] += 1
        return job
    changes: dict[str, Any] = {}
    if job.title != external.title[:200]:
        changes["title"] = external.title[:200]
    if external.location is not None and job.location != external.location:
        changes["location"] = external.location
    description = (external.description or "")[:DESCRIPTION_MAX]
    if external.description is not None and job.description != description:
        changes["description"] = description
    if changes:
        job = await update_job(session, actor, job.id, JobChanges(**changes))
        counts["jobs_updated"] += 1
    return job


async def _candidate(
    session: AsyncSession,
    actor: Actor,
    links: _Links,
    external: ExternalCandidate,
    counts: Counter[str],
) -> Candidate:
    link = await links.find("candidate", external.external_id)
    candidate = await session.get(Candidate, link.local_id) if link is not None else None
    if candidate is None:
        phone = normalise_phone(external.phone or "") if external.phone else None
        found = await match(session, email=external.email, phone=phone, name=external.name)
        candidate = found.candidate if found.reason in ("email", "phone") else None
        if candidate is None:
            candidate = Candidate(
                organization_id=links.integration.organization_id,
                name=external.name[:200],
                email=external.email,
                phone=phone,
                created_by=actor.user_id,
            )
            session.add(candidate)
            await session.flush()
            await refresh_search(session, candidate.id)
            await announce(
                session,
                candidate.organization_id,
                "candidate.created",
                {"candidate_id": str(candidate.id)},
            )
            counts["candidates_created"] += 1
        await links.put("candidate", external.external_id, candidate.id)
    return candidate


async def _application(
    session: AsyncSession,
    actor: Actor,
    links: _Links,
    job: Job,
    candidate: Candidate,
    external: ExternalCandidate,
    counts: Counter[str],
) -> None:
    link = await links.find("application", external.application_external_id)
    if link is not None and await session.get(Application, link.local_id) is not None:
        return
    application = await session.scalar(
        select(Application).where(
            Application.job_id == job.id, Application.candidate_id == candidate.id
        )
    )
    if application is None:
        application = Application(
            organization_id=links.integration.organization_id,
            candidate_id=candidate.id,
            job_id=job.id,
            stage="uploaded",
            source="ats",
            created_by=actor.user_id,
        )
        session.add(application)
        await session.flush()
        await announce(
            session,
            application.organization_id,
            "application.created",
            application_data(application),
        )
        counts["applications_created"] += 1
    await links.put("application", external.application_external_id, application.id)


async def _push(
    session: AsyncSession, adapter: AtsAdapter, links: _Links, counts: Counter[str]
) -> None:
    found = await session.scalars(
        select(IntegrationLink).where(
            IntegrationLink.integration_id == links.integration.id,
            IntegrationLink.kind == "application",
        )
    )
    application_links: list[IntegrationLink] = list(found.all())
    for link in application_links:
        application = await session.get(Application, link.local_id)
        if application is None:
            continue
        interview = await session.scalar(
            select(Interview)
            .where(Interview.application_id == application.id)
            .order_by(Interview.created_at.desc())
            .limit(1)
        )
        evaluation = await latest_evaluation(session, interview.id) if interview else None
        if interview is None or evaluation is None or evaluation.id == link.pushed_evaluation_id:
            continue
        view = await score_view(session, interview, evaluation=evaluation)
        candidate_link = await session.scalar(
            select(IntegrationLink.external_id).where(
                IntegrationLink.integration_id == links.integration.id,
                IntegrationLink.kind == "candidate",
                IntegrationLink.local_id == application.candidate_id,
            )
        )
        written = await adapter.push_result(
            OutboundResult(
                application_external_id=link.external_id,
                candidate_external_id=candidate_link,
                interview_id=interview.id,
                evaluation_id=evaluation.id,
                overall_score=view.overall.value,
                communication_score=view.communication.value,
                hiring_status=application.hiring_status,
                completed_at=evaluation.completed_at,
                skills={name: score.value for name, score in view.skills.items()},
                withheld_reason=view.withheld_reason,
            )
        )
        if not written:
            continue
        link.pushed_evaluation_id = evaluation.id
        await session.flush()
        counts["results_pushed"] += 1


async def _isolated(session: AsyncSession, counts: Counter[str], kind: str, work: Any) -> Any:
    """Runs one record's work in a savepoint: a record the database or a rule refuses is skipped
    and counted, without undoing the others."""
    try:
        async with session.begin_nested():
            return await work()
    except (Invalid, IntegrityError, DataError):
        counts[f"{kind}_skipped"] += 1
        return None


async def _tell(session: AsyncSession, actor: Actor, integration: Integration) -> None:
    """The administrators hear that it stopped working, except the one who is looking at it."""
    await connection_failing(
        session,
        integration.organization_id,
        "integration",
        integration.id,
        integration.name,
        by=actor.user_id,
    )


async def record_failure(
    session: AsyncSession, actor: Actor, integration: Integration, message: str
) -> IntegrationRun:
    """A run that couldn't start (the ATS unreachable, the credentials unreadable), recorded like
    any other so the page shows why."""
    now = datetime.now(UTC)
    run = IntegrationRun(
        organization_id=integration.organization_id,
        integration_id=integration.id,
        status="failed",
        error=message[:500],
        started_by=actor.user_id,
        finished_at=now,
    )
    session.add(run)
    integration.last_error, integration.last_sync_at = run.error, now
    await session.flush()
    await _tell(session, actor, integration)
    await record(
        session,
        actor,
        "integration.synced",
        "integration",
        integration.id,
        details={"status": "failed", "counts": {}},
    )
    return run


async def run_sync(
    session: AsyncSession, actor: Actor, integration: Integration, adapter: AtsAdapter
) -> IntegrationRun:
    """Runs one sync in the caller's transaction, with `integration` locked by the caller. Each
    record is isolated (a refused one is skipped and counted); an ATS failure ends the run as
    failed, keeping what was imported before it."""
    run = IntegrationRun(
        organization_id=integration.organization_id,
        integration_id=integration.id,
        status="running",
        started_by=actor.user_id,
    )
    session.add(run)
    await session.flush()
    counts: Counter[str] = Counter()
    links = _Links(session, integration)
    try:
        for external_job in await adapter.jobs():
            if not _fits(external_job.external_id):
                counts["jobs_skipped"] += 1
                continue
            known = await links.find("job", external_job.external_id)
            if external_job.state != "open" and known is None:
                continue  # a closed job never seen before isn't imported
            job = await _isolated(
                session,
                counts,
                "jobs",
                lambda e=external_job: _job(session, actor, links, e, counts),
            )
            if job is None or external_job.state != "open":
                continue
            for external in await adapter.candidates(external_job):
                if not (_fits(external.external_id) and _fits(external.application_external_id)):
                    counts["candidates_skipped"] += 1
                    continue

                async def one(e: ExternalCandidate = external, j: Job = job) -> None:
                    candidate = await _candidate(session, actor, links, e, counts)
                    await _application(session, actor, links, j, candidate, e, counts)

                await _isolated(session, counts, "candidates", one)
        await _push(session, adapter, links, counts)
    except AdapterError as error:
        run.status, run.error = "failed", str(error)[:500]
        integration.last_error = run.error
    else:
        run.status = "succeeded"
        integration.last_error = None
    finally:
        await adapter.aclose()
    now = datetime.now(UTC)
    run.counts, run.finished_at = dict(counts), now
    integration.last_sync_at = now
    await session.flush()
    if run.status == "failed":
        await _tell(session, actor, integration)
    await record(
        session,
        actor,
        "integration.synced",
        "integration",
        integration.id,
        details={"status": run.status, "counts": dict(counts)},
    )
    return run


def _fits(external_id: str) -> bool:
    return 1 <= len(external_id) <= EXTERNAL_ID_MAX
