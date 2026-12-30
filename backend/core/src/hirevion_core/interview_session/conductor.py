"""The Conductor runs the interview's turns around the engine (SP-09; master plan §6.8
continuity). Whichever process takes a turn (the agent for speech, the API for submitted code, a
restarted agent after a crash), it goes the same way:

1. take the interview's turn lock in Valkey, so turns never interleave;
2. load the checkpoint (`interview_sessions.state`) in a short transaction;
3. analyse the answer and phrase any follow-up with no transaction open (the models are slow);
4. step the orchestrator;
5. save the new checkpoint with an optimistic `state_seq` check, and in the same transaction
   the question asked, the answer, the questions closed, both transcript segments, the
   interview's events and, when it ended, its completion;
6. after the commit, publish §91's events and refresh the hot copy in Valkey.

So every committed turn survives a crash, and an uncommitted one is simply asked again.

Silence, late transcripts and integrity (ADR-0109): the agent measures the quiet and `silence()`
decides what it calls for; words spoken before the open question was asked join the answer they
belong to; and while the model judges an answer, what else is known about the moment is looked up.

Interruptions follow the interview's resume policy: the candidate leaving the room pauses the
interview (`interrupted`, the clock paused); `start` again within the grace period and under
the interruption limit resumes it with a recap; the scheduler abandons it after the grace.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Gone, Invalid, NotFound, TooLarge
from hirevion_core.ai.types import LLMService
from hirevion_core.candidate_portal.notices import changed_since
from hirevion_core.coding import console
from hirevion_core.db.session import Database
from hirevion_core.engine import integrity, pace
from hirevion_core.engine.analysis import Analysed, AnswerAnalyzer
from hirevion_core.engine.breaker import Breaker
from hirevion_core.engine.context import ContextBuilder
from hirevion_core.engine.followups import FollowUpGenerator
from hirevion_core.engine.orchestrator import Control, EngineError, Orchestrator, Turn, build_state
from hirevion_core.engine.planner import merge_plan
from hirevion_core.engine.silence import SilenceSettings
from hirevion_core.engine.state import AskedQuestion, InterviewState
from hirevion_core.identity_check import rules as identity_rules
from hirevion_core.identity_check import service as identity_check
from hirevion_core.interview_session import realtime
from hirevion_core.interview_session.attempts import TAKEN
from hirevion_core.interview_session.briefing import (
    NOTICE_VERSION,
    duration_minutes,
    resume_policy,
    third_eye_mode,
    watches_third_eye,
)
from hirevion_core.interview_session.media import (
    MediaControl,
    MediaError,
    ParticipantToken,
    candidate_identity,
)
from hirevion_core.interview_session.preparation import latest_consent
from hirevion_core.interview_session.transcripts import segment
from hirevion_core.interviews import browser
from hirevion_core.interviews.lifecycle import By, record_event, transition
from hirevion_core.interviews.plan import ensure_plan, queue_plan, wants_top_up
from hirevion_core.models import (
    Application,
    CandidateAccount,
    CandidateQuestion,
    CodingSubmission,
    Consent,
    Interview,
    InterviewAnswer,
    InterviewQuestion,
    InterviewQuestionPlan,
    InterviewSession,
    ProctorEvent,
    SystemCheckResult,
    Transcript,
    WorkspaceSnapshot,
)
from hirevion_core.models.interview import ENDED_REASONS
from hirevion_core.observability import signals
from hirevion_core.recordings.tracks import expected_tracks, kind
from hirevion_core.screening.engine import record_stage

log = logging.getLogger(__name__)

LOCK_TTL_MS = 30_000
LOCK_WAIT_SECONDS = 10.0
AGENT_TTL_SECONDS = 8
AGENT_WAIT_SECONDS = 10.0
"""How long an interviewer that was sent may take to come before it is looked for."""
AGENT_AGAIN_SECONDS = 10.0
"""How often it is looked for after that. LiveKit shows that an agent accepted a job a second or
two later (more when the agent starts a new process), so not oftener: a second agent would come,
find the first one's key and leave after 12 seconds, taking a place meanwhile."""
WANTED_KEY = "hv:agents:wanted"
"""The interviews that were sent an interviewer, by when to see whether it came."""
HOT_TTL_SECONDS = 6 * 3600
WORKSPACE_MAX_BYTES = 256 * 1024
ANSWER_MAX = 20_000
TOKEN_SLACK = timedelta(minutes=15)
VOICE_STATES = ("listening", "thinking", "speaking", "waiting", "paused", "ended", "error")
STARTABLE = ("invited", "in_progress", "interrupted")
LEFT_EARLY = "left_early"
"""The end reason of an interview whose candidate didn't come back under the one-attempt
policy (C8-9): it is completed with what was answered, and evaluated."""
AROUND_SECONDS = 1.5
"""How long the look at what else is known about an answer may take: it runs beside the model's
judgement, and never makes the candidate wait for it."""
OTHERS_LIMIT = 50
SPOKEN_WORDS_PER_SECOND = 2.6
"""About how fast the interviewer speaks, to tell a long question from a long silence."""
_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) "
    "else return 0 end"
)


def _now() -> datetime:
    return datetime.now(UTC)


def lock_key(interview_id: UUID) -> str:
    return f"hv:lock:iv:{interview_id}"


def agent_key(interview_id: UUID) -> str:
    return f"hv:iv:{interview_id}:agent"


def vision_key(interview_id: UUID) -> str:
    """Held by the third eye's vision agent while it runs (C7-1)."""
    return f"hv:iv:{interview_id}:vision"


def hot_key(interview_id: UUID) -> str:
    return f"hv:iv:{interview_id}:hot"


@dataclass(frozen=True, slots=True)
class QuestionView:
    id: str
    index: int
    text: str
    type: str
    time_limit_seconds: int | None
    workspace: str
    languages: list[str]
    asked_at: datetime | None = None
    """For the agent: speech that began before this isn't about this question (ADR-0109)."""


@dataclass(frozen=True, slots=True)
class SessionView:
    """The contract's `state`."""

    status: str
    started_at: datetime | None
    deadline_at: datetime | None
    remaining_seconds: int
    third_eye: str
    workspace: str
    question: QuestionView | None
    voice: str
    stage: str
    message: str | None
    notice: dict[str, Any] | None
    silence_after: float | None = None
    """For the agent: after how many seconds of quiet to call `silence()`; None: not at all."""
    confirming: bool = False
    """For the agent: they were just asked whether they want to stop, so what they say next is no
    answer to thank them for."""
    waiting_until: datetime | None = None
    """The interview waits, its clock stopped, until then at most, while a person helps the
    candidate (ADR-0116)."""
    interviewer_away: bool = False
    """No interviewer has come yet, or the one before crashed: the clock stands still until one
    does (`agent_watch`)."""
    records: tuple[str, ...] = ()
    """What the desktop records: `screen`, `camera`, `mic` (ADR-0128)."""
    identity_stills: bool = False
    """The desktop sends three stills for the person who compares them (ADR-0162)."""


@dataclass(frozen=True, slots=True)
class StartResult:
    view: SessionView
    media: ParticipantToken | None
    resumed: bool


@dataclass(frozen=True, slots=True)
class TurnResult:
    view: SessionView
    say: str
    asked: QuestionView | None
    completed: str | None


