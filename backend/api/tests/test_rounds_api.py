"""A job's own rounds over HTTP (ADR-0124): arranging them, moving people one or many at once with
a preview and a reason, what a person noted in a round, and where the round shows."""

from __future__ import annotations

import asyncio
import csv
from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.db

THREE = [
    {"name": "Round 1", "kind": "ai_interview"},
    {"name": "Round 2", "kind": "live_interview", "instructions": "Ask about the last project."},
    {"name": "HR", "kind": "hr"},
]


async def arrange(client: AsyncClient, job_id: UUID, rounds: list[dict[str, Any]]) -> Any:
    return await client.put(f"/api/v1/jobs/{job_id}/rounds", json={"rounds": rounds})


async def three_rounds(client: AsyncClient, job_id: UUID) -> list[dict[str, Any]]:
    answer = await arrange(client, job_id, THREE)
    assert answer.status_code == 200, answer.text
    return list(answer.json()["rounds"])


async def move(
    client: AsyncClient, job_id: UUID, people: list[UUID], round_id: str, **more: Any
) -> Any:
    body = {"application_ids": [str(p) for p in people], "round_id": round_id, **more}
    return await client.post(f"/api/v1/jobs/{job_id}/rounds/moves", json=body)


async def book(client: AsyncClient, application_id: UUID) -> Any:
    opens = datetime.now(UTC) + timedelta(days=2)
    return await client.post(
        "/api/v1/interviews",
        json={
            "application_id": str(application_id),
            "starts_at": opens.isoformat(),
            "expires_at": (opens + timedelta(days=1)).isoformat(),
        },
    )


async def another(admin_engine: AsyncEngine, scene: Any, make_hiring: Any, name: str) -> UUID:
    """One more candidate for the scene's job."""
    other = await make_hiring(
        scene.organization_id, recruiter_id=scene.recruiter_id, candidate_name=name
    )
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET job_id = :job WHERE id = :id"),
            {"job": scene.job_id, "id": other.application_id},
        )
    return UUID(str(other.application_id))


@pytest.fixture
async def scene(make_organization: Any, make_hiring: Any) -> Any:
    return await make_hiring(await make_organization("Acme"))


@pytest.fixture
async def recruiter(signed_in: Any, scene: Any) -> AsyncClient:
    client: AsyncClient = await signed_in(scene.organization_id, scene.recruiter_id)
    return client


