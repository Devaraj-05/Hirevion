"""The `evaluation` stream's consumer (ADR-0015's delivery rules, ADR-0031).

`lifecycle.transition` queues `{"action": "evaluate"}` in the transaction that completes an
interview; an admin's request for a retry or a pinned re-run queues the same event with
`{"action": "evaluate"}` or `{"action": "rerun"}` (`request_evaluation`). The consumer evaluates
with the strong model; after its last attempt `give_up_evaluation` returns the interview to
`completed`, where an admin can ask again, and `UnfinishedEvaluations` asks again by itself: the
full model may be away for hours, and the interview waits for it rather than keeping a rough
score (ADR-0107).
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai import AiServices
from hirevion_core.coding.sandbox.queue import CodeRunner
from hirevion_core.db.session import Database
from hirevion_core.evaluation.compare import Tolerance
from hirevion_core.evaluation.service import (
    BY,
    STALE_AFTER,
    NothingToRerun,
    Unreproducible,
    evaluate_interview,
    record_failed_rerun,
    rerun_pinned,
)
from hirevion_core.governance.retention import organizations
from hirevion_core.interviews.lifecycle import EVALUATION_TOPIC, By, record_event, transition
from hirevion_core.models import Evaluation, Interview, InterviewEvent
from hirevion_core.outbox import publish_event

log = logging.getLogger(__name__)

RETRY_FIRST = timedelta(minutes=30)
"""How long after a run gives up it is asked for again; the wait doubles after each round..."""
RETRY_MOST = timedelta(hours=6)
"""...up to this..."""
RETRY_FOR = timedelta(days=7)
"""...until this long after the interview, when a person has to look."""
ATTEMPTS_PER_ROUND = 5
"""The stream delivers an event this many times before it gives up (`documents.consumer`)."""
RETRY_EVENT = "evaluation_retried"

__all__ = [
    "EVALUATION_TOPIC",
    "UnfinishedEvaluations",
    "give_up_evaluation",
    "handle_evaluation_event",
    "next_retry",
    "next_try_at",
    "request_evaluation",
    "retry_unfinished",
]


async def request_evaluation(
    session: AsyncSession,
    organization_id: UUID,
    interview_id: UUID,
    *,
    action: str = "evaluate",
    requested_by: UUID | None = None,
) -> None:
    """Queues an evaluation (`evaluate`: first or retried) or a pinned re-run (`rerun`)."""
    payload: dict[str, Any] = {"action": action, "interview_id": str(interview_id)}
    if requested_by is not None:
        payload["requested_by"] = str(requested_by)
    await publish_event(session, organization_id, EVALUATION_TOPIC, payload, key=str(interview_id))


async def handle_evaluation_event(
    db: Database,
    ai: AiServices,
    organization_id: UUID,
    payload: dict[str, Any],
    *,
    runner: CodeRunner | None = None,
) -> None:
    interview_id = UUID(str(payload["interview_id"]))
    action = payload.get("action")
    if action == "evaluate":
        await evaluate_interview(db, ai.llm, organization_id, interview_id, runner=runner)
    elif action == "rerun":
        requested = UUID(str(payload["requested_by"])) if payload.get("requested_by") else None
        try:
            await rerun_pinned(db, ai.llm, organization_id, interview_id, requested, Tolerance())
        except (NothingToRerun, Unreproducible) as error:
            # Retrying cannot help: keep the reason on a failed run and acknowledge the event.
            log.warning("Re-run of %s refused: %s", interview_id, error.code)
            await record_failed_rerun(db, organization_id, interview_id, requested, error)
    else:
        log.warning("Ignoring an evaluation event with action %r", action)


async def give_up_evaluation(db: Database, organization_id: UUID, payload: dict[str, Any]) -> None:
    """Called after the last attempt. A run that has stopped (its row untouched for
    `STALE_AFTER`) is failed, and an interview being evaluated with no live run goes back to
    `completed`. A run that is still alive is not this event's: a duplicate that only met
    `EvaluationBusy` leaves it alone."""
    interview_id = UUID(str(payload["interview_id"]))
    async with db.tenant(organization_id) as session:
        interview = await session.get(Interview, interview_id, with_for_update=True)
        if interview is None:
            return
        running = (
            await session.scalars(
                select(Evaluation).where(
                    Evaluation.interview_id == interview_id, Evaluation.status == "running"
                )
            )
        ).all()
        live = False
        for evaluation in running:
            if datetime.now(UTC) - evaluation.updated_at < STALE_AFTER:
                live = True
            else:
                evaluation.status, evaluation.error = "failed", "gave_up"
        if live:
            return
        if payload.get("action") == "evaluate" and interview.status == "evaluating":
            await transition(
                session,
                interview,
                "completed",
                "evaluation_failed",
                BY,
                reason="The evaluation could not be completed; ask for it again.",
            )


def next_try_at(last_failed_at: datetime, failures: int) -> datetime:
    """When an evaluation that failed `failures` times is asked for again."""
    rounds = max(1, -(-failures // ATTEMPTS_PER_ROUND))
    wait = min(RETRY_MOST, RETRY_FIRST * int(2 ** min(rounds - 1, 10)))
    return last_failed_at + wait


def will_retry(completed_at: datetime | None, at: datetime) -> bool:
    """Whether a try at `at` is still within the days an interview is retried for."""
    return completed_at is not None and at <= completed_at + RETRY_FOR


async def next_retry(session: AsyncSession, interview: Interview) -> datetime | None:
    """When a failed evaluation is asked for again by itself; None once a person has to look."""
    row = (
        await session.execute(
            select(
                func.count(),
                func.max(func.coalesce(Evaluation.completed_at, Evaluation.updated_at)),
            ).where(
                Evaluation.interview_id == interview.id,
                Evaluation.kind == "initial",
                Evaluation.status == "failed",
            )
        )
    ).one()
    if not row[0] or interview.status != "completed":
        return None
    at = next_try_at(row[1], row[0])
    return at if will_retry(interview.completed_at, at) else None


async def retry_unfinished(
    session: AsyncSession, organization_id: UUID, now: datetime, limit: int = 50
) -> list[UUID]:
    """Queues again the completed interviews of the last days whose evaluation gave up. The
    interview's trail says so, and shows when it was last asked, so one isn't queued twice."""
    failed = (
        select(
            Evaluation.interview_id,
            func.count().label("failures"),
            func.max(func.coalesce(Evaluation.completed_at, Evaluation.updated_at)).label("last"),
        )
        .where(Evaluation.kind == "initial", Evaluation.status == "failed")
        .group_by(Evaluation.interview_id)
        .subquery()
    )
    open_runs = select(Evaluation.interview_id).where(
        Evaluation.kind == "initial", Evaluation.status.in_(("running", "ready"))
    )
    asked = (
        select(func.max(InterviewEvent.created_at))
        .where(InterviewEvent.interview_id == Interview.id, InterviewEvent.action == RETRY_EVENT)
        .correlate(Interview)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Interview, failed.c.failures, failed.c.last, asked)
        .join(failed, failed.c.interview_id == Interview.id)
        .where(
            Interview.status == "completed",
            Interview.completed_at > now - RETRY_FOR,
            Interview.id.not_in(open_runs),
            failed.c.last <= now - RETRY_FIRST,
        )
        .order_by(failed.c.last)
        .limit(limit)
        .with_for_update(of=Interview, skip_locked=True)
    )
    queued = []
    for interview, failures, last, last_asked in rows.all():
        if last_asked is not None and last_asked >= last:
            continue  # asked since it failed, and not handled yet
        if next_try_at(last, failures) > now:
            continue
        await request_evaluation(session, organization_id, interview.id)
        await record_event(
            session, interview, RETRY_EVENT, By.system(), from_status=interview.status
        )
        queued.append(interview.id)
    return queued


class UnfinishedEvaluations:
    """Asks again, every `interval` seconds, for the evaluations that gave up, in every
    organisation."""

    def __init__(self, db: Database, interval: float = 300) -> None:
        self._db, self._interval = db, interval

    async def run_once(self, now: datetime | None = None) -> int:
        queued = 0
        for organization_id in await organizations(self._db):
            try:
                async with self._db.tenant(organization_id) as session:
                    queued += len(
                        await retry_unfinished(session, organization_id, now or datetime.now(UTC))
                    )
            except Exception:
                log.exception("Evaluations of organisation %s weren't retried", organization_id)
        return queued

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                if queued := await self.run_once():
                    log.info("Asked again for %d unfinished evaluations", queued)
            except Exception:
                log.exception("Looking for unfinished evaluations failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)