@dataclass(frozen=True, slots=True)
class Speech:
    """When the candidate spoke, and how sure the recogniser was."""

    started_at: datetime | None = None
    ended_at: datetime | None = None
    confidence: float | None = None
    pace: float | None = None
    """How much the gaps between words vary (`integrity.pace_of`), when they were timed."""
    timed: bool = False
    """Whether `started_at` is when the speech truly began, from the recogniser's own times or
    the microphone's: only then can it tell which question the words are about."""
    unheard: bool = False
    """Said over the open question before the candidate had heard it: more of the answer before,
    and the question is asked again."""


def question_view(question: AskedQuestion | None) -> QuestionView | None:
    if question is None:
        return None
    return QuestionView(
        id=question.id,
        index=question.position,
        text=question.text,
        type=question.type or question.kind,
        time_limit_seconds=question.time_limit_seconds,
        workspace="code" if question.workspace == "code" else "none",
        languages=list(question.languages),
        asked_at=question.asked_at,
    )


def session_view(
    interview: Interview,
    row: InterviewSession | None,
    state: InterviewState | None,
    now: datetime,
    *,
    voice: str | None = None,
    message: str | None = None,
    notice: dict[str, Any] | None = None,
) -> SessionView:
    policy = interview.policy or {}
    question = state.current if state is not None else None
    ended = interview.status in ("completed", "evaluating", "evaluated", "abandoned")
    if state is not None and state.ended:
        ended = True
    if voice not in VOICE_STATES:
        voice = None
    helped = state.help if state is not None and not ended else None
    away = state is not None and state.agent_away and not ended
    paused = interview.status == "interrupted" or helped is not None or away
    return SessionView(
        status=interview.status,
        started_at=row.started_at if row is not None else None,
        deadline_at=state.clock.deadline_at if state is not None else None,
        remaining_seconds=state.clock.remaining(now) if state is not None else 0,
        third_eye=third_eye_mode(policy),
        workspace="code" if question is not None and question.workspace == "code" else "none",
        question=question_view(question),
        voice="ended" if ended else "paused" if paused else voice or "waiting",
        stage=state.stage if state is not None else "start",
        message=message,
        notice=notice,
        waiting_until=helped.until if helped is not None else None,
        interviewer_away=away,
        records=tuple(kind(track) for track in expected_tracks(policy)),
        identity_stills=identity_rules.mode_of(policy) != identity_rules.OFF,
    )


