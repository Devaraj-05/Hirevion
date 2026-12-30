"""A coding question's tests and accepted approaches over HTTP (C9, Q13 and Q79; ADR-0142):
asked for when the question is approved, read and changed by those who keep the questions, run in
the sandbox before they are used, and never another organisation's."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.coding.cases import expand
from hirevion_core.coding.kits import handle_kit_event
from hirevion_core.coding.sandbox.jobs import CaseResult, Job, RunResult
from hirevion_core.db.session import Database

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
QUESTIONS = "/api/v1/questions"
# The mock profile writes tests for a question with this starter code.
TEXT = "Write solve(nums, target) returning the indices of two numbers that add up to target."
STARTER = {"python": "def solve(nums, target):\n    pass\n"}


class Local:
    """The mock's own, harmless solutions, run in this process."""

    async def run(self, job: Job, *, wait: float) -> RunResult:
        space: dict[str, Any] = {}
        exec(compile(job.code, "solution.py", "exec"), space)  # noqa: S102 (our own code)
        return RunResult(
            status="ran",
            cases=[
                CaseResult(status="ok", value=space["solve"](*expand(args)), ms=1)
                for args in job.cases
            ],
        )


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter(signed_in: Any, acme: UUID, make_user: Any) -> AsyncClient:
    client: AsyncClient = await signed_in(acme, await make_user(acme, roles=["recruiter"]))
    return client


async def add_question(client: AsyncClient, **changes: Any) -> dict[str, Any]:
    body = {
        "text": TEXT,
        "skill_name": "Python",
        "type": "coding",
        "difficulty": "easy",
        "expected_concepts": ["one pass"],
        "coding": {"languages": ["python"], "starter_code": STARTER},
        **changes,
    }
    made = await client.post(QUESTIONS, json=body)
    assert made.status_code == 201, made.text
    return dict(made.json())


async def test_an_approved_question_gets_tests_that_a_person_can_read_and_change(
    recruiter: AsyncClient, acme: UUID, app_db: Database, audit_count: Any
) -> None:
    question = await add_question(recruiter)
    url = f"{QUESTIONS}/{question['id']}/coding-tests"
    asked = (await recruiter.get(url)).json()
    assert asked["status"] == "wanted" and asked["tests"] == [] and asked["query"] is False

    ai = build_ai(AiSettings(profile="mock"), app_db)
    await handle_kit_event(app_db, ai.llm, Local(), acme, {"kit_id": asked["id"]})
    written = (await recruiter.get(url)).json()
    assert written["status"] == "ready", written
    assert all(item["time"] and item["space"] for item in written["approaches"])
    assert {test["kind"] for test in written["tests"]} >= {"visible", "hidden", "edge"}

    body = {
        "version": written["version"],
        "any_order": False,
        "approaches": written["approaches"],
        "tests": written["tests"],
    }
    path = f"/api/v1/coding-tests/{written['id']}"
    changed = await recruiter.put(path, json=body)
    assert changed.status_code == 200, changed.text
    # It is run before it is used again.
    assert changed.json()["status"] == "checking"
    assert changed.json()["version"] == written["version"] + 1 and changed.json()["edited_by"]
    assert await audit_count(acme, "coding_tests.updated") == 1

    stale = await recruiter.put(path, json=body)
    assert stale.status_code == 409 and stale.json()["code"] == "coding-tests-changed"
    body["version"] += 1
    for args, code in (("not json", "not-json"), ('{"a": 1}', "not-a-list")):
        wrong = {**body, "tests": [{**body["tests"][0], "args": args}, *body["tests"][1:]]}
        refused = await recruiter.put(path, json=wrong)
        assert refused.status_code == 422 and refused.json()["code"] == code, refused.text
    # A set with nothing for the candidate to see isn't one.
    hidden = {**body, "tests": [t for t in body["tests"] if t["kind"] != "visible"]}
    refused = await recruiter.put(path, json=hidden)
    assert refused.status_code == 422 and refused.json()["code"] == "coding-tests-invalid"

    again = await recruiter.post(url)
    assert again.status_code == 202 and again.json()["status"] == "wanted"
    assert await audit_count(acme, "coding_tests.requested") == 1


async def test_only_a_coding_question_has_tests(recruiter: AsyncClient) -> None:
    spoken = await add_question(
        recruiter,
        text="Explain what a generator is and when you would use one.",
        type="technical",
        coding=None,
    )
    url = f"{QUESTIONS}/{spoken['id']}/coding-tests"
    assert (await recruiter.get(url)).json()["status"] == "none"
    refused = await recruiter.post(url)
    assert refused.status_code == 409 and refused.json()["code"] == "not-a-coding-question"


async def test_another_organisation_never_sees_or_changes_them(
    recruiter: AsyncClient,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    question = await add_question(recruiter)
    url = f"{QUESTIONS}/{question['id']}/coding-tests"
    kit = (await recruiter.get(url)).json()
    beta = await make_organization("Beta")
    stranger = await signed_in(beta, await make_user(beta, roles=["recruiter"]))
    assert (await stranger.get(url)).status_code == 404
    assert (await stranger.post(url)).status_code == 404
    approach = {"name": "One", "how": "One.", "time": "O(1)", "space": "O(1)", "solution": "x"}
    body = {
        "version": 0,
        "approaches": [approach],
        "tests": [{"name": "One", "kind": "visible", "args": "[[1]]", "expected": "1"}],
    }
    for kit_id in (kit["id"], str(uuid4())):
        refused = await stranger.put(f"/api/v1/coding-tests/{kit_id}", json=body)
        assert refused.status_code == 404 and refused.json()["code"] == "coding-tests-not-found"
