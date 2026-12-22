"""A recruiter's review of an interview's questions over HTTP (C9, Q64; ADR-0108): reading them
with where they come from, rewording, replacing, removing, adding, reordering and approving,
each against the version they read, before the interview starts, by those who may schedule it."""

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiUnavailable, ChatMessage
from hirevion_core.db.session import Database
from hirevion_core.interviews import plan as plans
from hirevion_core.interviews import quality
from hirevion_core.interviews.plan import give_up_plan, write_plan
from hirevion_core.models import Interview, InterviewQuestionPlan

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime.now(UTC).replace(microsecond=0)
OWN = "How would you find out why one endpoint is slow only when traffic doubles?"


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter_id(acme: UUID, make_user) -> UUID:
    return UUID(str(await make_user(acme, roles=["recruiter"])))


@pytest.fixture
async def recruiter(signed_in, acme: UUID, recruiter_id: UUID) -> AsyncClient:
    return await signed_in(acme, recruiter_id)


@pytest.fixture
def ai(api: FastAPI, app_db: Database) -> AiServices:
    services = build_ai(AiSettings(profile="mock"), app_db)
    api.state.ai = services
    return services


class Plan:
    """One interview's questions, as its recruiter works on them."""

    def __init__(self, client: AsyncClient, organization_id: UUID, interview: dict[str, Any]):
        self.client, self.organization_id, self.interview = client, organization_id, interview
        self.url = f"/api/v1/interviews/{interview['id']}/question-plan"
        self.body: dict[str, Any] = {}

    async def read(self) -> dict[str, Any]:
        response = await self.client.get(self.url)
        assert response.status_code == 200, response.text
        self.body = response.json()
        return self.body

    async def send(self, method: str, path: str = "", *, ok: int = 200, **body: Any) -> Any:
        """Sends a change against the version last read; keeps the answer when it succeeds."""
        body.setdefault("version", self.body["version"])
        kwargs: dict[str, Any] = {"params": body} if method == "DELETE" else {"json": body}
        response = await self.client.request(method, f"{self.url}{path}", **kwargs)
        assert response.status_code == ok, response.text
        if response.is_success:
            self.body = response.json()
        return response.json()

    def keys(self, skill: str) -> list[str]:
        return [q["key"] for q in self.body["questions"] if q["skill"] == skill]

    def question(self, key: str) -> dict[str, Any]:
        return next(dict(q) for q in self.body["questions"] if q["key"] == key)


MakePlan = Callable[..., Awaitable[Plan]]


@pytest.fixture
def make_plan(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring: Any,
    app_db: Database,
    ai: AiServices,
) -> MakePlan:
    async def make(**extra: Any) -> Plan:
        hiring = await make_hiring(acme, recruiter_id=recruiter_id)
        created = await recruiter.post(
            "/api/v1/interviews",
            json={
                "application_id": str(hiring.application_id),
                "template_id": str(hiring.template_id),
                "starts_at": (NOW + timedelta(days=2)).isoformat(),
                "expires_at": (NOW + timedelta(days=3)).isoformat(),
                **extra,
            },
        )
        assert created.status_code == 201, created.text
        plan = Plan(recruiter, acme, created.json())
        async with app_db.tenant(acme) as session:
            interview = await session.get_one(Interview, UUID(created.json()["id"]))
            await write_plan(session, ai, interview)
        await plan.read()
        return plan

    return make


async def stored(app_db: Database, plan: Plan) -> InterviewQuestionPlan:
    async with app_db.tenant(plan.organization_id) as session:
        return await session.get_one(InterviewQuestionPlan, UUID(plan.interview["id"]))