class Conductor:
    def __init__(
        self,
        db: Database,
        redis: Redis,
        *,
        llm: LLMService | None,
        media: MediaControl | None = None,
        origin: str = "api",
        clock: Callable[[], datetime] = _now,
        silence: SilenceSettings | None = None,
    ) -> None:
        self._db = db
        self._redis = redis
        self._media = media
        self._origin = origin
        self._clock = clock
        self._breaker = Breaker()
        self._analyzer = AnswerAnalyzer(llm, breaker=self._breaker)
        self._follow_ups = FollowUpGenerator(llm, breaker=self._breaker)
        self._engine = Orchestrator(silence)

    # Locks and the hot copy.

    @asynccontextmanager
    async def _turn(self, interview_id: UUID) -> AsyncIterator[None]:
        key, token = lock_key(interview_id), uuid.uuid4().hex
        deadline = asyncio.get_running_loop().time() + LOCK_WAIT_SECONDS
        while not await self._redis.set(key, token, nx=True, px=LOCK_TTL_MS):
            if asyncio.get_running_loop().time() > deadline:
                raise Conflict("turn-in-progress", "Another turn is still being handled")
            await asyncio.sleep(0.05)
        try:
            yield
        finally:
            await self._redis.eval(_RELEASE, 1, key, token)

    async def agent_alive(self, interview_id: UUID) -> bool:
        return bool(await self._redis.exists(agent_key(interview_id)))

    async def vision_alive(self, interview_id: UUID) -> bool:
        return bool(await self._redis.exists(vision_key(interview_id)))

    async def set_voice(self, interview_id: UUID, voice: str) -> None:
        if voice in VOICE_STATES:
            await self._redis.hset(hot_key(interview_id), mapping={"voice": voice})
            await self._redis.expire(hot_key(interview_id), HOT_TTL_SECONDS)

    async def _hot(self, interview_id: UUID) -> dict[str, Any]:
        raw: dict[Any, Any] = await self._redis.hgetall(hot_key(interview_id))
        return {
            (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
            for k, v in raw.items()
        }

    async def _remember(self, interview_id: UUID, turn: Turn | None, seq: int) -> None:
        mapping: dict[Any, Any] = {"seq": str(seq)}
        if turn is not None and turn.text:
            mapping["message"] = turn.text
        if turn is not None:
            mapping["notice"] = json.dumps(turn.notice) if turn.notice else ""
        await self._redis.hset(hot_key(interview_id), mapping=mapping)
        await self._redis.expire(hot_key(interview_id), HOT_TTL_SECONDS)

    # Loading and saving.

    async def _load(
        self, session: AsyncSession, interview_id: UUID, *, lock: bool = False
    ) -> tuple[Interview, InterviewSession | None]:
        statement = select(Interview).where(Interview.id == interview_id)
        if lock:
            statement = statement.with_for_update()
        interview = await session.scalar(statement)
        if interview is None:
            raise NotFound("interview-not-found", "No such interview")
        row = await session.get(InterviewSession, interview_id, with_for_update=lock)
        return interview, row

    async def _locked(
        self, session: AsyncSession, interview_id: UUID
    ) -> tuple[Interview, InterviewSession]:
        """The interview and its session row, locked, still in progress."""
        interview, row = await self._load(session, interview_id, lock=True)
        if row is None or interview.status != "in_progress":
            raise Conflict("interview-not-in-progress", f"The interview is {interview.status}")
        return interview, row

    async def _checkpoint(
        self, organization_id: UUID, interview_id: UUID
    ) -> tuple[Interview, InterviewSession, InterviewState]:
        async with self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id)
            if row is None:
                raise Conflict("interview-not-started", "The interview hasn't started")
            if interview.status != "in_progress":
                raise Conflict("interview-not-in-progress", f"The interview is {interview.status}")
            state = InterviewState.from_json(row.state)
            await self._merge_plan(session, interview, state)
            return interview, row, state

    async def _merge_plan(
        self, session: AsyncSession, interview: Interview, state: InterviewState
    ) -> None:
        """Brings a newer question plan (a late one, a top-up) into the pool (C8-10)."""
        plan = await session.get(InterviewQuestionPlan, interview.id)
        if plan is not None and plan.status == "ready" and plan.version > state.plan_version:
            merge_plan(state, plan.items, plan.version)

    async def _apply(
        self,
        session: AsyncSession,
        interview: Interview,
        row: InterviewSession,
        state: InterviewState,
        turn: Turn,
        now: datetime,
        *,
        by: By,
        expected_seq: int | None,
        candidate: tuple[str, str | None, Speech, Literal["voice", "text"]] | None = None,
    ) -> int:
        """Writes one turn: the checkpoint and its rows. Returns the new `state_seq`."""
        if wants_top_up(state, state.clock.remaining(now)):
            # Running low: more questions, never the same ones again (C8-10).
            state.top_ups += 1
            state.top_up_at_version = state.plan_version
            await queue_plan(session, interview, action="top_up")
        if candidate is not None and candidate[0].strip():
            text, question_id, speech, _mode = candidate
            session.add(
                segment(
                    state,
                    "candidate",
                    text,
                    start=speech.started_at or now,
                    end=speech.ended_at or now,
                    question_id=question_id,
                    confidence=speech.confidence,
                )
            )
        if turn.answer is not None and candidate is not None:
            answer = turn.answer
            session.add(
                InterviewAnswer(
                    organization_id=interview.organization_id,
                    interview_id=interview.id,
                    question_id=UUID(answer.question_id),
                    mode=candidate[3],
                    text=answer.text[:ANSWER_MAX],
                    started_at=candidate[2].started_at,
                    ended_at=candidate[2].ended_at or now,
                    late=answer.late,
                    analysis=answer.analysis,
                    quality=answer.quality,
                    flags=answer.flags,
                )
            )
        for asked_text in turn.candidate_questions:
            session.add(
                CandidateQuestion(
                    organization_id=interview.organization_id,
                    interview_id=interview.id,
                    text=asked_text,
                    asked_at=now,
                )
            )
        await close_questions(session, interview, state, turn, now)
        if turn.asked is not None:
            asked = turn.asked
            session.add(
                InterviewQuestion(
                    id=UUID(asked.id),
                    organization_id=interview.organization_id,
                    interview_id=interview.id,
                    position=asked.position,
                    parent_id=UUID(asked.parent_id) if asked.parent_id else None,
                    kind=asked.kind,
                    stage=asked.stage,
                    skill=asked.skill,
                    topic=asked.topic,
                    difficulty=asked.difficulty,
                    type=asked.type,
                    text=asked.text,
                    source=asked.source,
                    source_ref=asked.source_ref,
                    expected_concepts=asked.expected_concepts,
                    time_limit_seconds=asked.time_limit_seconds,
                    workspace=asked.workspace,
                    languages=asked.languages,
                    status="asked",
                    asked_at=asked.asked_at,
                )
            )
        if turn.text:
            spoken_for = (
                turn.asked.id if turn.asked else (state.current.id if state.current else None)
            )
            session.add(segment(state, "ai", turn.text, start=now, question_id=spoken_for))
        await session.flush()
        for action, details in turn.events:
            await record_event(
                session,
                interview,
                action,
                By("agent", self._origin),
                from_status=interview.status,
                details=details,
            )
        if turn.completed is not None and interview.status in ("in_progress", "interrupted"):
            await self._complete(session, interview, row, state, now, by, turn.completed)
        new_seq = (expected_seq or 0) + 1 if expected_seq is not None else row.state_seq
        if expected_seq is not None:
            result = await session.execute(
                update(InterviewSession)
                .where(
                    InterviewSession.interview_id == interview.id,
                    InterviewSession.state_seq == expected_seq,
                )
                .values(
                    state=state.to_json(),
                    state_seq=new_seq,
                    deadline_at=state.clock.deadline_at,
                    paused_seconds=state.clock.paused_seconds,
                    ended_at=row.ended_at,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                raise Conflict("state-conflict", "The interview moved on; try again")
        return new_seq

    async def _complete(
        self,
        session: AsyncSession,
        interview: Interview,
        row: InterviewSession,
        state: InterviewState,
        now: datetime,
        by: By,
        reason: str,
    ) -> None:
        await complete_interview(session, interview, row, now, by, reason)

    async def _publish(
        self,
        interview_id: UUID,
        state: InterviewState,
        turn: Turn,
        now: datetime,
        *,
        answered: tuple[str, str | None, Speech, str] | None = None,
    ) -> None:
        try:
            if answered is not None and turn.answer is not None:
                await realtime.publish(
                    self._redis,
                    interview_id,
                    "ANSWER_RECEIVED",
                    {
                        "question_id": turn.answer.question_id,
                        "mode": answered[3],
                        "text": answered[0][:2000],
                        "late": turn.answer.late,
                    },
                    at=now,
                )
            if turn.text:
                await realtime.publish(
                    self._redis,
                    interview_id,
                    "AI_SPEAKING",
                    {
                        "text": turn.text,
                        "question_id": turn.asked.id if turn.asked else None,
                        "origin": self._origin,
                    },
                    at=now,
                )
            view = question_view(turn.asked)
            if turn.asked is not None and view is not None:
                await realtime.publish(
                    self._redis,
                    interview_id,
                    "QUESTION_STARTED",
                    {
                        "question_id": view.id,
                        "index": view.index,
                        "kind": turn.asked.kind,
                        "stage": turn.asked.stage,
                        "skill": turn.asked.skill,
                        "text": view.text,
                        "time_limit_seconds": view.time_limit_seconds,
                        "workspace": view.workspace,
                    },
                    at=now,
                )
            if turn.completed is not None:
                await realtime.publish(
                    self._redis,
                    interview_id,
                    "INTERVIEW_COMPLETED",
                    {"reason": turn.completed, "stage": state.stage},
                    at=now,
                )
        except Exception:
            # The turn is committed; a missed live event is only a dashboard's loss.
            log.exception("Couldn't publish the live events of interview %s", interview_id)

    async def _result(
        self,
        interview: Interview,
        row: InterviewSession,
        state: InterviewState,
        turn: Turn,
        now: datetime,
        seq: int,
    ) -> TurnResult:
        await self._remember(interview.id, turn, seq)
        hot = await self._hot(interview.id)
        view = session_view(
            interview,
            row,
            state,
            now,
            voice=hot.get("voice"),
            message=turn.text or None,
            notice=turn.notice,
        )
        view = self._for_the_agent(view, state)
        return TurnResult(view, turn.text, question_view(turn.asked), turn.completed)

    def _for_the_agent(self, view: SessionView, state: InterviewState) -> SessionView:
        return replace(
            view,
            silence_after=self._engine.silence_after(state),
            confirming=state.stopping is not None,
        )

    # The contract.

    async def start(
        self,
        organization_id: UUID,
        interview_id: UUID,
        *,
        account_id: UUID,
        system_check_id: UUID | None,
        consent_id: UUID | None,
        token_expires_at: datetime,
        by: By,
        device_jkt: str | None = None,
        client: str = "app",
    ) -> StartResult:
        """Starts the interview, or resumes it. A resume may leave out the check and consent
        (they were given at the first start), so a reconnect fits its window; `device_jkt` is the
        session token's DPoP key, which a `same_device` policy holds the interview to (C8-9).
        `client` is the token's: a browser begins only an interview that allows it (ADR-0164)."""
        now = self._clock()
        if self._media is not None:
            # The room first: with the media server down nothing is committed, so the interview
            # hasn't started and its clock hasn't run.
            try:
                await self._media.ensure_room(interview_id, organization_id)
            except MediaError as error:
                raise MediaUnavailable() from error
        async with self._turn(interview_id):
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._load(session, interview_id, lock=True)
                self._check_startable(interview, row, now, device_jkt)
                browser.require_allowed(interview.policy, client)
                first = interview.status == "invited"
                if first or system_check_id is not None or consent_id is not None:
                    await self._check_ready(session, interview, system_check_id, consent_id)
                if first:
                    await identity_check.require_done(session, interview)
                if third_eye_mode(interview.policy) == "required" and not await third_eye_paired(
                    session, interview
                ):
                    raise Conflict("third-eye-required", "Pair your phone as the third camera")
                account = await session.get_one(CandidateAccount, account_id)
                resumed = not first
                if first:
                    if system_check_id is None or consent_id is None:  # `_check_ready` refused it
                        raise Conflict("checks-incomplete", "Complete the system check first")
                    row, state = await self._first_start(
                        session, interview, by, now, system_check_id, consent_id, device_jkt, client
                    )
                    seq = row.state_seq
                else:
                    if row is None:
                        raise Conflict("interview-not-open", "The interview can't be resumed")
                    state = InterviewState.from_json(row.state)
                    policy = resume_policy(interview.policy)
                    if interview.status == "interrupted":
                        await self._resume(session, interview, row, state, now, by)
                    else:
                        # Still running: a repeated start (its answer was lost) is answered again.
                        # A real drop is counted when LiveKit reports it (`interrupt`); until then
                        # a second app is refused while the first is still in the room.
                        if policy.same_device and await self._present(interview):
                            raise Conflict(
                                "interview-in-use", "The interview is open in another window"
                            )
                        row.reconnects += 1
                    row.connected_at = now
                    if browser.is_browser(client) and not browser.is_browser(row.client):
                        # Begun in the app, gone on with in a browser (no `same_device` rule).
                        row.client = client
                        row.not_checked = await self._not_checked(session, row.system_check_id)
                    seq = await self._apply(
                        session,
                        interview,
                        row,
                        state,
                        Turn(),
                        now,
                        by=by,
                        expected_seq=row.state_seq,
                    )
                name = account.name
            await self._remember(interview.id, None, seq)
        token = await self._connect(interview, state, name, token_expires_at)
        hot = await self._hot(interview.id)
        view = session_view(
            interview,
            row,
            state,
            now,
            voice=hot.get("voice"),
            message=hot.get("message") or None,
        )
        if resumed:  # committed: the desktop rejoined (PRD section 96, the crash rate)
            signals().interview_resumed()
        return StartResult(view, token, resumed)

    def _check_startable(
        self,
        interview: Interview,
        row: InterviewSession | None,
        now: datetime,
        device_jkt: str | None = None,
    ) -> None:
        if interview.status not in STARTABLE:
            if interview.status == "expired":
                raise Gone("interview-expired", "The interview's window has closed")
            if interview.status in TAKEN:
                raise Conflict("interview-already-taken", "This interview has already been taken")
            raise Conflict("interview-not-open", f"The interview is {interview.status}")
        if interview.status == "invited":
            if interview.awaits_time:
                raise Conflict("time-not-chosen", "Choose a time for the interview first")
            if now < interview.starts_at:
                raise Conflict("interview-not-open", "The interview's window hasn't opened yet")
            if now >= interview.expires_at:
                raise Gone("interview-expired", "The interview's window has closed")
            return
        if row is None:
            raise Conflict("interview-not-open", "The interview can't be resumed")
        policy = resume_policy(interview.policy)
        if policy.same_device and row.device_jkt and device_jkt != row.device_jkt:
            raise Conflict("interview-other-device", "This interview was started on another device")
        if interview.status == "interrupted":
            grace = timedelta(seconds=policy.grace_seconds)
            interrupted = interview.interrupted_at or now
            if row.interruptions > policy.max_interruptions or now - interrupted > grace:
                raise Conflict("resume-limit-reached", "The interview can no longer be resumed")

    async def _check_ready(
        self,
        session: AsyncSession,
        interview: Interview,
        system_check_id: UUID | None,
        consent_id: UUID | None,
    ) -> None:
        check = await session.get(SystemCheckResult, system_check_id) if system_check_id else None
        if check is None or check.interview_id != interview.id or not check.passed:
            raise Conflict("checks-incomplete", "Complete the system check first")
        consent = await session.get(Consent, consent_id) if consent_id else None
        if (
            consent is None
            or consent.interview_id != interview.id
            or not consent.complete
            or consent.notice_version != NOTICE_VERSION
            or changed_since(consent.policies)
        ):
            raise Conflict("consents-missing", "Agree to the required items first")
        latest = await latest_consent(session, interview.id)
        if latest is not None and latest.id != consent.id:
            # Answered again, or taken back in the portal, since the app asked.
            raise Conflict("consents-missing", "Agree to the required items first")

    async def _present(self, interview: Interview) -> bool:
        """Whether the candidate is in the interview's room now (a second app while the first is
        still in it). An unreachable media server counts as not present."""
        if self._media is None:
            return False
        try:
            return await self._media.candidate_present(
                interview.id, candidate_identity(interview.candidate_id)
            )
        except MediaError:
            return False

    async def _first_start(
        self,
        session: AsyncSession,
        interview: Interview,
        by: By,
        now: datetime,
        system_check_id: UUID,
        consent_id: UUID,
        device_jkt: str | None = None,
        client: str = "app",
    ) -> tuple[InterviewSession, InterviewState]:
        context = await ContextBuilder().build(session, interview)
        if not context.plan:
            await ensure_plan(session, interview)  # it merges into the pool when it lands
        deadline = now + timedelta(minutes=duration_minutes(interview))
        state = build_state(context, now=now, deadline=deadline)
        await transition(session, interview, "in_progress", "started", by, now=now)
        row = InterviewSession(
            organization_id=interview.organization_id,
            interview_id=interview.id,
            mode="voice",
            room=f"iv-{interview.id}",
            state={},
            state_seq=0,
            started_at=now,
            deadline_at=deadline,
            system_check_id=system_check_id,
            consent_id=consent_id,
            connected_at=now,
            device_jkt=device_jkt,
            client=client,
            not_checked=await self._not_checked(session, system_check_id)
            if browser.is_browser(client)
            else [],
        )
        session.add(row)
        await session.flush()
        # The agent greets and asks the first question once it's in the room (`begin`).
        row.state_seq = await self._apply(
            session, interview, row, state, Turn(), now, by=by, expected_seq=0
        )
        return row, state

    @staticmethod
    async def _not_checked(session: AsyncSession, system_check_id: UUID | None) -> list[str]:
        """What a browser couldn't look at (ADR-0164), by the check this start rests on."""
        check = await session.get(SystemCheckResult, system_check_id) if system_check_id else None
        return browser.not_checked(check.results if check is not None else [])

    async def _resume(
        self,
        session: AsyncSession,
        interview: Interview,
        row: InterviewSession,
        state: InterviewState,
        now: datetime,
        by: By,
    ) -> None:
        """Back in progress; the agent, still in the room or sent again, gives the recap."""
        paused = state.clock.resume(now, extend=resume_policy(interview.policy).pause_timer)
        await transition(
            session,
            interview,
            "in_progress",
            "resumed",
            by,
            details={"paused_seconds": paused, "interruptions": row.interruptions},
            now=now,
        )
        interview.interrupted_at = None

    async def _connect(
        self, interview: Interview, state: InterviewState, name: str, token_expires_at: datetime
    ) -> ParticipantToken | None:
        """The candidate's token and the agent (when none is alive); `start` made the room before
        committing."""
        if self._media is None:
            return None
        expires = min(token_expires_at, state.clock.deadline_at + TOKEN_SLACK)
        try:
            token = self._media.participant_token(
                interview.id, interview.candidate_id, name, expires
            )
            if not await self.agent_alive(interview.id):
                await self._expect_agent(interview.organization_id, interview.id)
                dispatch = await self._media.dispatch_agent(interview.id, interview.organization_id)
                async with self._db.tenant(interview.organization_id) as session:
                    await session.execute(
                        update(InterviewSession)
                        .where(InterviewSession.interview_id == interview.id)
                        .values(agent_dispatch_id=dispatch)
                    )
        except MediaError as error:
            raise MediaUnavailable() from error
        if watches_third_eye(interview.policy or {}) and not await self.vision_alive(interview.id):
            # The phone's picture is watched by the server (C7-1); the interview goes on without it.
            try:
                await self._media.dispatch_vision(interview.id, interview.organization_id)
            except MediaError:
                log.exception("Couldn't send the vision agent to interview %s", interview.id)
        return token

    async def load_state(self, organization_id: UUID, interview_id: UUID) -> InterviewState | None:
        """The checkpoint as it stands (the agent primes speech recognition from it)."""
        async with self._db.tenant(organization_id) as session:
            row = await session.get(InterviewSession, interview_id)
            return InterviewState.from_json(row.state) if row is not None and row.state else None

    async def session_state(self, organization_id: UUID, interview_id: UUID) -> SessionView:
        now = self._clock()
        async with self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id)
            state = InterviewState.from_json(row.state) if row is not None and row.state else None
        hot = await self._hot(interview_id)
        notice = json.loads(hot["notice"]) if hot.get("notice") else None
        view = session_view(
            interview,
            row,
            state,
            now,
            voice=hot.get("voice"),
            message=hot.get("message") or None,
            notice=notice,
        )
        return view if state is None else self._for_the_agent(view, state)

    async def begin(self, organization_id: UUID, interview_id: UUID, *, by: By) -> TurnResult:
        """The greeting and first question, once the agent is in the room; a restarted agent that
        finds the interview under way gets the recovery recap instead."""
        now = self._clock()
        async with self._turn(interview_id):
            interview, row, state = await self._checkpoint(organization_id, interview_id)
            expected = row.state_seq
            self._agent_came(state, now)
            if state.stage == "start":
                turn = self._engine.begin(state, now)
            else:
                turn = self._engine.resume(state, now, recovered=True)
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._locked(session, interview_id)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=expected
                )
            result = await self._result(interview, row, state, turn, now, seq)
        await self._publish(interview_id, state, turn, now)
        return result

    async def recap(self, organization_id: UUID, interview_id: UUID, *, by: By) -> TurnResult:
        """What the agent says when the candidate comes back after an interruption."""
        now = self._clock()
        async with self._turn(interview_id):
            interview, row, state = await self._checkpoint(organization_id, interview_id)
            expected = row.state_seq
            turn = self._engine.resume(state, now)
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._locked(session, interview_id)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=expected
                )
            result = await self._result(interview, row, state, turn, now, seq)
        await self._publish(interview_id, state, turn, now)
        return result

    async def answer(
        self,
        organization_id: UUID,
        interview_id: UUID,
        question_id: UUID | None,
        text: str,
        *,
        by: By,
        speech: Speech | None = None,
        acknowledged: bool = False,
    ) -> TurnResult:
        """One spoken answer to the open question (`question_id`, when given, must be it). While a
        coding question is open it is the candidate thinking aloud (ADR-0104).
        `acknowledged`: the agent already played an acknowledgement. Words that began before the
        open question was asked, or were said over it before it was heard, are the end of an
        earlier answer, and join it (ADR-0109)."""
        if len(text) > ANSWER_MAX:
            raise Invalid("answer-too-long", "The answer is too long", field="text")
        speech = speech or Speech()
        changed: str | None = None
        async with self._turn(interview_id):
            for attempt in (1, 2):
                interview, row, state = await self._checkpoint(organization_id, interview_id)
                question = state.current
                if question is None or (
                    question_id is not None and question.id != str(question_id)
                ):
                    raise Conflict(
                        "question-not-current", "That question isn't the one being asked"
                    )
                started = speech.started_at or question.asked_at
                spoken_at = speech.started_at if speech.timed else None
                expected = row.state_seq
                heard_at = now = self._clock()
                if (
                    state.help is not None
                    and self._engine.heard_while_helped(state, text, spoken_at, now) == "aside"
                ):
                    # They are talking to whoever helps them: not ours to keep (ADR-0116).
                    return await self._result(interview, row, state, Turn(), now, expected)
                timing = replace(speech, started_at=started, ended_at=speech.ended_at or heard_at)
                analysed: Analysed | None = None
                signs: integrity.Integrity | None = None
                began = perf_counter()
                thought = 0.0
                if self._engine.needs_analysis(state, text, spoken_at, unheard=speech.unheard):
                    analysed, around = await asyncio.gather(
                        self._analyzer.analyze(
                            interview.organization_id,
                            interview.id,
                            question,
                            text,
                            state.language,
                        ),
                        self._around(interview, question),
                    )
                    thought = perf_counter() - began
                    signals().voice("analysis", thought)
                    signs = integrity.look(
                        text,
                        earlier=state.answer_prints,
                        delivery=_delivery(question, speech),
                        around=around,
                    )
                plan = self._engine.follow_up_plan(state, analysed, now, text)
                phrased = (
                    await self._follow_ups.phrase(
                        interview.organization_id,
                        interview.id,
                        question,
                        text,
                        plan,
                        within=pace.follow_up_seconds(thought),
                        language=state.language,
                    )
                    if plan is not None
                    else None
                )
                if plan is not None and plan.ask_model:
                    signals().voice("follow_up", perf_counter() - began - thought)
                # The next question is asked now, not when this answer ended: the time the model
                # took isn't the candidate's.
                now = self._clock()
                try:
                    turn = self._engine.answer(
                        state,
                        text,
                        now,
                        analysed=analysed,
                        follow_up_text=phrased,
                        acknowledged=acknowledged,
                        heard_at=heard_at,
                        spoken_at=spoken_at,
                        unheard=speech.unheard,
                        signs=signs,
                    )
                except EngineError as error:
                    raise Conflict(error.code, str(error)) from error
                changed = self._breaker.change() or changed
                if changed is not None:
                    turn.events.append((f"ai.{changed}", {"used_by": "live_analysis"}))
                about = turn.said_about or question.id
                began = perf_counter()
                try:
                    async with self._db.tenant(organization_id) as session:
                        interview, row = await self._locked(session, interview_id)
                        seq = await self._apply(
                            session,
                            interview,
                            row,
                            state,
                            turn,
                            now,
                            by=by,
                            expected_seq=expected,
                            candidate=(text, about, timing, "voice"),
                        )
                except Conflict as error:
                    if error.code == "state-conflict" and attempt == 1:
                        continue
                    raise
                result = await self._result(interview, row, state, turn, now, seq)
                signals().voice("saving", perf_counter() - began)
                done = (state, turn, now, (text, about, timing, "voice"))
                break
            else:
                raise Conflict("state-conflict", "The interview moved on; try again")
        state, turn, now, answered = done
        await self._publish(interview_id, state, turn, now, answered=answered)
        return result

    async def _around(
        self, interview: Interview, question: AskedQuestion
    ) -> integrity.Around | None:
        """What else is known about the moment of an answer (product audit Q66): the window left
        or text pasted since the question was asked, and what others who applied to the job said
        to the same question. A signal for a person, so a slow or failed look is no loss."""

        async def look() -> integrity.Around:
            async with self._db.tenant(interview.organization_id) as session:
                events = await session.execute(
                    select(ProctorEvent.event, ProctorEvent.started_at)
                    .where(
                        ProctorEvent.interview_id == interview.id,
                        ProctorEvent.started_at >= question.asked_at,
                    )
                    .order_by(ProctorEvent.started_at)
                    .limit(OTHERS_LIMIT)
                )
                job = (
                    select(Application.job_id)
                    .where(Application.id == interview.application_id)
                    .scalar_subquery()
                )
                others = await session.scalars(
                    select(InterviewAnswer.text)
                    .join(InterviewQuestion, InterviewQuestion.id == InterviewAnswer.question_id)
                    .join(Interview, Interview.id == InterviewAnswer.interview_id)
                    .join(Application, Application.id == Interview.application_id)
                    .where(
                        Application.job_id == job,
                        InterviewAnswer.interview_id != interview.id,
                        InterviewQuestion.text == question.text,
                    )
                    .order_by(InterviewAnswer.id.desc())
                    .limit(OTHERS_LIMIT)
                )
                return integrity.Around(
                    events=[(kind, at) for kind, at in events.all()], others=list(others)
                )

        try:
            return await asyncio.wait_for(look(), AROUND_SECONDS)
        except Exception:
            log.warning("Couldn't look around an answer of interview %s", interview.id)
            return None

    async def silence(
        self,
        organization_id: UUID,
        interview_id: UUID,
        question_id: UUID,
        quiet: float,
        *,
        by: By,
    ) -> TurnResult | None:
        """What `quiet` seconds without a word call for (ADR-0109): the agent asks when the last
        turn's `silence_after` has passed. None when nothing does, or when the question has been
        answered meanwhile."""
        now = self._clock()
        async with self._turn(interview_id):
            interview, row, state = await self._checkpoint(organization_id, interview_id)
            expected = row.state_seq
            if state.current is None or state.current.id != str(question_id):
                return None
            turn = self._engine.silence(state, quiet, now)
            if not turn.say and turn.completed is None:
                return None
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._locked(session, interview_id)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=expected
                )
            result = await self._result(interview, row, state, turn, now, seq)
        await self._publish(interview_id, state, turn, now)
        return result

    async def control(
        self,
        organization_id: UUID,
        interview_id: UUID,
        action: Control,
        *,
        by: By,
        lost: float = 0.0,
    ) -> TurnResult:
        """`repeat`, `need_a_moment` or one of the agent's own (`Control`): spoken, transcribed,
        nothing else changes. `lost`: seconds without a connection."""
        now = self._clock()
        async with self._turn(interview_id):
            interview, row, state = await self._checkpoint(organization_id, interview_id)
            expected = row.state_seq
            try:
                turn = self._engine.control(state, action, now, lost=lost)
            except EngineError as error:
                raise Conflict(error.code, str(error)) from error
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._locked(session, interview_id)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=expected
                )
            result = await self._result(interview, row, state, turn, now, seq)
        await self._publish(interview_id, state, turn, now)
        return result

    async def tick(self, organization_id: UUID, interview_id: UUID, *, by: By) -> TurnResult | None:
        """Acts on the clock when it's due (time up, a question over its limit); else None."""
        now = self._clock()
        async with self._turn(interview_id):
            interview, row, state = await self._checkpoint(organization_id, interview_id)
            expected = row.state_seq
            if not self._engine.due(state, now):
                return None
            turn = self._engine.tick(state, now)
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._locked(session, interview_id)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=expected
                )
            result = await self._result(interview, row, state, turn, now, seq)
        await self._publish(interview_id, state, turn, now)
        return result

    async def complete(
        self, organization_id: UUID, interview_id: UUID, reason: str, *, by: By
    ) -> str:
        """Ends the interview (`finished` or `candidate_ended`); a no-op once it has ended."""
        now = self._clock()
        async with self._turn(interview_id):
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._load(session, interview_id, lock=True)
                if interview.status in ("completed", "evaluating", "evaluated"):
                    return interview.status
                if interview.status not in ("in_progress", "interrupted") or row is None:
                    raise Conflict(
                        "interview-not-in-progress", f"The interview is {interview.status}"
                    )
                state = InterviewState.from_json(row.state)
                state.agent_away = False
                if state.help is None:
                    state.clock.resume(now, extend=False)
                turn = self._engine.finish(state, now, reason)
                seq = await self._apply(
                    session, interview, row, state, turn, now, by=by, expected_seq=row.state_seq
                )
                status = interview.status
            await self._remember(interview_id, turn, seq)
        await self._publish(interview_id, state, turn, now)
        return status

    async def interrupt(
        self,
        organization_id: UUID,
        interview_id: UUID,
        *,
        reason: str,
        by: By,
        observed_at: datetime | None = None,
    ) -> bool:
        """The candidate dropped out: pause the interview under its resume policy. False when
        there was nothing to interrupt, or when the departure (`observed_at`) is older than the
        candidate's latest start or reconnect."""
        now = self._clock()
        async with self._turn(interview_id):
            async with self._db.tenant(organization_id) as session:
                interview, row = await self._load(session, interview_id, lock=True)
                if interview.status != "in_progress" or row is None:
                    return False
                # LiveKit stamps events to the second: only a departure from an earlier second
                # than the latest connection is stale (the presence check covers the rest).
                if (
                    observed_at is not None
                    and row.connected_at is not None
                    and observed_at < row.connected_at.replace(microsecond=0)
                ):
                    return False
                state = InterviewState.from_json(row.state)
                if state.ended:
                    return False
                policy = resume_policy(interview.policy)
                # The wait for help ends with the connection; what follows is the resume policy's.
                left = self._engine.stop_waiting(state, now)
                self._agent_came(state, now)  # it is looked for again when they are back
                if policy.pause_timer:
                    state.clock.pause(now)
                row.interruptions += 1
                ended: Turn | None = None
                if policy.same_device and row.interruptions > policy.max_interruptions:
                    # A second drop under the one-attempt policy ends the interview (C8-9); the
                    # drop itself stays in the history.
                    await record_event(
                        session,
                        interview,
                        "interrupted",
                        by,
                        from_status=interview.status,
                        reason=reason,
                        details={"interruptions": row.interruptions},
                    )
                    ended = self._engine.finish(state, now, LEFT_EARLY)
                    ended.events = [*left.events, *ended.events]
                    seq = await self._apply(
                        session,
                        interview,
                        row,
                        state,
                        ended,
                        now,
                        by=by,
                        expected_seq=row.state_seq,
                    )
                else:
                    interview.interrupted_at = now
                    await transition(
                        session,
                        interview,
                        "interrupted",
                        "interrupted",
                        by,
                        reason=reason,
                        details={"interruptions": row.interruptions},
                        now=now,
                    )
                    seq = await self._apply(
                        session,
                        interview,
                        row,
                        state,
                        left,
                        now,
                        by=by,
                        expected_seq=row.state_seq,
                    )
            await self._remember(interview_id, ended, seq)
            if ended is None:
                await self.set_voice(interview_id, "paused")
        if ended is not None:
            await self._publish(interview_id, state, ended, now)
        return True

    # While a person helps the candidate (ADR-0116).

    async def wait_for_help(self, organization_id: UUID, interview_id: UUID, *, by: By) -> bool:
        """Stops the clock because the candidate asked a person for help; the agent says so at
        its next tick. False when the interview isn't running, or has waited as long as it may."""
        return await self._help_step(organization_id, interview_id, by, self._engine.wait_for_help)

    async def carry_on(self, organization_id: UUID, interview_id: UUID, *, by: By) -> bool:
        """The candidate is ready again. False when nothing was waiting."""
        return await self._help_step(
            organization_id,
            interview_id,
            by,
            lambda state, now: self._engine.carry_on(state, now) if state.help else None,
        )

    async def wait_longer(self, organization_id: UUID, interview_id: UUID, *, by: By) -> int:
        """The person who helps gives more time; the seconds added (0: none can be)."""
        added = 0

        def step(state: InterviewState, now: datetime) -> Turn | None:
            nonlocal added
            turn, added = self._engine.wait_longer(state, now)
            return turn if added else None

        return added if await self._help_step(organization_id, interview_id, by, step) else 0

    async def _help_step(
        self,
        organization_id: UUID,
        interview_id: UUID,
        by: By,
        step: Callable[[InterviewState, datetime], Turn | None],
    ) -> bool:
        now = self._clock()
        async with self._turn(interview_id), self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id, lock=True)
            if row is None or interview.status != "in_progress" or not row.state:
                return False
            state = InterviewState.from_json(row.state)
            turn = step(state, now)
            if turn is None:
                return False
            await self._apply(
                session, interview, row, state, turn, now, by=by, expected_seq=row.state_seq
            )
        return True

    async def redispatch_vision(self, organization_id: UUID, interview_id: UUID) -> bool:
        """Sends another vision agent when the last one left an interview that's still running
        with a third eye (C7-1). The new one waits for the old one's key to lapse. False when
        there was nothing to do."""
        if self._media is None:
            return False
        async with self._db.tenant(organization_id) as session:
            interview = await session.get(Interview, interview_id)
            if interview is None or interview.status not in ("in_progress", "interrupted"):
                return False
            if not watches_third_eye(interview.policy or {}):
                return False
        if await self.vision_alive(interview_id):
            return False
        try:
            await self._media.dispatch_vision(interview_id, organization_id)
        except MediaError:
            log.exception("Couldn't send another vision agent to interview %s", interview_id)
            return False
        return True

    async def redispatch(self, organization_id: UUID, interview_id: UUID) -> bool:
        """Sends another agent when the last one left an interview that's still running (it
        crashed); the new one waits for the agent lock and resumes from the
        checkpoint. False when there was nothing to do."""
        if self._media is None:
            return False
        async with self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id)
            if interview.status != "in_progress" or row is None or not row.state:
                return False
            state = InterviewState.from_json(row.state)
            if state.ended:
                return False
        await self._expect_agent(organization_id, interview_id)
        try:
            dispatch = await self._media.dispatch_agent(interview_id, organization_id)
        except MediaError:
            log.exception("Couldn't send another agent to interview %s", interview_id)
            return False
        async with self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id, lock=True)
            if row is not None:
                row.agent_dispatch_id = dispatch
            await record_event(
                session,
                interview,
                "agent.redispatched",
                By.system(),
                from_status=interview.status,
                details={"dispatch_id": dispatch},
            )
        return True

    # Interviews whose interviewer hasn't come (`agent_watch`).

    async def _expect_agent(
        self, organization_id: UUID, interview_id: UUID, after: float = AGENT_WAIT_SECONDS
    ) -> None:
        due = self._clock().timestamp() + after
        await self._redis.zadd(WANTED_KEY, {f"{organization_id}:{interview_id}": due})

    async def interviewers_wanted(self, limit: int = 200) -> list[tuple[UUID, UUID]]:
        """The interviews to look at now, taken out so that no other worker looks as well."""
        now = self._clock().timestamp()
        names = await self._redis.zrangebyscore(WANTED_KEY, "-inf", now, start=0, num=limit)
        taken: list[tuple[UUID, UUID]] = []
        for found in names:
            name = found.decode() if isinstance(found, bytes) else str(found)
            if await self._redis.zrem(WANTED_KEY, name):
                organization, _, interview = name.partition(":")
                taken.append((UUID(organization), UUID(interview)))
        return taken

    @staticmethod
    def _agent_came(state: InterviewState, now: datetime) -> None:
        """Gives back the time the interview had no interviewer. A wait for help keeps its own
        pause."""
        if not state.agent_away:
            return
        state.agent_away = False
        if state.help is None:
            state.clock.resume(now, extend=True)

    async def look_for_agent(self, organization_id: UUID, interview_id: UUID) -> bool:
        """Sends the interviewer again when none has come: LiveKit gives a dispatch to nobody
        when every agent is full, and never looks at it again. The clock stands still until one
        comes. False when there was nobody to look for."""
        if self._media is None or await self.agent_alive(interview_id):
            return False
        now = self._clock()
        async with self._turn(interview_id), self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id, lock=True)
            if interview.status != "in_progress" or row is None or not row.state:
                return False
            state = InterviewState.from_json(row.state)
            if state.ended or await self.agent_alive(interview_id):
                return False
            # Before sending, so that a media server that can't be reached is tried again.
            await self._expect_agent(organization_id, interview_id, AGENT_AGAIN_SECONDS)
            if not state.agent_away or state.clock.paused_since is None:
                first = not state.agent_away
                unseen = AGENT_WAIT_SECONDS if first else AGENT_AGAIN_SECONDS
                state.agent_away = True
                state.clock.pause(max(state.clock.started_at, now - timedelta(seconds=unseen)))
                await self._apply(
                    session,
                    interview,
                    row,
                    state,
                    Turn(),
                    now,
                    by=By.system(),
                    expected_seq=row.state_seq,
                )
                if first:
                    await record_event(
                        session,
                        interview,
                        "agent.awaited",
                        By.system(),
                        from_status=interview.status,
                    )
        try:
            dispatch = await self._media.dispatch_again(interview_id, organization_id)
        except MediaError:
            log.exception("Couldn't send another interviewer to interview %s", interview_id)
            return True
        if dispatch is not None:
            log.warning("No interviewer came to interview %s: sent again", interview_id)
        return True

    async def candidate_speaking(self, interview_id: UUID, speaking: bool) -> None:
        """§91's CANDIDATE_SPEAKING, from the agent's voice activity."""
        try:
            await realtime.publish(
                self._redis, interview_id, "CANDIDATE_SPEAKING", {"speaking": speaking}
            )
        except Exception:
            log.exception("Couldn't publish CANDIDATE_SPEAKING for interview %s", interview_id)

    async def workspace(
        self,
        organization_id: UUID,
        interview_id: UUID,
        question_id: UUID,
        *,
        language: str | None,
        content: str,
    ) -> WorkspaceSnapshot:
        size = len(content.encode("utf-8"))
        if size > WORKSPACE_MAX_BYTES:
            raise TooLarge("workspace-too-large", "The workspace is over 256 KB")
        async with self._db.tenant(organization_id) as session:
            interview, _ = await self._load(session, interview_id)
            if interview.status not in ("in_progress", "interrupted"):
                raise Conflict("interview-not-in-progress", f"The interview is {interview.status}")
            question = await session.get(InterviewQuestion, question_id)
            if question is None or question.interview_id != interview_id:
                raise NotFound("question-not-found", "No such question in this interview")
            snapshot = WorkspaceSnapshot(
                organization_id=organization_id,
                interview_id=interview_id,
                question_id=question_id,
                kind="code",
                language=(language or "").lower()[:20] or None,
                content=content,
                size=size,
            )
            session.add(snapshot)
            await session.flush()
            return snapshot

    async def submit_code(
        self,
        organization_id: UUID,
        interview_id: UUID,
        question_id: UUID,
        *,
        language: str,
        code: str,
        by: By,
    ) -> tuple[TurnResult, CodingSubmission]:
        """The candidate's Submit in the coding console (SP-16): the code is stored as the
        question's final code and the interview moves on in the same turn. Tests run it afterwards,
        with the evaluation (ADR-0141)."""
        if len(code.encode("utf-8")) > console.CODE_MAX_BYTES:
            raise TooLarge("code-too-large", "The code is over 256 KB")
        async with self._turn(interview_id):
            for attempt in (1, 2):
                interview, row, state = await self._checkpoint(organization_id, interview_id)
                question = state.current
                if question is None or question.id != str(question_id):
                    raise Conflict(
                        "question-not-current", "That question isn't the one being asked"
                    )
                if question.kind != "coding":
                    raise Conflict("not-a-coding-question", "The open question isn't coding")
                offered = console.offered_languages(question.languages)
                if language not in offered:
                    raise Invalid(
                        "language-not-offered",
                        f"Choose one of {', '.join(offered)}",
                        field="language",
                    )
                expected = row.state_seq
                now = self._clock()
                try:
                    turn = self._engine.submit_code(state, now, language=language, chars=len(code))
                except EngineError as error:
                    raise Conflict(error.code, str(error)) from error
                timing = Speech(question.asked_at, now)
                try:
                    async with self._db.tenant(organization_id) as session:
                        interview, row = await self._locked(session, interview_id)
                        saved = console.submission(
                            interview,
                            question_id,
                            language=language,
                            code=code,
                            source="submitted",
                        )
                        session.add(saved)
                        seq = await self._apply(
                            session,
                            interview,
                            row,
                            state,
                            turn,
                            now,
                            by=by,
                            expected_seq=expected,
                            candidate=("", question.id, timing, "text"),
                        )
                except Conflict as error:
                    if error.code == "state-conflict" and attempt == 1:
                        continue
                    raise
                if await self.agent_alive(interview_id):
                    # The interviewer answers this aloud in a moment. Told that it's their turn
                    # until then, the candidate would talk over the next question.
                    await self.set_voice(interview_id, "thinking")
                result = await self._result(interview, row, state, turn, now, seq)
                break
            else:
                raise Conflict("state-conflict", "The interview moved on; try again")
        summary = turn.answer.text if turn.answer is not None else ""
        await self._publish(
            interview_id, state, turn, now, answered=(summary, question.id, timing, "text")
        )
        try:
            await realtime.publish(
                self._redis,
                interview_id,
                "CODE_SUBMITTED",
                {
                    "question_id": question.id,
                    "submission_id": str(saved.id),
                    "language": language,
                    "chars": len(code),
                    "source": "submitted",
                },
                at=now,
            )
        except Exception:
            log.exception("Couldn't publish CODE_SUBMITTED for interview %s", interview_id)
        return result, saved

    async def note_proctor_event(
        self, organization_id: UUID, interview_id: UUID, kind: str, severity: str
    ) -> None:
        """SP-14's hook into §34's proctor summary; a CRITICAL event can make the AI remind the
        candidate at the next turn, when the policy says so."""
        async with self._turn(interview_id), self._db.tenant(organization_id) as session:
            interview, row = await self._load(session, interview_id, lock=True)
            if row is None or interview.status != "in_progress":
                return
            state = InterviewState.from_json(row.state)
            remind = bool((interview.policy or {}).get("remind_on_critical", True))
            self._engine.note_proctor_event(state, kind, severity, remind=remind)
            await self._apply(
                session,
                interview,
                row,
                state,
                Turn(),
                self._clock(),
                by=By.system(),
                expected_seq=row.state_seq,
            )


