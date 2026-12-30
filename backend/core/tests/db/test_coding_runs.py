"""A coding question's tests from the wish to the verdict (C9, Q13, Q14 and Q79; ADR-0141 and
ADR-0142): written and checked once for all who ask it, run once on the final code, kept for a
repeat, and shown in the evaluation and the report. The queue is the real one, on Valkey; the
sandbox itself is tested in `test_code_sandbox.py`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from hirevion_core.coding.kits import (
    KitContent,
    RunnerAway,
    give_up_kit,
    handle_kit_event,
    kit_for,
    ready_kit,
    want_kit,
)
from hirevion_core.coding.sandbox.jobs import Job, RunResult
from hirevion_core.coding.sandbox.queue import ALIVE, LATER, NOW, QueueRunner, RunnerService
from hirevion_core.coding.starters import Named, Signature
from hirevion_core.db.session import Database
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.service import evaluate_interview
from hirevion_core.models import CodingKit, CodingRun, CodingSubmission, OutboxEvent
from hirevion_core.reports.coding import coding_report

from ..coding_runner import LocalRunner
from .test_report_documents import _with_coding, load

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
TEXT = "Write solve(nums, target) returning the indices of a pair adding to target."
PAIR = Signature(
    function="solve",
    parameters=[Named(name="nums", type="list<int>"), Named(name="target", type="int")],
    returns="list<int>",
)
SOLUTION = (
    "def solve(nums, target):\n"
    "    seen = {}\n"
    "    for index, value in enumerate(nums):\n"
    "        if target - value in seen:\n"
    "            return [seen[target - value], index]\n"
    "        seen[value] = index\n"
    "    return []\n"
)
LOOPS = (
    "def solve(nums, target):\n"
    "    for right in range(len(nums)):\n"
    "        for left in range(right):\n"
    "            if nums[left] + nums[right] == target:\n"
    "                return [left, right]\n"
    "    return []\n"
)
CONTENT: dict[str, Any] = {
    "signature": PAIR.model_dump(),
    "approaches": [
        {
            "name": "One pass with a map",
            "how": "Remember where each number was.",
            "time": "O(n)",
            "space": "O(n)",
            "solution": SOLUTION,
        },
        {
            "name": "Two loops",
            "how": "Try every pair.",
            "time": "O(n^2)",
            "space": "O(1)",
            "solution": LOOPS,
        },
    ],
    "cases": [
        {"name": "The example", "kind": "visible", "args": [[2, 7, 11], 9], "expected": [0, 1]},
        {"name": "At the end", "kind": "hidden", "args": [[1, 5, 3, 4], 7], "expected": [2, 3]},
        {"name": "Below zero", "kind": "hidden", "args": [[-1, 4, -6], -7], "expected": [0, 2]},
        {"name": "No pair", "kind": "edge", "args": [[1, 2], 9], "expected": []},
        {"name": "Nothing there", "kind": "edge", "args": [[], 1], "expected": []},
    ],
}


async def add_kit(app_db: Database, org: UUID, text: str = TEXT, **changes: Any) -> UUID:
    content = KitContent.model_validate({**CONTENT, **changes})
    async with app_db.tenant(org) as session:
        await want_kit(
            session, org, text, skill="Python", languages=["python"], signature=PAIR.model_dump()
        )
        kit = await kit_for(session, text)
        assert kit is not None
        kit.content, kit.status = content.model_dump(mode="json"), "ready"
        kit.version = 1
        return kit.id


async def test_a_question_asks_for_its_tests_once_and_uses_them_only_when_they_are_checked(
    app_db: Database, make_organization: MakeOrganization, empty_outbox: None
) -> None:
    org, other = await make_organization("Acme"), await make_organization("Beta")
    async with app_db.tenant(org) as session:
        # The mock profile knows this question by its starter code.
        starter = {"python": "def solve(nums, target):\n    pass\n"}
        assert await want_kit(session, org, TEXT, languages=["python"], starter_code=starter)
        # The same words, spaced and written in another way, are the same question.
        assert not await want_kit(session, org, f"  {TEXT.upper()}\n", languages=["python"])
        assert await ready_kit(session, TEXT) is None
        kit = await kit_for(session, TEXT)
        assert kit is not None and kit.status == "wanted"
        assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
    async with app_db.tenant(other) as session:
        assert await kit_for(session, TEXT) is None

    llm, _ = offline_llm()
    payload = {"kit_id": str(kit.id)}
    # With no runner nothing can be checked: the event stays and is tried again.
    with pytest.raises(RunnerAway):
        await handle_kit_event(app_db, llm, LocalRunner(away=True), org, payload)
    await handle_kit_event(app_db, llm, LocalRunner(), org, payload)
    async with app_db.tenant(org) as session:
        found = await ready_kit(session, TEXT)
        assert found is not None and found[0].version == 1 and found[0].checked_at is not None
        assert found[1].approaches[0].time.startswith("O(")
        assert {case.kind for case in found[1].cases} >= {"visible", "hidden", "edge"}


async def test_what_cannot_be_written_waits_for_a_person(
    app_db: Database, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    async with app_db.tenant(org) as session:
        await want_kit(session, org, TEXT, languages=["python"])
        kit = await kit_for(session, TEXT)
        assert kit is not None
    await give_up_kit(app_db, org, {"kit_id": str(kit.id)})
    async with app_db.tenant(org) as session:
        kit = await kit_for(session, TEXT)
        assert kit is not None and kit.status == "needs_person" and kit.problems


async def test_the_final_code_is_run_once_and_its_verdict_leads_the_report(
    app_db: Database, make_organization: MakeOrganization, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    question_id = await _with_coding(app_db, scene)
    await add_kit(app_db, scene.organization_id)
    llm, _ = offline_llm()
    runner = LocalRunner()
    evaluation = await evaluate_interview(
        app_db, llm, scene.organization_id, scene.interview_id, runner=runner
    )
    assert evaluation is not None
    [item] = evaluation.summary["coding"]["questions"]
    assert item["verdict"]["result"] == "correct" and item["verdict"]["basis"] == "tests"
    assert (item["tests"]["passed"], item["tests"]["total"]) == (5, 5)
    assert item["score"] >= 7.0
    assert [a["name"] for a in item["accepted_approaches"]] == ["One pass with a map", "Two loops"]
    assert "solution" not in item["accepted_approaches"][0]
    # The right answers never went to the runner.
    assert len(runner.jobs) == 1 and "expected" not in runner.jobs[0].model_dump_json()

    async with app_db.tenant(scene.organization_id) as session:
        [run] = (await session.scalars(select(CodingRun))).all()
        assert (run.question_id, run.kind, run.status) == (question_id, "tests", "ran")

    doc = coding_report(await load(app_db, scene))
    sections = {s["key"]: s for s in doc["sections"]}
    assert "Correct, " in str(sections["coding_summary"])
    blocks = sections["assessment"]["blocks"]
    assert "run on the question's tests" in blocks[0]["text"]
    texts = [str(b.get("text") or b.get("caption") or "") for b in blocks]
    verdict = next(i for i, t in enumerate(texts) if "Correct. It passes all 5 tests." in t)
    tests = next(i for i, t in enumerate(texts) if t.startswith("Tests of question"))
    approaches = next(i for i, t in enumerate(texts) if t.startswith("Accepted approaches"))
    points = next(i for i, t in enumerate(texts) if t.startswith("Points for question"))
    assert verdict < tests < approaches < points
    assert blocks[approaches]["rows"][1][:4] == ["Two loops", "Try every pair.", "O(n^2)", "O(1)"]


async def test_wrong_code_is_incorrect_whatever_the_reading_says(
    app_db: Database, make_organization: MakeOrganization, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await _with_coding(app_db, scene)
    await add_kit(app_db, scene.organization_id)
    async with app_db.tenant(scene.organization_id) as session:
        original = await session.scalar(select(CodingSubmission))
        assert original is not None
        # It reads well and is wrong: it looks for a difference, not a sum.
        wrong = original.code.replace("target - value", "target + value")
    llm, _ = offline_llm()

    class Wrong(LocalRunner):
        async def run(self, job: Job, *, wait: float) -> RunResult:
            return await super().run(job.model_copy(update={"code": wrong}), wait=wait)

    evaluation = await evaluate_interview(
        app_db, llm, scene.organization_id, scene.interview_id, runner=Wrong()
    )
    assert evaluation is not None
    [item] = evaluation.summary["coding"]["questions"]
    assert item["verdict"]["result"] in ("incorrect", "partially_correct")
    assert item["verdict"]["basis"] == "tests"
    low, high = (0, 3.9) if item["verdict"]["result"] == "incorrect" else (4.0, 6.9)
    assert low <= item["score"] <= high
    assert item["read_score"] is not None


async def test_with_the_runner_away_the_interview_is_still_evaluated(
    app_db: Database, make_organization: MakeOrganization, make_completed_interview: Any
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await _with_coding(app_db, scene)
    await add_kit(app_db, scene.organization_id)
    llm, _ = offline_llm()
    evaluation = await evaluate_interview(
        app_db, llm, scene.organization_id, scene.interview_id, runner=LocalRunner(away=True)
    )
    assert evaluation is not None and evaluation.status == "ready"
    [item] = evaluation.summary["coding"]["questions"]
    assert item["tests"] == {**item["tests"], "status": "not_run", "reason": "runner_away"}
    assert item["verdict"]["basis"] == "reading" and "coding_not_run" in item["flags"]
    text = str(coding_report(await load(app_db, scene)))
    assert "That says nothing about the candidate." in text


# The queue


def answer(job: Job) -> RunResult:
    return asyncio.run(LocalRunner().run(job, wait=1))


async def test_the_queue_carries_a_job_to_the_runner_and_its_answer_back(valkey: Redis) -> None:
    runner = QueueRunner(valkey)
    content = KitContent.model_validate(CONTENT)
    job = Job(
        id="a" * 32,
        language="python",
        code=SOLUTION,
        signature=content.signature,
        cases=[case.args for case in content.cases],
    )
    assert (await runner.run(job, wait=5)).reason == "runner_away"
    service = RunnerService(valkey, answer, lambda: ["python"])
    stop = asyncio.Event()
    working = asyncio.create_task(service.run_forever(stop))
    try:
        for _ in range(100):
            if await valkey.get(ALIVE):
                break
            await asyncio.sleep(0.05)
        assert await runner.languages() == ["python"]
        result = await runner.run(job, wait=20)
        assert result.status == "ran" and result.cases[0].value == [0, 1]
        # A language the runner has no image for is said at once.
        other = job.model_copy(update={"id": "b" * 32, "language": "go"})
        assert (await runner.run(other, wait=5)).reason == "language"
    finally:
        stop.set()
        await working
    # It says that it is gone, and nothing is left behind.
    assert await valkey.get(ALIVE) is None
    assert await valkey.llen(NOW) == 0 and await valkey.llen(LATER) == 0


async def test_a_job_nobody_took_in_time_is_thrown_away(valkey: Redis) -> None:
    ran: list[str] = []

    def execute(job: Job) -> RunResult:
        ran.append(job.id)
        return answer(job)

    await valkey.set(ALIVE, '["python"]', ex=20)
    content = KitContent.model_validate(CONTENT)
    job = Job(
        id="c" * 32, language="python", code=SOLUTION, signature=content.signature, cases=[[[], 1]]
    )
    # A runner that says it is there and takes nothing: the wait ends by itself.
    assert (await QueueRunner(valkey).run(job, wait=1)).reason == "busy"
    service = RunnerService(valkey, execute, lambda: ["python"])
    assert await service.take() and ran == []


async def test_a_run_cannot_be_changed_by_the_product(
    app_db: Database, make_organization: MakeOrganization, make_completed_interview: Any
) -> None:
    from sqlalchemy.exc import ProgrammingError

    scene = await make_completed_interview(await make_organization("Acme"))
    await _with_coding(app_db, scene)
    await add_kit(app_db, scene.organization_id)
    llm, _ = offline_llm()
    await evaluate_interview(
        app_db, llm, scene.organization_id, scene.interview_id, runner=LocalRunner()
    )
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_db.tenant(scene.organization_id) as session:
            await session.execute(update(CodingRun).values(passed=0))
    other = await make_organization("Beta")
    async with app_db.tenant(other) as session:
        assert (await session.scalars(select(CodingRun))).all() == []
        assert (await session.scalars(select(CodingKit))).all() == []