async def test_a_recruiter_rewords_a_question_and_hears_what_the_gate_thinks(
    make_plan: MakePlan, acme: UUID, app_db: Database, audit_count
) -> None:
    plan = await make_plan()
    assert plan.body["can_edit"] is True and plan.body["approval"] == "not_needed"
    [key, other, *_] = plan.keys("Python")
    before = plan.question(key)

    # The same question in slightly other words keeps what it expects and its follow-ups.
    await plan.send("PATCH", f"/questions/{key}", text=before["text"].replace("handle", "manage"))
    after = plan.question(key)
    assert after["edited"] is True and after["warnings"] == [] and after["checked"] == "full"
    assert after["expected_concepts"] == before["expected_concepts"]
    assert after["follow_ups"] == before["follow_ups"] and after["source"] == "generated"
    assert plan.body["version"] == 2

    # Another question under the same key doesn't, and the recruiter is asked for new points.
    await plan.send("PATCH", f"/questions/{key}", text="Do you know Python?")
    after = plan.question(key)
    assert after["source"] == "recruiter" and after["reason"]["code"] == "recruiter"
    assert after["expected_concepts"] == [] and after["follow_ups"] == []
    assert {w["code"] for w in after["warnings"]} == {"length", "yes_no", "no_expected_points"}
    await plan.send(
        "PATCH",
        f"/questions/{key}",
        text=OWN,
        expected_concepts=["profiling", "connection pool"],
        follow_ups={"strong": "And if the database is the slow part?"},
    )
    after = plan.question(key)
    assert after["warnings"] == [] and after["expected_concepts"] == [
        "profiling",
        "connection pool",
    ]
    assert after["follow_ups"] == [
        {"when": "strong", "prompt": "And if the database is the slow part?"}
    ]

    # Asking again what another question asks is only pointed out.
    await plan.send("PATCH", f"/questions/{other}", text=OWN)
    assert "duplicate" in {w["code"] for w in plan.question(other)["warnings"]}

    row = await stored(app_db, plan)
    assert [edit["action"] for edit in row.edits] == ["edited"] * 4
    assert row.edits[0]["before"]["text"] == before["text"] and row.edits[0]["key"] == key
    assert await audit_count(acme, "interview_questions.edited") == 4


async def test_nothing_a_decision_may_not_use_can_be_asked(make_plan: MakePlan) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")
    refused = await plan.send(
        "PATCH", f"/questions/{key}", ok=422, text="How old are you, and are you married?"
    )
    assert refused["code"] == "question-not-allowed"
    refused = await plan.send(
        "PATCH", f"/questions/{key}", ok=422, follow_ups={"weak": "Are you pregnant?"}
    )
    assert refused["code"] == "question-not-allowed"
    refused = await plan.send(
        "POST", "/questions", ok=422, skill="Python", text="Which religion do you follow at home?"
    )
    assert refused["code"] == "question-not-allowed"
    assert (await plan.read())["version"] == 1