def _delivery(question: AskedQuestion, speech: Speech) -> integrity.Delivery:
    """How an answer was spoken, as far as it is known."""
    return integrity.Delivery(
        started_at=speech.started_at if speech.timed else None,
        ended_at=speech.ended_at,
        asked_at=question.asked_at,
        question_seconds=len(question.text.split()) / SPOKEN_WORDS_PER_SECOND,
        pace=speech.pace,
    )


async def complete_interview(
    session: AsyncSession,
    interview: Interview,
    row: InterviewSession | None,
    now: datetime,
    by: By,
    reason: str,
) -> None:
    """Completes `interview` for `reason`: the transition (which queues its evaluation and the
    transcript's artifacts), the session's end, the application's stage and the transcript row.
    `ended_reason` is what the recruiter is told; it is set here, so no path can leave it out."""
    interview.ended_reason = reason if reason in ENDED_REASONS else None
    await transition(session, interview, "completed", "completed", by, reason=reason, now=now)
    if row is not None:
        row.ended_at = now
    application = await session.get_one(Application, interview.application_id)
    if application.stage == "interview":
        await record_stage(session, application, "interviewed", "interview_completed")
    if await session.get(Transcript, interview.id) is None:
        session.add(
            Transcript(organization_id=interview.organization_id, interview_id=interview.id)
        )
    await session.flush()