async def test_rounds_are_added_renamed_swapped_and_put_away(
    recruiter: AsyncClient, scene: Any
) -> None:
    before = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/rounds")).json()
    assert before["rounds"] == [] and before["unplaced"] == 1
    assert [r["name"] for r in before["suggested"]] == ["Round 1", "Round 2", "HR"]

    first, second, hr = await three_rounds(recruiter, scene.job_id)
    # Two rounds swap their names and places, one is added, and HR is put away.
    answer = await arrange(
        recruiter,
        scene.job_id,
        [
            {"id": second["id"], "name": "Round 1", "kind": "live_interview"},
            {
                "id": first["id"],
                "name": "Round 2",
                "kind": "ai_interview",
                "owner_id": str(scene.recruiter_id),
                "interview_template_id": str(scene.template_id),
            },
            {"name": "Offer talk", "kind": "other"},
        ],
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [(r["position"], r["name"]) for r in body["rounds"]] == [
        (1, "Round 1"),
        (2, "Round 2"),
        (3, "Offer talk"),
    ]
    assert body["rounds"][0]["id"] == second["id"]
    assert body["rounds"][1]["owner_name"] and body["rounds"][1]["interview_template_name"]
    assert [r["id"] for r in body["archived"]] == [hr["id"]]
    assert body["suggested"] == []


@pytest.mark.parametrize(
    ("rounds", "code"),
    [
        ([{"name": " ", "kind": "hr"}], "invalid-name"),
        ([{"name": "HR", "kind": "hr"}, {"name": "hr ", "kind": "hr"}], "duplicate-round"),
        ([{"name": f"R{n}", "kind": "other"} for n in range(13)], "too-many-rounds"),
        (
            [{"name": "HR", "kind": "hr", "owner_id": "0190b5a0-0000-7000-8000-000000000001"}],
            "invalid-user",
        ),
        (
            [
                {
                    "name": "AI",
                    "kind": "ai_interview",
                    "interview_template_id": "0190b5a0-0000-7000-8000-000000000001",
                }
            ],
            "template-unavailable",
        ),
    ],
)
async def test_what_cant_be_a_round_is_refused_with_the_field(
    recruiter: AsyncClient, scene: Any, rounds: list[dict[str, Any]], code: str
) -> None:
    answer = await arrange(recruiter, scene.job_id, rounds)
    assert (answer.status_code, answer.json()["code"]) == (422, code)
    assert (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/rounds")).json()["rounds"] == []


async def test_many_are_moved_at_once_after_a_preview_and_each_has_a_history(
    recruiter: AsyncClient, scene: Any, admin_engine: AsyncEngine, make_hiring: Any
) -> None:
    first, second, _ = await three_rounds(recruiter, scene.job_id)
    decided = await another(admin_engine, scene, make_hiring, "Decided Person")
    busy = await another(admin_engine, scene, make_hiring, "Busy Person")
    early = await another(admin_engine, scene, make_hiring, "Booked Before")
    assert (await book(recruiter, early)).status_code == 201
    await move(recruiter, scene.job_id, [busy], first["id"], reason="Start")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET hiring_status = 'rejected' WHERE id = :id"),
            {"id": decided},
        )
    booked = await book(recruiter, busy)
    assert booked.status_code == 201, booked.text
    people = [scene.application_id, decided, busy, early]

    hiring_url = f"/api/v1/applications/{scene.application_id}/hiring"
    status = (await recruiter.get(hiring_url)).json()["status"]

    preview = await move(recruiter, scene.job_id, people, second["id"], preview=True)
    assert preview.status_code == 200, preview.text
    assert [m["application_id"] for m in preview.json()["moved"]] == [
        str(scene.application_id),
        str(early),
    ]
    assert {s["name"]: s["code"] for s in preview.json()["skipped"]} == {
        "Decided Person": "decided",
        "Busy Person": "interview-active",
    }
    history = f"/api/v1/applications/{scene.application_id}/rounds"
    assert (await recruiter.get(history)).json()["current"] is None  # a preview moves nobody

    refused = await move(recruiter, scene.job_id, people, second["id"], reason="  ")
    assert (refused.status_code, refused.json()["code"]) == (422, "reason-required")

    done = await move(recruiter, scene.job_id, people, second["id"], reason="Good first round")
    assert done.json() == preview.json()
    again = await move(recruiter, scene.job_id, people[:1], first["id"], reason="Needs a retake")
    assert again.status_code == 200
    seen = (await recruiter.get(history)).json()
    assert seen["current"]["name"] == "Round 1"
    assert [(m["from_round"], m["to_round"], m["reason"]) for m in seen["moves"]] == [
        ("Round 2", "Round 1", "Needs a retake"),
        (None, "Round 2", "Good first round"),
    ]
    assert all(m["actor_name"] for m in seen["moves"])
    # The nine statuses are untouched: a round is where someone stands, not a decision.
    assert (await recruiter.get(hiring_url)).json()["status"] == status


async def test_a_round_with_undecided_people_cant_be_put_away(
    recruiter: AsyncClient, scene: Any, admin_engine: AsyncEngine
) -> None:
    first, second, hr = await three_rounds(recruiter, scene.job_id)
    await move(recruiter, scene.job_id, [scene.application_id], first["id"], reason="Start")
    without = [{k: r[k] for k in ("id", "name", "kind")} for r in (second, hr)]
    refused = await arrange(recruiter, scene.job_id, without)
    assert (refused.status_code, refused.json()["code"]) == (409, "round-in-use")
    shown = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/rounds")).json()
    assert (shown["rounds"][0]["name"], shown["rounds"][0]["waiting"]) == ("Round 1", 1)
    # Once decided about, the person no longer holds the round open.
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET hiring_status = 'rejected' WHERE id = :id"),
            {"id": scene.application_id},
        )
    allowed = await arrange(recruiter, scene.job_id, without)
    assert allowed.status_code == 200
    put_away = allowed.json()["archived"][0]
    assert (put_away["name"], put_away["decided"]) == ("Round 1", 1)
    into_it = await move(
        recruiter, scene.job_id, [scene.application_id], first["id"], reason="Back"
    )
    assert (into_it.status_code, into_it.json()["code"]) == (409, "round-archived")


async def test_an_owner_who_left_doesnt_stop_the_rest_from_changing(
    recruiter: AsyncClient, scene: Any, make_user: Any, admin_engine: AsyncEngine
) -> None:
    owner = await make_user(scene.organization_id, roles=["recruiter"])
    made = await arrange(recruiter, scene.job_id, [{**THREE[1], "owner_id": str(owner)}])
    async with admin_engine.begin() as conn:
        await conn.execute(text("UPDATE users SET status = 'disabled' WHERE id = :u"), {"u": owner})
    kept = made.json()["rounds"][0]
    change = {"id": kept["id"], "name": "Panel", "kind": "live_interview", "owner_id": str(owner)}
    renamed = await arrange(recruiter, scene.job_id, [change])
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["rounds"][0]["name"] == "Panel"
    # Naming them for another round is refused.
    again = await arrange(
        recruiter, scene.job_id, [{"name": "HR", "kind": "hr", "owner_id": str(owner)}]
    )
    assert (again.status_code, again.json()["code"]) == (422, "invalid-user")