async def test_the_critic_refuses_a_protected_topic_the_rules_cant_see(
    make_plan: MakePlan, ai: AiServices
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")
    ai.llm.scripted[quality.PURPOSE] = {  # type: ignore[attr-defined]
        "verdicts": [{"number": 1, "problems": ["protected"], "reason": "It asks about a school"}]
    }
    body = await plan.send("PATCH", f"/questions/{key}", ok=422, text=OWN)
    assert body["code"] == "question-not-allowed"


async def test_the_rules_judge_alone_when_the_ai_is_down(
    make_plan: MakePlan, ai: AiServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")

    async def down(*_args: Any, **_kwargs: Any) -> Any:
        raise AiUnavailable("down")

    monkeypatch.setattr(ai.llm, "complete", down)
    monkeypatch.setattr(ai.embeddings, "embed", down)
    await plan.send("PATCH", f"/questions/{key}", text=OWN, expected_concepts=["profiling"])
    assert plan.question(key)["checked"] == "rules"
    # A replacement can't be written without it, and says so.
    refused = await plan.send("POST", f"/questions/{key}/replacement", ok=503)
    assert refused["code"] == "ai-unavailable"


async def test_a_change_to_questions_someone_else_changed_is_refused(make_plan: MakePlan) -> None:
    plan = await make_plan()
    [key, other, *_] = plan.keys("Python")
    await plan.send("DELETE", f"/questions/{other}")
    assert plan.body["version"] == 2
    for method, path, body in (
        ("PATCH", f"/questions/{key}", {"text": OWN}),
        ("DELETE", f"/questions/{key}", {}),
        ("POST", f"/questions/{key}/replacement", {}),
        ("POST", "/questions", {"skill": "Python", "text": OWN}),
        ("PUT", "/order", {"skill": "Python", "keys": [key]}),
        ("POST", "/approval", {}),
    ):
        refused = await plan.send(method, path, ok=409, **{**body, "version": 1})
        assert refused["code"] == "plan-changed", (method, path)
    missing = await plan.send("PATCH", f"/questions/{other}", ok=404, text=OWN)
    assert missing["code"] == "question-not-found"


async def test_a_question_is_replaced_by_the_ai_or_from_the_library(
    make_plan: MakePlan, recruiter: AsyncClient, app_db: Database, acme: UUID, audit_count
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")
    before = plan.question(key)
    await plan.send("POST", f"/questions/{key}/replacement")
    [new] = [q for q in plan.body["questions"] if q["key"] not in {key, *_}
             and q["skill"] == "Python"]  # fmt: skip
    assert new["difficulty"] == before["difficulty"] and new["text"] != before["text"]
    assert new["checked"] == "full" and len(new["follow_ups"]) == 3
    assert plan.keys("Python")[0] == new["key"]  # it takes the old one's place

    made = await recruiter.post(
        "/api/v1/questions",
        json={
            "text": "What does a context manager guarantee when an exception is raised?",
            "skill_name": "Python",
            "difficulty": "hard",
            "type": "technical",
            "follow_up_rules": [{"when": "weak", "prompt": "What does `with open(...)` do?"}],
        },
    )
    question_id = made.json()["id"]
    await plan.send("POST", f"/questions/{new['key']}/replacement", library_question_id=question_id)
    picked = plan.question(f"q:{question_id}:1")
    assert picked["source"] == "library" and picked["reason"]["code"] == "library"
    assert picked["follow_ups"][0]["when"] == "weak" and picked["warnings"] == []
    # The same one can't be asked twice.
    again = await plan.send(
        "POST",
        "/questions",
        ok=422,
        library_question_id=question_id,
    )
    assert again["code"] == "already-in-interview"
    # Neither a draft, nor another skill's.
    draft = await recruiter.post(
        "/api/v1/questions",
        json={
            "text": "How would you test a Python retry decorator?",
            "skill_name": "Python",
            "difficulty": "easy",
            "type": "technical",
            "status": "draft",
        },
    )
    cobol = await recruiter.post(
        "/api/v1/questions",
        json={
            "text": "How does a COBOL copybook help two programs agree on a record?",
            "skill_name": "COBOL",
            "difficulty": "easy",
            "type": "technical",
        },
    )
    for other, code in ((draft, "question-not-usable"), (cobol, "unknown-skill")):
        refused = await plan.send(
            "POST", "/questions", ok=422, library_question_id=other.json()["id"]
        )
        assert refused["code"] == code
    row = await stored(app_db, plan)
    assert [e["action"] for e in row.edits] == ["replaced", "replaced"]
    assert await audit_count(acme, "interview_questions.replaced") == 2


async def test_a_replacement_no_better_than_the_old_is_not_used(
    make_plan: MakePlan, ai: AiServices
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")

    def closed(messages: Sequence[ChatMessage]) -> Any:
        return {
            "questions": [
                {
                    "text": "Do you like working with Python on large services?",
                    "concept": "Taste",
                    "difficulty": plan.question(key)["difficulty"],
                    "type": "technical",
                    "expected_concepts": [],
                }
            ]
        }

    ai.llm.scripted[plans.PURPOSE] = closed  # type: ignore[attr-defined]
    refused = await plan.send("POST", f"/questions/{key}/replacement", ok=409)
    assert refused["code"] == "no-replacement"
    assert (await plan.read())["version"] == 1


async def test_a_required_skill_keeps_a_question(make_plan: MakePlan) -> None:
    plan = await make_plan()
    keys = plan.keys("Python")
    for key in keys[:-1]:
        await plan.send("DELETE", f"/questions/{key}")
    refused = await plan.send("DELETE", f"/questions/{keys[-1]}", ok=422)
    assert refused["code"] == "last-question"
    # Their own question may take over.
    await plan.send("POST", "/questions", ok=201, skill="python", text=OWN, difficulty="hard")
    await plan.send("DELETE", f"/questions/{keys[-1]}")
    [left] = plan.keys("Python")
    mine = plan.question(left)
    assert mine["added"] and mine["source"] == "recruiter" and mine["text"] == OWN
    assert left not in keys  # a key is never used twice, so an old edit can't be mistaken


async def test_adding_the_same_question_twice_by_mistake_adds_one(make_plan: MakePlan) -> None:
    plan = await make_plan()
    count = len(plan.body["questions"])
    body = {"version": 1, "skill": "Python", "text": OWN}
    headers = {"Idempotency-Key": f"add-{uuid4()}"}
    first = await plan.client.post(f"{plan.url}/questions", json=body, headers=headers)
    second = await plan.client.post(f"{plan.url}/questions", json=body, headers=headers)
    assert first.status_code == second.status_code == 201 and first.json() == second.json()
    assert len((await plan.read())["questions"]) == count + 1
    nothing = await plan.client.post(f"{plan.url}/questions", json={"version": 2})
    assert nothing.status_code == 422


async def test_a_skills_questions_are_put_in_order(make_plan: MakePlan) -> None:
    plan = await make_plan()
    keys = plan.keys("Python")
    others = [q["key"] for q in plan.body["questions"] if q["key"] not in keys]
    await plan.send("PUT", "/order", skill="Python", keys=keys[::-1])
    assert plan.keys("Python") == keys[::-1]
    assert [q["key"] for q in plan.body["questions"] if q["key"] not in keys] == others
    for wrong in (keys[:-1], [*keys, keys[0]], [*keys[:-1], others[0]] if others else ["x"]):
        refused = await plan.send("PUT", "/order", ok=422, skill="Python", keys=wrong)
        assert refused["code"] == "invalid-order"


async def test_the_coding_task_is_replaced_and_never_removed(make_plan: MakePlan) -> None:
    coding = {"enabled": True, "languages": ["java", "go"], "minutes": 15, "difficulty": "easy"}
    plan = await make_plan(coding=coding)
    [task] = [q for q in plan.body["questions"] if q["type"] == "coding"]
    assert task["languages"] == ["java", "go"] and task["reason"]["code"].startswith("coding")
    refused = await plan.send("DELETE", f"/questions/{task['key']}", ok=422)
    assert refused["code"] == "coding-question-needed"
    # The mock writes one task only, so another is refused rather than asked twice.
    refused = await plan.send("POST", f"/questions/{task['key']}/replacement", ok=409)
    assert refused["code"] == "no-replacement"
    library = await plan.client.post(
        "/api/v1/questions",
        json={
            "text": "Write rotate(values, k) that rotates a list to the right by k places.",
            "skill_name": "Python",
            "difficulty": "easy",
            "type": "coding",
            "coding": {"languages": ["python", "java"]},
        },
    )
    await plan.send(
        "POST",
        f"/questions/{task['key']}/replacement",
        library_question_id=library.json()["id"],
    )
    [task] = [q for q in plan.body["questions"] if q["type"] == "coding"]
    assert task["languages"] == ["java"] and task["source"] == "library"


async def test_only_before_the_interview_starts(
    make_plan: MakePlan, admin_engine: AsyncEngine
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'in_progress' WHERE id = :id"),
            {"id": plan.interview["id"]},
        )
    refused = await plan.send("PATCH", f"/questions/{key}", ok=409, text=OWN)
    assert refused["code"] == "questions-locked"
    assert (await plan.read())["can_edit"] is False


async def test_only_those_who_may_schedule_it(
    make_plan: MakePlan,
    signed_in,
    acme: UUID,
    make_user,
    make_organization: MakeOrganization,
) -> None:
    plan = await make_plan()
    [key, *_] = plan.keys("Python")
    manager = await signed_in(acme, await make_user(acme, roles=["hiring_manager"]))
    refused = await manager.patch(f"{plan.url}/questions/{key}", json={"version": 1, "text": OWN})
    assert refused.status_code == 403
    globex = await make_organization("Globex")
    outsider = await signed_in(globex, await make_user(globex, roles=["recruiter"]))
    for response in (
        await outsider.get(plan.url),
        await outsider.patch(f"{plan.url}/questions/{key}", json={"version": 1, "text": OWN}),
        await outsider.delete(f"{plan.url}/questions/{key}", params={"version": 1}),
        await outsider.post(f"{plan.url}/approval", json={"version": 1}),
    ):
        assert response.status_code == 404, response.text


# Approval


async def require_approval(signed_in, acme: UUID, make_user) -> None:
    admin = await signed_in(acme, await make_user(acme, roles=["org_admin"]))
    saved = await admin.put("/api/v1/interview-defaults", json={"plan_approval": True})
    assert saved.status_code == 200 and saved.json()["plan_approval"] is True


async def test_with_approval_on_the_invitation_waits_for_it(
    make_plan: MakePlan, signed_in, acme: UUID, make_user, audit_count
) -> None:
    await require_approval(signed_in, acme, make_user)
    plan = await make_plan()
    interview = f"/api/v1/interviews/{plan.interview['id']}"
    assert plan.interview["status"] == "scheduled"
    assert plan.interview["questions_approval"] == "waiting"
    assert plan.interview["events"][-1]["action"] == "invitation.held"
    assert plan.body["approval"] == "waiting" and plan.body["invitation_waits"] is True
    refused = await plan.client.post(f"{interview}/invitation")
    assert refused.status_code == 409 and refused.json()["code"] == "questions-not-approved"

    await plan.send("POST", "/approval")
    assert plan.body["approval"] == "approved" and plan.body["invitation_waits"] is False
    assert plan.body["approved_by"]["id"] and plan.body["approved_at"]
    shown = (await plan.client.get(interview)).json()
    assert shown["status"] == "invited" and shown["questions_approval"] == "approved"
    assert [i["kind"] for i in shown["invitations"]] == ["invitation"]
    actions = [event["action"] for event in shown["events"]]
    assert actions[-2:] == ["questions.approved", "invited"]
    # Again changes nothing: one approval, one invitation.
    await plan.send("POST", "/approval")
    assert await audit_count(acme, "interview.questions.approved") == 1

    # A later change shows, and never takes the candidate's invitation away.
    [key, *_] = plan.keys("Python")
    await plan.send("DELETE", f"/questions/{key}")
    assert plan.body["approval"] == "changed" and plan.body["invitation_waits"] is False
    resent = await plan.client.post(f"{interview}/invitation")
    assert resent.status_code == 200 and resent.json()["questions_approval"] == "changed"
    listed = (await plan.client.get("/api/v1/interviews")).json()["items"]
    assert [i["questions_approval"] for i in listed] == ["changed"]


async def test_an_interview_scheduled_without_an_invitation_isnt_sent_by_approving(
    make_plan: MakePlan, signed_in, acme: UUID, make_user
) -> None:
    await require_approval(signed_in, acme, make_user)
    plan = await make_plan(invite=False)
    await plan.send("POST", "/approval")
    interview = f"/api/v1/interviews/{plan.interview['id']}"
    assert (await plan.client.get(interview)).json()["status"] == "scheduled"
    assert (await plan.client.post(f"{interview}/invitation")).json()["status"] == "invited"


async def test_an_expired_interview_nobody_was_invited_to_waits_for_approval_as_well(
    make_plan: MakePlan, signed_in, acme: UUID, make_user, admin_engine: AsyncEngine
) -> None:
    await require_approval(signed_in, acme, make_user)
    plan = await make_plan()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'expired', ended_at = now() WHERE id = :id"),
            {"id": plan.interview["id"]},
        )
    interview = f"/api/v1/interviews/{plan.interview['id']}"
    window = {
        "starts_at": (NOW + timedelta(days=4)).isoformat(),
        "expires_at": (NOW + timedelta(days=5)).isoformat(),
    }
    refused = await plan.client.post(f"{interview}/reschedule", json=window)
    assert refused.status_code == 409 and refused.json()["code"] == "questions-not-approved"
    # Its questions can still be approved, and then it can be given a new window.
    await plan.send("POST", "/approval")
    moved = await plan.client.post(f"{interview}/reschedule", json=window)
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "invited"


async def test_questions_that_couldnt_be_prepared_are_asked_for_again(
    make_plan: MakePlan, app_db: Database, acme: UUID, admin_engine: AsyncEngine, audit_count
) -> None:
    plan = await make_plan()
    ready = await plan.client.post(f"{plan.url}/retry")
    assert ready.status_code == 409 and ready.json()["code"] == "plan-not-failed"
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM interview_question_plans WHERE interview_id = :id"),
            {"id": plan.interview["id"]},
        )
    await give_up_plan(app_db, acme, {"interview_id": plan.interview["id"]})
    assert (await plan.read())["status"] == "failed" and plan.body["can_edit"] is False
    refused = await plan.send("POST", "/approval", ok=409, version=1)
    assert refused["code"] == "plan-failed"
    asked = await plan.client.post(f"{plan.url}/retry")
    assert asked.status_code == 202, asked.text
    async with admin_engine.connect() as conn:
        queued = await conn.scalar(
            text(
                "SELECT count(*) FROM outbox_events WHERE topic = 'interview.plan' "
                "AND payload->>'interview_id' = :id"
            ),
            {"id": plan.interview["id"]},
        )
    assert queued == 2
    assert await audit_count(acme, "interview_questions.asked_again") == 1