async def close_questions(
    session: AsyncSession, interview: Interview, state: InterviewState, turn: Turn, now: datetime
) -> None:
    """Closes the questions `turn` closed; a coding question closed without a submission keeps
    the last text its console saved as the final code."""
    for question_id, status in turn.closed:
        await session.execute(
            update(InterviewQuestion)
            .where(InterviewQuestion.id == UUID(question_id))
            .values(status=status, closed_at=now)
        )
        if question_id == state.coding.question_id and state.coding.ended in (
            "time_limit",
            "closed",
        ):
            await console.keep_last_text(session, interview, UUID(question_id), state.coding.ended)


async def end_left_early(session: AsyncSession, interview: Interview, now: datetime) -> None:
    """Ends an interview interrupted past its reconnect window under the one-attempt policy
    (C8-9): the engine finishes it (the open question closes, a coding draft becomes the final
    code), and it is completed with what was answered, and evaluated. The scheduler calls this,
    in the interview's tenant, with the interview locked."""
    row = await session.get(InterviewSession, interview.id, with_for_update=True)
    if row is not None and row.state:
        state = InterviewState.from_json(row.state)
        turn = Orchestrator().finish(state, now, LEFT_EARLY)
        await close_questions(session, interview, state, turn, now)
        row.state = state.to_json()
        row.state_seq += 1
    await complete_interview(session, interview, row, now, By.system(), LEFT_EARLY)
    await session.flush()