async def test_two_people_moving_the_same_candidate_leave_one_clean_history(
    recruiter: AsyncClient, scene: Any
) -> None:
    first, second, hr = await three_rounds(recruiter, scene.job_id)
    answers = await asyncio.gather(
        *(
            move(recruiter, scene.job_id, [scene.application_id], r["id"], reason="At once")
            for r in (first, second, hr, second)
        )
    )
    assert {a.status_code for a in answers} == {200}
    seen = (await recruiter.get(f"/api/v1/applications/{scene.application_id}/rounds")).json()
    moves = list(reversed(seen["moves"]))
    # Each move starts where the one before it ended.
    assert moves[0]["from_round"] is None
    assert [m["from_round"] for m in moves[1:]] == [m["to_round"] for m in moves[:-1]]
    assert seen["current"]["name"] == moves[-1]["to_round"]


async def test_the_owner_of_a_round_writes_what_they_saw_and_it_moves_nobody(
    recruiter: AsyncClient, scene: Any, signed_in: Any, make_user: Any
) -> None:
    owner_id = await make_user(scene.organization_id, roles=["recruiter"])
    first, second, hr = (
        await arrange(
            recruiter, scene.job_id, [THREE[0], {**THREE[1], "owner_id": str(owner_id)}, THREE[2]]
        )
    ).json()["rounds"]
    notes = f"/api/v1/applications/{scene.application_id}/rounds/notes"
    note = {
        "recommendation": "hire",
        "ratings": {"technical": 4},
        "rationale": "Clear about trade-offs.",
    }
    # In no round, and in an AI interview round, there is nothing for a person to note here.
    assert (await recruiter.post(notes, json=note)).status_code == 403
    await move(recruiter, scene.job_id, [scene.application_id], first["id"], reason="Start")
    assert (await recruiter.post(notes, json=note)).status_code == 403
    await move(recruiter, scene.job_id, [scene.application_id], second["id"], reason="Passed")
    written = await recruiter.post(notes, json=note)
    assert written.status_code == 201, written.text
    body = written.json()
    assert body["current"]["name"] == "Round 2" and body["can_note"] is True
    assert [(n["round_name"], n["recommendation"], n["ratings"]) for n in body["notes"]] == [
        ("Round 2", "hire", {"technical": 4})
    ]
    # The same person's word on another round stands beside it, not over it.
    await move(recruiter, scene.job_id, [scene.application_id], hr["id"], reason="Next")
    await recruiter.post(notes, json={**note, "recommendation": "no_hire", "ratings": {}})
    hiring = (await recruiter.get(f"/api/v1/applications/{scene.application_id}/hiring")).json()
    assert [i["recommendation"] for i in hiring["inputs"]] == ["no_hire", "hire"]


