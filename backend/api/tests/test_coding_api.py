"""The coding console over HTTP (SP-16; `docs/api/contracts/coding.md`): the desktop fetches the
coding question, runs its examples, saves and submits code, and sends integrity events; the
interview moves on after the submission or the time limit; the evaluation reviews the code; the
coding report and Candidate 360 show it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.coding.kits import kit_for, want_kit
from hirevion_core.coding.sandbox.jobs import CaseResult, Job, RunResult
from hirevion_core.db.session import Database
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.service import evaluate_interview
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session import realtime
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.models import (
    CodingRun,
    CodingSubmission,
    CodingTelemetry,
    Interview,
    InterviewAnswer,
)
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.coding import CODING_QUESTION
from hirevion_interview_simulator.personas import persona
from hirevion_interview_simulator.run import simulate
from hirevion_interview_simulator.seed import Seeded, seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
MakeOrganization = Callable[[str], Awaitable[UUID]]
GOOD = (
    "def solve(nums, target):\n"
    "    # One pass with a hash map.\n"
    "    if not nums:\n"
    "        return []\n"
    "    seen = {}\n"
    "    for index, value in enumerate(nums):\n"
    "        if target - value in seen:\n"
    "            return [seen[target - value], index]\n"
    "        seen[value] = index\n"
    "    return []\n"
)


KIT: dict[str, Any] = {
    "signature": {
        "function": "solve",
        "parameters": [
            {"name": "nums", "type": "list<int>"},
            {"name": "target", "type": "int"},
        ],
        "returns": "list<int>",
    },
    "approaches": [
        {"name": "Map", "how": "One pass.", "time": "O(n)", "space": "O(n)", "solution": GOOD}
    ],
    "cases": [
        {"name": "A pair", "kind": "visible", "args": [[2, 7], 9], "expected": [0, 1]},
        {"name": "Hidden one", "kind": "hidden", "args": [[1, 1], 2], "expected": [0, 1]},
    ],
}


class Runs:
    """A runner that gives one result for everything; it keeps what it was sent."""

    def __init__(self, value: Any) -> None:
        self.value = value
        self.jobs: list[Job] = []

    async def run(self, job: Job, *, wait: float) -> RunResult:
        self.jobs.append(job)
        return RunResult(
            status="ran", cases=[CaseResult(status="ok", value=self.value, ms=1) for _ in job.cases]
        )


@pytest.fixture
def api(app_db: Database, valkey: Redis) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),
        media=FakeMedia(),
    )


@pytest.fixture
def client(api: FastAPI, client_for: Callable[[FastAPI], AsyncClient]) -> AsyncClient:
    return client_for(api)


async def seeded(
    admin_engine: AsyncEngine, app_db: Database, make_organization: MakeOrganization, make_user: Any
) -> tuple[Seeded, UUID]:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine,
        app_db,
        org,
        recruiter,
        password=PASSWORD,
        settings=IDENTITY,
        coding=True,
        duration_minutes=45,
    )
    return seed, recruiter


async def desktop_for(client: AsyncClient, seed: Seeded) -> DesktopClient:
    desktop = DesktopClient(client, base_url=BASE)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    return desktop


async def to_coding(desktop: DesktopClient, interview_id: str, interviewer: Any) -> dict[str, Any]:
    """Starts the interview and answers until the coding question is open; returns the state."""
    briefing = await desktop.briefing(interview_id)
    check = await desktop.system_check(interview_id, briefing["mandatory_checks"])
    consent = await desktop.consent(interview_id, briefing["notice"])
    await desktop.start(interview_id, check["id"], consent["id"])
    await interviewer.begin()
    state = await desktop.state(interview_id)
    answerer = persona("strong")
    for _ in range(40):
        question = state["question"]
        if question["workspace"] == "code":
            return state
        await interviewer.hears(answerer.answer(question))
        state = await desktop.state(interview_id)
    raise AssertionError("the coding question never came")


async def test_the_console_gets_the_question_saves_submits_and_moves_on(
    paced: Any,
    interviewer_for: Any,
    client: AsyncClient,
    app_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    iv = str(seed.interview_id)
    state = await to_coding(desktop, iv, interviewer_for(seed))
    question = state["question"]
    assert "code area" in (state["message"] or "") and "Submit code" in (state["message"] or "")

    view = (await desktop.interview("GET", iv, "coding")).json()["question"]
    assert view["question_id"] == question["id"] and view["text"] == CODING_QUESTION
    assert view["languages"] == ["python", "javascript"]
    assert view["starter_code"]["python"].startswith("def solve(")
    assert view["draft"] is None and view["time_limit_seconds"] > 0

    saved = await desktop.workspace(iv, question["id"], "def solve(nums, target):\n    pass\n")
    assert saved.status_code == 202
    view = (await desktop.interview("GET", iv, "coding")).json()["question"]
    draft = view["draft"]
    assert draft["content"].startswith("def solve") and draft["language"] == "python"

    now = paced.now().isoformat()  # the interview's own clock
    events = [
        {"kind": "focus", "at": now},
        {"kind": "typing_started", "at": now},
        {"kind": "paste", "at": now, "chars": 42},
        {"kind": "blur", "at": now},
    ]
    sent = await desktop.interview(
        "POST", iv, "coding/telemetry", {"question_id": question["id"], "events": events}
    )
    assert sent.status_code == 202 and sent.json() == {"accepted": 4}

    for body, status, code in (
        ({"kind": "keystroke", "at": now}, 422, None),
        ({"kind": "paste", "at": now}, 422, "invalid-chars"),
        ({"kind": "paste", "at": now, "chars": 3, "text": "secret"}, 422, None),
        ({"kind": "focus", "at": "2026-10-25T10:00:00"}, 422, None),  # no time zone
        (
            {"kind": "focus", "at": (paced.now() + timedelta(hours=1)).isoformat()},
            422,
            "event-out-of-time",
        ),
    ):
        refused = await desktop.interview(
            "POST", iv, "coding/telemetry", {"question_id": question["id"], "events": [body]}
        )
        assert refused.status_code == status, refused.text
        if code:
            assert refused.json()["code"] == code

    wrong = await desktop.interview(
        "POST",
        iv,
        "coding/submissions",
        {"question_id": question["id"], "language": "sql", "code": GOOD},
    )
    assert wrong.status_code == 422 and wrong.json()["code"] == "language-not-offered"
    huge = await desktop.interview(
        "POST",
        iv,
        "coding/submissions",
        {"question_id": question["id"], "language": "python", "code": "x" * 300_000},
    )
    assert huge.status_code in (413, 422)

    submitted = await desktop.interview(
        "POST",
        iv,
        "coding/submissions",
        {"question_id": question["id"], "language": "python", "code": GOOD},
    )
    assert submitted.status_code == 202, submitted.text
    body = submitted.json()
    assert body["submission"]["language"] == "python" and body["submission"]["size"] == len(GOOD)
    assert body["submission"]["source"] == "submitted"
    # The interview moved on: sent early, so the time left goes back to the skills (ADR-0109).
    assert body["state"]["question"]["type"] == "technical"

    again = await desktop.interview(
        "POST",
        iv,
        "coding/submissions",
        {"question_id": question["id"], "language": "python", "code": GOOD},
    )
    assert again.status_code == 409 and again.json()["code"] == "question-not-current"
    assert (await desktop.interview("GET", iv, "coding")).json() == {"question": None}

    async with app_db.tenant(seed.organization_id) as session:
        [row] = (await session.scalars(select(CodingSubmission))).all()
        assert row.code == GOOD and row.source == "submitted" and len(row.sha256) == 64
        kinds = [t.kind for t in (await session.scalars(select(CodingTelemetry))).all()]
        assert kinds == ["focus", "typing_started", "paste", "blur"]
        answer = await session.scalar(
            select(InterviewAnswer).where(InterviewAnswer.question_id == UUID(question["id"]))
        )
        assert answer is not None and answer.analysis["source"] == "coding"
    events_seen = [e.type for e in await realtime.read(valkey, seed.interview_id)]
    assert "CODE_SUBMITTED" in events_seen


async def test_the_candidate_runs_the_examples_and_sees_nothing_of_the_other_tests(
    paced: Any,
    interviewer_for: Any,
    client: AsyncClient,
    api: FastAPI,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    async with app_db.tenant(seed.organization_id) as session:
        await want_kit(session, seed.organization_id, CODING_QUESTION, languages=["python"])
        kit = await kit_for(session, CODING_QUESTION)
        assert kit is not None
        kit.content, kit.status, kit.version = KIT, "ready", 1
    desktop = await desktop_for(client, seed)
    iv = str(seed.interview_id)
    question = (await to_coding(desktop, iv, interviewer_for(seed)))["question"]
    view = (await desktop.interview("GET", iv, "coding")).json()["question"]
    assert view["examples"] == [{"name": "A pair", "args": "[[2, 7], 9]", "expected": "[0, 1]"}]

    body = {"question_id": question["id"], "language": "python", "code": GOOD}
    # No runner here: it says so, and nothing about the interview changes.
    away = await desktop.interview("POST", iv, "coding/runs", body)
    assert away.status_code == 200 and away.json()["status"] == "not_run", away.text

    api.state.code_runner = runner = Runs([0, 1])
    ran = (await desktop.interview("POST", iv, "coding/runs", body)).json()
    assert ran["status"] == "ran" and [e["status"] for e in ran["examples"]] == ["passed"]
    assert [job.cases for job in runner.jobs] == [[[[2, 7], 9]]] and runner.jobs[0].urgent
    api.state.code_runner = Runs([])
    wrong = (await desktop.interview("POST", iv, "coding/runs", body)).json()
    assert wrong["examples"][0]["status"] == "wrong" and wrong["examples"][0]["got"] == "[]"
    assert "Hidden" not in str(ran) + str(wrong) + str(view)

    refused = await desktop.interview("POST", iv, "coding/runs", {**body, "language": "sql"})
    assert refused.status_code == 422 and refused.json()["code"] == "language-not-offered"
    async with app_db.tenant(seed.organization_id) as session:
        kinds = (await session.scalars(select(CodingRun.kind))).all()
        assert list(kinds) == ["examples"] * 3
        # An organisation that doesn't want code run in its interviews turns it off.
        interview = await session.get_one(Interview, seed.interview_id)
        coding = {**(interview.policy.get("coding") or {}), "run_examples": False}
        interview.policy = {**interview.policy, "coding": coding}
    view = (await desktop.interview("GET", iv, "coding")).json()["question"]
    assert view["examples"] == []
    off = await desktop.interview("POST", iv, "coding/runs", body)
    assert off.status_code == 409 and off.json()["code"] == "examples-off"


async def test_the_time_limit_keeps_the_last_saved_text_as_the_final_code(
    paced: Any,
    interviewer_for: Any,
    client: AsyncClient,
    api: FastAPI,
    app_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    iv = str(seed.interview_id)
    state = await to_coding(desktop, iv, interviewer_for(seed))
    question = state["question"]
    await desktop.workspace(iv, question["id"], GOOD, language="python")
    from hirevion_core.interview_session.conductor import Conductor
    from hirevion_core.interviews.lifecycle import By

    # Past the limit and its grace, but inside the time kept for the closing question: on a slow
    # machine the limit is all the time that is left before it.
    later = paced.now() + timedelta(seconds=question["time_limit_seconds"] + 30)
    conductor = Conductor(app_db, valkey, llm=None, media=FakeMedia(), clock=lambda: later)
    turn = await conductor.tick(seed.organization_id, seed.interview_id, by=By.system())
    assert turn is not None and turn.view.question is not None
    assert turn.view.question.type == "final"
    async with app_db.tenant(seed.organization_id) as session:
        [row] = (await session.scalars(select(CodingSubmission))).all()
    assert row.source == "time_limit" and row.code == GOOD


async def test_every_persona_with_coding_finishes_and_the_code_is_reviewed(
    paced: Any,
    interviewer_for: Any,
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    seed, recruiter = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    report = await simulate(
        desktop, str(seed.interview_id), persona("strong", seed.knowledge), interviewer_for(seed)
    )
    assert report.finished, report.final_state
    assert any(e.question_type == "coding" for e in report.exchanges)

    llm, _ = offline_llm()
    evaluation = await evaluate_interview(app_db, llm, seed.organization_id, seed.interview_id)
    assert evaluation is not None and evaluation.status == "ready"
    coding = evaluation.summary["coding"]
    assert coding["status"] == "scored" and coding["score"] >= 7.0
    [reviewed] = coding["questions"]
    assert reviewed["criteria"]["time_complexity"]["estimated"] is True
    assert all(c["evidence"] for c in reviewed["criteria"].values())
    assert evaluation.pinned["coding_prompt_version"] == "evaluation-coding-v4"

    browser = await signed_in(seed.organization_id, recruiter)
    api_view = (await browser.get(f"/api/v1/interviews/{seed.interview_id}/evaluation")).json()[
        "evaluation"
    ]
    assert api_view["coding"]["status"] == "scored"
    [question] = api_view["coding"]["questions"]
    assert question["criteria"]["correctness"]["evidence"]
    # Each criterion's points add up to the total, out of 100 (Q16), and the reviewer's working
    # comes with them (Q12).
    points = {name: c["points"] for name, c in question["criteria"].items()}
    assert sum(c["max_points"] for c in question["criteria"].values()) == 100
    assert round(sum(points.values()), 1) == question["points"] == api_view["coding"]["points"]
    assert question["requires"] and len(question["traces"]) >= 2
    assert any(trace["edge_case"] for trace in question["traces"]) and question["defects"] == []
    document = (await browser.get(f"/api/v1/interviews/{seed.interview_id}/reports/coding")).json()
    sections = {s["key"]: s for s in document["sections"]}
    assert sections["final_code"]["status"] == "populated"
    assert sections["assessment"]["status"] == "populated"
    assert f"{question['points']:g} of 100" in str(sections["coding_summary"])
    assert sections["integrity"]["status"] == "populated"
    assert all(s["status"] != "pending" for s in document["sections"])