async def abandon(session: AsyncSession, interview: Interview, now: datetime) -> None:
    """Ends an interview interrupted for longer than its grace (the scheduler calls this, in
    the interview's tenant, with the interview locked)."""
    row = await session.get(InterviewSession, interview.id, with_for_update=True)
    interview.ended_reason = "abandoned"
    await transition(
        session,
        interview,
        "abandoned",
        "abandoned",
        By.system(),
        reason="The candidate didn't come back within the resume grace period",
        now=now,
    )
    if row is not None:
        row.ended_at = now
        if row.state:
            state = InterviewState.from_json(row.state)
            state.ended_reason = "abandoned"
            state.enter("completion", now)
            row.state = state.to_json()
            row.state_seq += 1
    if await session.get(Transcript, interview.id) is None:
        session.add(
            Transcript(organization_id=interview.organization_id, interview_id=interview.id)
        )
    await session.flush()


class MediaUnavailable(Exception):
    """The media server couldn't be reached; the API answers 503."""


async def third_eye_paired(session: AsyncSession, interview: Interview) -> bool:
    """Whether a phone is paired as the third camera with its camera live (SP-13); the
    `third_eye_waiver` accommodation makes a required third eye optional instead."""
    from hirevion_core.third_eye.service import paired

    return await paired(session, interview)