async def test_a_new_job_starts_with_the_organisations_rounds(
    scene: Any, recruiter: AsyncClient, signed_in: Any, make_user: Any
) -> None:
    admin = await signed_in(
        scene.organization_id, await make_user(scene.organization_id, roles=["org_admin"])
    )
    assert (await recruiter.get("/api/v1/hiring-rounds/defaults")).json() == {"rounds": []}
    body = {"rounds": THREE[1:]}
    assert (await recruiter.put("/api/v1/hiring-rounds/defaults", json=body)).status_code == 403
    saved = await admin.put("/api/v1/hiring-rounds/defaults", json=body)
    assert [r["name"] for r in saved.json()["rounds"]] == ["Round 2", "HR"]
    made = await recruiter.post(
        "/api/v1/jobs", json={"title": "Data Engineer", "skills": [{"name": "SQL"}]}
    )
    rounds = (await recruiter.get(f"/api/v1/jobs/{made.json()['id']}/rounds")).json()["rounds"]
    assert [r["name"] for r in rounds] == ["Round 2", "HR"]
    assert rounds[0]["instructions"] == "Ask about the last project."
    # The job that was there keeps what it had.
    assert (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/rounds")).json()["rounds"] == []


async def test_shortlisting_starts_the_first_round_and_the_ranking_can_be_read_by_round(
    recruiter: AsyncClient,
    scene: Any,
    admin_engine: AsyncEngine,
    make_hiring: Any,
    make_user: Any,
    signed_in: Any,
) -> None:
    first, second, _ = await three_rounds(recruiter, scene.job_id)
    other = await another(admin_engine, scene, make_hiring, "Ravi Kumar")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET stage = 'screened', rank = 1 WHERE id = :id"),
            {"id": scene.application_id},
        )
        await conn.execute(text("UPDATE applications SET rank = 2 WHERE id = :id"), {"id": other})
    acted = await recruiter.post(
        f"/api/v1/jobs/{scene.job_id}/applications/actions",
        json={
            "action": "shortlist",
            "application_ids": [str(scene.application_id)],
            "reason": "Strong SQL",
        },
    )
    assert acted.status_code == 200, acted.text
    seen = (await recruiter.get(f"/api/v1/applications/{scene.application_id}/rounds")).json()
    assert (seen["current"]["name"], seen["moves"][0]["reason"]) == ("Round 1", "Strong SQL")

    results = f"/api/v1/jobs/{scene.job_id}/screening-results"

    async def people(round_id: str) -> list[str]:
        page = (await recruiter.get(results, params={"round": round_id})).json()
        return [item["application_id"] for item in page["items"]]

    assert await people(first["id"]) == [str(scene.application_id)]
    assert await people(second["id"]) == []
    assert await people("none") == [str(other)]
    everyone = (await recruiter.get(results)).json()["items"]
    assert {i["application_id"]: i["round_id"] for i in everyone} == {
        str(scene.application_id): first["id"],
        str(other): None,
    }
    export = await recruiter.get(f"{results}/export")
    assert export.status_code == 200, export.text
    rows = list(csv.DictReader(StringIO(export.text.lstrip("\ufeff"))))
    assert sorted(row["Round"] for row in rows) == ["", "Round 1"]


async def test_an_interview_is_held_for_its_round_with_the_rounds_set_up(
    recruiter: AsyncClient, scene: Any, make_hiring: Any, admin_engine: AsyncEngine
) -> None:
    template = (
        await make_hiring(scene.organization_id, recruiter_id=scene.recruiter_id)
    ).template_id
    first, *_ = (
        await arrange(
            recruiter,
            scene.job_id,
            [{**THREE[0], "interview_template_id": str(template)}, *THREE[1:]],
        )
    ).json()["rounds"]
    await move(recruiter, scene.job_id, [scene.application_id], first["id"], reason="Start")
    booked = await book(recruiter, scene.application_id)
    assert booked.status_code == 201, booked.text
    async with admin_engine.begin() as conn:
        row = (
            await conn.execute(
                text("SELECT round_id, template_id FROM interviews WHERE application_id = :a"),
                {"a": scene.application_id},
            )
        ).one()
    assert (str(row.round_id), row.template_id) == (first["id"], template)


async def test_another_organisation_and_an_unassigned_reader_see_nothing(
    recruiter: AsyncClient,
    scene: Any,
    signed_in: Any,
    make_user: Any,
    make_organization: Any,
    make_hiring: Any,
    admin_engine: AsyncEngine,
) -> None:
    first, *_ = await three_rounds(recruiter, scene.job_id)
    elsewhere = await make_hiring(await make_organization("Globex"))
    stranger = await signed_in(elsewhere.organization_id, elsewhere.recruiter_id)
    for path in (
        f"/api/v1/jobs/{scene.job_id}/rounds",
        f"/api/v1/applications/{scene.application_id}/rounds",
    ):
        assert (await stranger.get(path)).status_code == 404
    assert (await arrange(stranger, scene.job_id, THREE)).status_code == 404
    # Their own candidate can't be put into someone else's round, nor ours into theirs.
    theirs = await move(
        stranger, elsewhere.job_id, [elsewhere.application_id], first["id"], reason="x"
    )
    assert (theirs.status_code, theirs.json()["code"]) == (404, "round-not-found")
    ours = await move(recruiter, scene.job_id, [elsewhere.application_id], first["id"], reason="x")
    assert (ours.status_code, ours.json()["code"]) == (404, "application-not-found")
    # A colleague limited to their own jobs can't reach its rounds either.
    colleague_id = await make_user(scene.organization_id, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": colleague_id}
        )
    colleague = await signed_in(scene.organization_id, colleague_id)
    assert (await colleague.get(f"/api/v1/jobs/{scene.job_id}/rounds")).status_code == 404
    refused = await move(colleague, scene.job_id, [scene.application_id], first["id"], reason="x")
    assert refused.status_code == 404
