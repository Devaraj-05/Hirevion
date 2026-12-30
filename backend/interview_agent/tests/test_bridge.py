"""The agent's side of an interview without a room (SP-09a and SP-09c): one agent per
interview, a replacement taking over after a crash with no lost turn, and voice turns through
the bridge with the `hv.state` the desktop shows.

Exit criterion: a killed agent resumes within 10 s.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.evaluation.inputs import load_inputs
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session import preparation
from hirevion_core.interview_session.briefing import NOTICE_VERSION, notice_items
from hirevion_core.interview_session.conductor import Conductor, agent_key
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interview_session.preparation import CheckReport, ConsentAnswer
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import CandidateAccount, Interview
from hirevion_interview_agent.bridge import InterviewBridge, state_message
from hirevion_interview_agent.lock import REFRESH_SECONDS, TTL_SECONDS, AgentLock
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

IDENTITY = IdentitySettings(hibp_enabled=False)
MakeOrganization = Callable[[str], Awaitable[UUID]]


def test_a_replacement_agent_can_take_over_within_ten_seconds() -> None:
    # The dead agent's lock lapses after its TTL; the replacement polls every quarter second.
    assert TTL_SECONDS + 0.25 <= 10
    assert REFRESH_SECONDS * 2 < TTL_SECONDS  # one missed refresh doesn't lose the lock


async def test_one_agent_holds_an_interview_until_it_dies(valkey: Redis) -> None:
    interview = UUID(int=7)
    first = AgentLock(valkey, interview, "job-a", ttl=2)
    assert await first.acquire(wait=0)
    second = AgentLock(valkey, interview, "job-b", ttl=2)
    assert not await second.acquire(wait=0.5)
    # The first agent's process dies: no release, no more refreshes.
    assert first._refresher is not None
    first._refresher.cancel()
    started = asyncio.get_running_loop().time()
    assert await second.acquire(wait=5)
    assert asyncio.get_running_loop().time() - started < 3
    await second.release()
    assert await valkey.get(f"hv:iv:{interview}:agent") is None


async def test_a_lock_another_agent_took_is_reported_lost(
    valkey: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hirevion_core.interview_session import held_key

    # The lock is core's HeldKey (shared with the vision agent, C7-1): speed its refresh up.
    monkeypatch.setattr(held_key, "REFRESH_SECONDS", 0.05)
    interview = UUID(int=8)
    mine = AgentLock(valkey, interview, "job-a", ttl=5)
    assert await mine.acquire(wait=0)
    # The key lapsed and another agent took it.
    await valkey.set(f"hv:iv:{interview}:agent", "job-b", ex=5)
    await asyncio.wait_for(mine.lost.wait(), 2)
    # A lapse nobody else took is simply taken back.
    again = AgentLock(valkey, UUID(int=9), "job-c", ttl=5)
    assert await again.acquire(wait=0)
    await valkey.delete(f"hv:iv:{UUID(int=9)}:agent")
    await asyncio.sleep(0.2)
    assert not again.lost.is_set()
    assert await valkey.get(f"hv:iv:{UUID(int=9)}:agent") in ("job-c", b"job-c")
    await again.release()


async def _voice_interview(
    admin_engine: AsyncEngine,
    app_db: Database,
    valkey: Redis,
    org: UUID,
    recruiter: UUID,
    *,
    coding: bool = False,
) -> UUID:
    seed = await seed_interview(
        admin_engine,
        app_db,
        org,
        recruiter,
        password="x" * 20,
        settings=IDENTITY,
        coding=coding,
        duration_minutes=45 if coding else 30,
    )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, seed.interview_id)
        checks = [CheckReport(c, "pass") for c in interview.policy["mandatory_checks"]]
        check = await preparation.record_system_check(
            session, interview, app_version="1.4.0", os="W", results=checks
        )
        consent = await preparation.record_consent(
            session,
            interview,
            notice_version=NOTICE_VERSION,
            answers=[ConsentAnswer(i.purpose, True) for i in notice_items(interview.policy)],
            ip=None,
            user_agent=None,
        )
        account = await session.get_one(CandidateAccount, interview.candidate_account_id)
    api = Conductor(app_db, valkey, llm=None, media=FakeMedia())
    await api.start(
        org,
        seed.interview_id,
        account_id=account.id,
        system_check_id=check.id,
        consent_id=consent.id,
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        by=By("candidate", "test"),
    )
    return seed.interview_id


async def test_a_replacement_agent_resumes_the_open_question(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    interview_id = await _voice_interview(admin_engine, app_db, valkey, org, recruiter)

    first = InterviewBridge(Conductor(app_db, valkey, llm=None), org, interview_id, job_id="AJ_1")
    greeting = await first.begin()
    assert greeting is not None and greeting.text.startswith("Hello")
    assert greeting.state["question"]["type"] == "introduction"
    assert greeting.state["voice"] == "waiting"
    now = datetime.now(UTC)
    turn = await first.heard(
        "I build Python services and run PostgreSQL in production.",
        started_at=now,
        ended_at=now + timedelta(seconds=4),
        confidence=0.88,
        acknowledged=True,
    )
    assert turn is not None and turn.state["question"]["type"] != "introduction"
    assert not turn.text.startswith(("Thanks", "Got it", "Okay", "Thank you", "Understood"))
    open_question = turn.state["question"]

    # The first agent crashes here; a second one (another process) begins and recovers.
    second = InterviewBridge(Conductor(app_db, valkey, llm=None), org, interview_id, job_id="AJ_2")
    recovered = await second.begin()
    assert recovered is not None
    assert recovered.text.startswith("Sorry about that")
    assert open_question["text"] in recovered.text
    assert recovered.state["question"]["id"] == open_question["id"]  # no lost or repeated turn
    assert await second.control("repeat") is not None
    assert await second.control("done_answering") is None
    # The connection dropped while the question was spoken (ADR-0113): it is said again.
    again = await second.again("missed", 7.0)
    assert again is not None and open_question["text"] in again.text
    assert again.state["question"]["id"] == open_question["id"]
    shown = await second.voice("speaking")
    assert shown is not None and shown["voice"] == "speaking"
    assert (await second.conductor.session_state(org, interview_id)).voice == "speaking"
    # The desktop ends the interview: the agent notices on its next tick, and leaves.
    assert not await second.ended()
    await second.conductor.complete(org, interview_id, "candidate_ended", by=By("candidate", "t"))
    assert await second.ended()


async def test_a_coding_question_is_talked_through_and_submit_carries_on_aloud(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    """ADR-0104 (owner, 2026-12-22): a coding question is answered by voice and in the code area.
    Submit goes to the API; the agent used to stay silent, with the microphone off, until the
    next question timed out."""
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    interview_id = await _voice_interview(admin_engine, app_db, valkey, org, recruiter, coding=True)
    offset = timedelta()

    def clock() -> datetime:
        return datetime.now(UTC) + offset

    conductor = Conductor(app_db, valkey, llm=None, clock=clock)
    bridge = InterviewBridge(conductor, org, interview_id, job_id="AJ_1")
    turn = await bridge.begin()

    async def says(text: str) -> Any:
        return await bridge.heard(text, started_at=clock(), ended_at=clock(), confidence=0.9)

    for _ in range(40):
        assert turn is not None
        if bridge.coding is not None:
            break
        offset += timedelta(minutes=2)
        turn = await says("I would keep an index on the lookup column and measure the plan first.")
    assert turn is not None and bridge.coding == turn.state["question"]["id"]
    assert "talk me through" in turn.text and "Submit code" in turn.text
    assert await bridge.moved_on() is None

    quiet = await says("I'll keep a dictionary of the values I've seen, so it's linear time.")
    assert quiet is not None and quiet.text == ""  # their thinking isn't interrupted
    again = await says("Sorry, could you repeat that?")
    assert again is not None and turn.state["question"]["text"] in again.text
    assert await bridge.moved_on() is None

    await bridge.voice("waiting")
    await valkey.set(agent_key(interview_id), "AJ_1", ex=60)
    api = Conductor(app_db, valkey, llm=None, media=FakeMedia(), clock=clock)
    submitted, _ = await api.submit_code(
        org,
        interview_id,
        UUID(turn.state["question"]["id"]),
        language="python",
        code="def solve(nums, target):\n    return []\n",
        by=By("candidate", "t"),
    )
    # It isn't their turn: the interviewer is about to thank them and ask the next question.
    assert submitted.view.voice == "thinking"
    carried_on = await bridge.moved_on()
    assert carried_on is not None and carried_on.text == submitted.say
    assert carried_on.state["voice"] == "thinking"
    assert carried_on.text.startswith("Thanks, I have your code.")
    assert carried_on.state["question"]["id"] == submitted.view.question.id
    # Silence counts again from the next question (it doesn't while they write code; ADR-0109).
    assert bridge.last_view is not None and bridge.last_view.silence_after is not None
    assert bridge.coding is None and await bridge.moved_on() is None  # said once

    async with app_db.tenant(org) as session:
        inputs = await load_inputs(session, await session.get_one(Interview, interview_id))
    [case] = inputs.coding
    assert "dictionary of the values" in case.explanation and "def solve" in case.code


async def test_silence_and_slow_words_go_through_the_bridge(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    """ADR-0109: the agent measures the quiet and when each transcript was spoken; the engine
    decides what they mean."""
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    interview_id = await _voice_interview(admin_engine, app_db, valkey, org, recruiter)
    offset = timedelta()

    def clock() -> datetime:
        return datetime.now(UTC) + offset

    bridge = InterviewBridge(
        Conductor(app_db, valkey, llm=None, clock=clock), org, interview_id, job_id="AJ_1"
    )
    assert await bridge.silence(60) is None  # nothing asked yet
    await bridge.begin()
    assert bridge.answers_since is None  # nothing came before the introduction
    assert bridge.last_view is not None and bridge.last_view.silence_after == 12
    assert await bridge.silence(5) is None
    prompt = await bridge.silence(12)
    assert prompt is not None and prompt.text and not prompt.completed
    await bridge.silence(30)
    check = await bridge.silence(60)
    assert check is not None and check.state["notice"]["kind"] == "microphone"
    assert "microphone" in check.state["notice"]["text"]

    offset += timedelta(minutes=2)
    first = await bridge.heard(
        "I build Python services.",
        started_at=clock() - timedelta(seconds=4),
        ended_at=clock(),
        confidence=0.9,
        timed=True,
    )
    assert first is not None and bridge.answers_since is not None
    assert bridge.answers_since > clock()  # nothing said yet can be about the new question
    question = first.state["question"]["id"]
    tail = await bridge.heard(
        "and I run PostgreSQL in production",
        started_at=clock() - timedelta(seconds=2),
        ended_at=clock(),
        confidence=0.9,
        timed=True,
    )
    assert tail is not None and tail.text == "" and tail.state["question"]["id"] == question
    assert not bridge.confirming
    asked = await bridge.heard(
        "I want to stop the interview", started_at=None, ended_at=None, confidence=0.9
    )
    assert asked is not None and not asked.completed and bridge.confirming
    ended = await bridge.heard("Yes", started_at=None, ended_at=None, confidence=0.9)
    assert ended is not None and ended.completed
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, interview_id)
    assert interview.ended_reason == "candidate_ended"


async def test_the_voice_waits_while_a_person_helps_and_then_goes_on(
    admin_engine: AsyncEngine,
    app_db: Database,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    """ADR-0116: the API stops the clock; the voice says so, once, and picks the question up
    again when the candidate is ready."""
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    interview_id = await _voice_interview(admin_engine, app_db, valkey, org, recruiter)
    api = Conductor(app_db, valkey, llm=None, media=FakeMedia())
    voice = Conductor(app_db, valkey, llm=None, media=FakeMedia(), origin="voice")
    bridge = InterviewBridge(voice, org, interview_id, job_id="job")
    first = await bridge.begin()
    assert first is not None and not bridge.helped

    candidate = By("candidate", "test")
    assert await api.wait_for_help(org, interview_id, by=candidate)
    waits = await bridge.tick()
    assert waits is not None and "I'll wait here" in waits.text
    assert waits.state["voice"] == "paused" and waits.state["waiting_until"]
    assert bridge.helped and await bridge.tick() is None
    # Neither silence nor the repeat button brings the interviewer back early.
    assert await bridge.silence(600) is None and await bridge.control("repeat") is None
    aside = await bridge.heard("Which one?", started_at=None, ended_at=None, confidence=0.9)
    assert aside is not None

    assert await api.carry_on(org, interview_id, by=candidate)
    back = await bridge.tick()
    assert back is not None and first.state["question"]["text"] in back.text
    assert back.state["waiting_until"] is None and not bridge.helped


def test_the_state_message_has_the_contracts_shape() -> None:
    from hirevion_core.interview_session.conductor import QuestionView, SessionView

    view = SessionView(
        status="in_progress",
        started_at=None,
        deadline_at=None,
        remaining_seconds=1830,
        third_eye="optional",
        workspace="code",
        question=QuestionView("q", 3, "Write a function", "coding", 600, "code", ["python"]),
        voice="listening",
        stage="coding",
        message=None,
        notice={"kind": "camera_covered"},
    )
    assert state_message(view, "thinking") == {
        "voice": "thinking",
        "question": {
            "id": "q",
            "index": 3,
            "text": "Write a function",
            "type": "coding",
            "time_limit_seconds": 600,
            "workspace": "code",
            "languages": ["python"],
        },
        "remaining_seconds": 1830,
        "notice": {"kind": "camera_covered"},
        "waiting_until": None,
        "interviewer_away": False,
    }
    until = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    waits = replace(view, waiting_until=until)
    # While a person helps them nothing they say is for us; what we say is still shown.
    assert state_message(waits, "listening")["voice"] == "paused"
    assert state_message(waits, "speaking")["voice"] == "speaking"
    assert state_message(waits)["waiting_until"] == until.isoformat()


async def test_the_nudge_relay_backs_off_while_valkey_is_down(
    valkey: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hirevion_core.proctoring import nudges
    from hirevion_interview_agent import bridge as bridge_module
    from hirevion_interview_agent.bridge import MAX_BACKOFF_SECONDS, relay_nudges

    delays: list[float] = []
    stop = asyncio.Event()

    async def read(*_: Any, **__: Any) -> Any:
        raise ConnectionError("Valkey is down")

    async def publish(_: Any) -> None:
        return None

    async def no_sleep(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) >= 9:
            stop.set()

    monkeypatch.setattr(nudges, "read", read)
    monkeypatch.setattr(bridge_module.asyncio, "sleep", no_sleep)
    fake: Any = type("Bridge", (), {"interview_id": UUID(int=3)})()
    await relay_nudges(valkey, fake, publish, stop)  # type: ignore[arg-type]
    assert delays[:4] == [1.0, 2.0, 4.0, 8.0]
    assert max(delays) == MAX_BACKOFF_SECONDS and delays[-1] == MAX_BACKOFF_SECONDS


async def test_a_proctoring_nudge_reaches_the_desktop_as_a_state_notice(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    from hirevion_core.proctoring import nudges
    from hirevion_interview_agent.bridge import relay_nudges

    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    interview_id = await _voice_interview(admin_engine, app_db, valkey, org, recruiter)
    bridge = InterviewBridge(Conductor(app_db, valkey, llm=None), org, interview_id, job_id="AJ_1")
    await bridge.begin()
    # A nudge from before the agent started is already in the state the desktop reads.
    old = nudges.Nudge("e0", "focus_lost", "WINDOW_MINIMIZED", "WARNING", "2026-10-12T05:00:00Z")
    await nudges.deliver(valkey, interview_id, old)

    sent: list[dict[str, Any]] = []
    stop = asyncio.Event()

    async def publish(state: dict[str, Any] | None) -> None:
        assert state is not None
        sent.append(state)
        stop.set()

    relay = asyncio.create_task(relay_nudges(valkey, bridge, publish, stop, block_ms=200))
    await asyncio.sleep(0.3)
    fresh = nudges.Nudge(
        "e1", "camera_covered", "CAMERA_OBSTRUCTED", "CRITICAL", "2026-10-12T05:01Z"
    )
    await nudges.deliver(valkey, interview_id, fresh)
    await asyncio.wait_for(relay, 5)
    assert len(sent) == 1
    state = sent[0]
    assert state["notice"]["kind"] == "camera_covered" and state["notice"]["severity"] == "CRITICAL"
    assert state["notice"]["text"] and state["question"] is not None and "voice" in state
