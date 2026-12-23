"""One search over all candidates (ADR-0125): what finds somebody, in which order, page by page,
with its filters, and only within the reader's organisation, scope and jobs."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.governance import dsr
from hirevion_core.models import CandidateSearch, Document
from hirevion_core.storage.paths import BlobPath

pytestmark = pytest.mark.db

SEARCH = "/api/v1/candidates/search"
AddPerson = Callable[..., Awaitable[UUID]]


@pytest.fixture
async def acme(make_organization: Any) -> UUID:
    return UUID(str(await make_organization("Acme")))


@pytest.fixture
async def recruiter(signed_in: Any, acme: UUID, make_user: Any) -> AsyncClient:
    client: AsyncClient = await signed_in(acme, await make_user(acme, roles=["recruiter"]))
    return client


async def new_job(client: AsyncClient, title: str = "Backend Engineer") -> UUID:
    made = await client.post("/api/v1/jobs", json={"title": title, "skills": [{"name": "SQL"}]})
    assert made.status_code == 201, made.text
    return UUID(made.json()["id"])


async def add(
    db: Database,
    org: UUID,
    job_id: UUID,
    name: str,
    *,
    resume: str = "",
    skills: tuple[str, ...] = (),
    email: str | None = None,
    phone: str | None = None,
) -> UUID:
    """A resume as the pipeline leaves it: read, and made into a candidate of the job."""
    async with db.tenant(org) as session:
        document = Document(
            organization_id=org,
            kind="resume",
            job_id=job_id,
            sha256=uuid4().hex * 2,
            text=f"{name}\n{resume}",
            status="parsed",
        )
        session.add(document)
        await session.flush()
        profile: dict[str, Any] = {
            "name": {"value": name, "quote": name},
            "skills": [{"name": skill, "quote": skill} for skill in skills],
        }
        if email:
            profile["email"] = {"value": email, "quote": email}
        if phone:
            profile["phone"] = {"value": phone, "quote": phone}
        candidate = await profiles.build(
            session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=None
        )
        return candidate.id


async def names(client: AsyncClient, words: str, **more: Any) -> list[str]:
    answer = await client.post(SEARCH, json={"words": words, **more})
    assert answer.status_code == 200, answer.text
    return [item["name"] for item in answer.json()["items"]]


async def test_a_person_is_found_by_everything_we_know_about_them(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job = await new_job(recruiter)
    await add(
        app_db,
        acme,
        job,
        "Asha Rao",
        email="asha.rao@mail.example.test",
        phone="+91 98765 43210",
        skills=("Node.js", "C++", "ASP.NET"),
        resume="Moved the billing service to event-driven Kafka/Flink pipelines in Pune.",
    )
    await add(app_db, acme, job, "Ravi Kumar", skills=("Go",), resume="Wrote C programs.")
    for words in (
        "asha",
        "ASHA rao",
        "rao ash",  # any order, and the start of a word
        "asha.rao@mail.example.test",
        "98765 43210",
        "+91-98765-43210",
        "43210",  # the last digits
        "node.js",
        "nodejs",
        "c++",
        "asp.net",
        "kafka",
        "flink",
        "asha kafka",  # one word from the name, one from the resume
        "event-driven",
    ):
        assert await names(recruiter, words) == ["Asha Rao"], words
    # Every word has to be there; short words are matched whole ("c" is not "c++").
    assert await names(recruiter, "asha golang") == []
    assert await names(recruiter, "c") == ["Ravi Kumar"]
    assert await names(recruiter, "go") == ["Ravi Kumar"]
    # Marks alone, and marks that mean something to the database, find nobody and break nothing.
    for words in ("!!", "' | '", "a:* & b", "\\", "%_%"):
        assert await names(recruiter, words) == [], words
    assert sorted(await names(recruiter, "  ")) == ["Asha Rao", "Ravi Kumar"]


async def test_people_found_by_name_come_first_and_the_others_say_where(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job = await new_job(recruiter)
    await add(app_db, acme, job, "Kafka Menon")
    await add(app_db, acme, job, "Meera Iyer", resume="Ran a Kafka cluster for payments.")
    answer = (await recruiter.post(SEARCH, json={"words": "kafka"})).json()
    assert [item["name"] for item in answer["items"]] == ["Kafka Menon", "Meera Iyer"]
    assert answer["items"][0]["excerpt"] is None
    pieces = answer["items"][1]["excerpt"]
    assert [p["text"] for p in pieces if p["hit"]] == ["Kafka"]
    assert "cluster for payments" in "".join(p["text"] for p in pieces)
    assert (answer["total"], answer["more"], answer["next_cursor"]) == (2, False, None)
    assert answer["items"][1]["applications"][0]["job_title"] == "Backend Engineer"


async def test_pages_follow_each_other_without_gaps_or_repeats(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job = await new_job(recruiter)
    everyone = {f"Person {n:02d}" for n in range(7)} | {"Python Pillai"}
    for name in sorted(everyone):
        await add(app_db, acme, job, name, resume="Wrote Python for years.")
    seen: list[str] = []
    cursor = None
    while True:
        body = {"words": "python", "limit": 3, "cursor": cursor}
        page = (await recruiter.post(SEARCH, json=body)).json()
        assert page["total"] == 8
        seen += [item["name"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen[0] == "Python Pillai"
    assert len(seen) == 8 and set(seen) == everyone
    # A cursor of another list isn't taken.
    other = (await recruiter.get("/api/v1/candidates", params={"limit": 2})).json()["next_cursor"]
    refused = await recruiter.post(SEARCH, json={"words": "python", "cursor": other})
    assert (refused.status_code, refused.json()["code"]) == (400, "invalid-cursor")


async def test_the_filters_are_about_one_and_the_same_application(
    recruiter: AsyncClient, app_db: Database, acme: UUID, admin_engine: AsyncEngine
) -> None:
    backend, data = await new_job(recruiter), await new_job(recruiter, "Data Engineer")
    asha = await add(app_db, acme, backend, "Asha Rao", email="a@x.test", skills=("Python", "SQL"))
    await add(app_db, acme, data, "Asha Rao", email="a@x.test", skills=("Python", "SQL"))
    await add(app_db, acme, backend, "Ravi Kumar", skills=("Python",))
    rounds = await recruiter.put(
        f"/api/v1/jobs/{backend}/rounds", json={"rounds": [{"name": "HR", "kind": "hr"}]}
    )
    hr = rounds.json()["rounds"][0]["id"]
    async with admin_engine.begin() as conn:
        application = await conn.scalar(
            text(
                "UPDATE applications SET hiring_status = 'rejected' "
                "WHERE candidate_id = :c AND job_id = :j RETURNING id"
            ),
            {"c": asha, "j": data},
        )
        assert application is not None
        await conn.execute(
            text("UPDATE applications SET round_id = :r WHERE candidate_id = :c AND job_id = :j"),
            {"r": UUID(hr), "c": asha, "j": backend},
        )
    assert sorted(await names(recruiter, "", job_id=str(backend))) == ["Asha Rao", "Ravi Kumar"]
    assert await names(recruiter, "", job_id=str(data), statuses=["rejected"]) == ["Asha Rao"]
    # Rejected for the other job: not a rejection for this one.
    assert await names(recruiter, "", job_id=str(backend), statuses=["rejected"]) == []
    assert await names(recruiter, "", round_id=hr) == ["Asha Rao"]
    assert await names(recruiter, "python", skills=["sql"]) == ["Asha Rao"]
    assert await names(recruiter, "", skills=["Python", "Rust"]) == []
    found = (await recruiter.post(SEARCH, json={"round_id": hr})).json()["items"][0]
    assert {a["job_title"]: a["round_name"] for a in found["applications"]} == {
        "Backend Engineer": "HR",
        "Data Engineer": None,
    }


async def test_a_resume_only_counts_for_someone_who_reaches_its_job(
    recruiter: AsyncClient,
    app_db: Database,
    acme: UUID,
    signed_in: Any,
    make_user: Any,
    admin_engine: AsyncEngine,
) -> None:
    theirs = await new_job(recruiter, "Data Engineer")
    colleague_id = await make_user(acme, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": colleague_id}
        )
    colleague = await signed_in(acme, colleague_id)
    own = await new_job(colleague, "Backend Engineer")
    # One person, two resumes: the one for the job the colleague can't see mentions Kafka.
    await add(app_db, acme, own, "Asha Rao", email="a@x.test", resume="Django and Celery.")
    await add(app_db, acme, theirs, "Asha Rao", email="a@x.test", resume="Kafka and Flink.")
    await add(app_db, acme, theirs, "Ravi Kumar", resume="Kafka as well.")
    assert sorted(await names(recruiter, "kafka")) == ["Asha Rao", "Ravi Kumar"]
    assert await names(colleague, "kafka") == []
    assert await names(colleague, "ravi") == []
    assert await names(colleague, "django") == ["Asha Rao"]
    found = (await colleague.post(SEARCH, json={"words": "asha"})).json()["items"][0]
    assert [a["job_title"] for a in found["applications"]] == ["Backend Engineer"]
    assert await names(colleague, "", job_id=str(theirs)) == []
    # Nor by counting: a filter on a job out of reach finds nobody, whatever it holds.
    counted = (await colleague.post(SEARCH, json={"job_id": str(theirs)})).json()
    assert counted["total"] == 0


async def test_another_organisation_finds_nothing_and_a_role_without_the_right_is_refused(
    recruiter: AsyncClient,
    app_db: Database,
    acme: UUID,
    signed_in: Any,
    make_user: Any,
    make_organization: Any,
) -> None:
    await add(app_db, acme, await new_job(recruiter), "Asha Rao", resume="Kafka.")
    globex = await make_organization("Globex")
    stranger = await signed_in(globex, await make_user(globex, roles=["recruiter"]))
    for words in ("asha", "kafka", ""):
        assert await names(stranger, words) == []
    auditor = await signed_in(acme, await make_user(acme, roles=["proctor"]))
    refused = await auditor.post(SEARCH, json={"words": "asha"})
    assert refused.status_code == 403


class NoFiles:
    async def delete(self, path: BlobPath) -> None: ...

    async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
        return 0


async def test_a_new_resume_changes_what_finds_them_and_erasure_leaves_no_words(
    recruiter: AsyncClient, app_db: Database, acme: UUID, make_user: Any
) -> None:
    job = await new_job(recruiter)
    first = await add(app_db, acme, job, "Asha Rao", email="a@x.test", skills=("PHP",))
    second = await add(app_db, acme, job, "Asha Menon", email="a@x.test", skills=("Rust",))
    assert first == second
    assert await names(recruiter, "menon rust") == ["Asha Menon"]
    assert await names(recruiter, "", skills=["PHP"]) == []
    async with app_db.tenant(acme) as session:
        await dsr.erase(
            session, Actor(await make_user(acme), acme, frozenset()), first, blobs=NoFiles()
        )
    async with app_db.tenant(acme) as session:
        assert await session.scalar(select(func.count()).select_from(CandidateSearch)) == 0
    assert await names(recruiter, "asha") == []


async def test_what_was_typed_is_not_logged(
    recruiter: AsyncClient, app_db: Database, acme: UUID, caplog: pytest.LogCaptureFixture
) -> None:
    await add(app_db, acme, await new_job(recruiter), "Asha Rao")
    with caplog.at_level("DEBUG", logger="hirevion"):
        assert await names(recruiter, "asha rao 98765") == []
    assert "asha" not in caplog.text.lower()
