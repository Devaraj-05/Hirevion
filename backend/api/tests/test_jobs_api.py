"""Jobs, job descriptions and skills over HTTP (SP-04a Task 6). Who may call each route is the
authorisation matrix's job; these check what the routes do."""

from collections.abc import Awaitable, Callable, Sequence
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM, MockOCR
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.jobs import jobs
from hirevion_core.models import Department, Document, Team
from hirevion_core.storage.paths import BlobPath

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

JD = (
    "Senior Python Engineer\n\nResponsibilities\n- Design and build REST APIs\n\n"
    "Requirements\n- 5+ years of Python\n- Experience with Kubernetes\n"
)
EXTRACTION: dict[str, Any] = {
    "title": "Senior Python Engineer",
    "required_skills": [
        {"name": "py", "quote": "5+ years of Python"},
        {"name": "Rust", "quote": "deep Rust expertise"},
    ],
    "preferred_skills": [],
    "experience_min": 5,
    "experience_max": None,
    "responsibilities": [
        {"text": "Design and build REST APIs", "quote": "Design and build REST APIs"}
    ],
    "qualifications": [],
    "domain": [],
    "location": None,
    "work_model": None,
}


class MemoryBlobs:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put(self, path: BlobPath, data: bytes, content_type: str) -> None:
        self.blobs[str(path)] = data

    async def get(self, path: BlobPath) -> bytes:
        return self.blobs[str(path)]

    async def delete(self, path: BlobPath) -> None:
        self.blobs.pop(str(path), None)


@pytest.fixture
def blobs(api: FastAPI) -> MemoryBlobs:
    store = MemoryBlobs()
    api.state.storage = store
    return store


@pytest.fixture
def services(app_db: Database, blobs: MemoryBlobs) -> DocumentServices:
    ai = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(ai.llm, MockLLM)
    ai.llm.scripted["jd.extract"] = EXTRACTION
    return DocumentServices(db=app_db, blobs=blobs, scanner=FakeScanner(), ai=ai)


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter(signed_in, acme: UUID, make_user, blobs: MemoryBlobs) -> AsyncClient:
    return await signed_in(acme, await make_user(acme, roles=["recruiter"]))


async def new_job(client: AsyncClient, **fields: Any) -> dict[str, Any]:
    answer = await client.post("/api/v1/jobs", json={"title": "Engineer", **fields})
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


async def test_creating_reading_and_editing_a_job(recruiter: AsyncClient) -> None:
    job = await new_job(
        recruiter,
        title="Senior Python Engineer",
        work_model="hybrid",
        experience_min="4",
        responsibilities=["Design APIs"],
        skills=[{"name": "py"}, {"name": "JS", "importance": "preferred"}],
    )
    assert (job["reference"], job["status"], job["version"]) == ("JOB-0001", "draft", 1)
    assert [(s["name"], s["importance"]) for s in job["skills"]] == [
        ("Python", "required"),
        ("JavaScript", "preferred"),
    ]
    assert job["recruiter_name"] is not None

    read = (await recruiter.get(f"/api/v1/jobs/{job['id']}")).json()
    assert read["title"] == "Senior Python Engineer"

    edited = await recruiter.patch(f"/api/v1/jobs/{job['id']}", json={"location": "Pune"})
    assert (edited.status_code, edited.json()["location"], edited.json()["version"]) == (
        200,
        "Pune",
        2,
    )
    versions = (await recruiter.get(f"/api/v1/jobs/{job['id']}/versions")).json()
    assert [(v["version"], v["reason"]) for v in versions["items"]] == [
        (2, "edited"),
        (1, "created"),
    ]


async def test_bad_fields_point_at_the_field(recruiter: AsyncClient) -> None:
    answer = await recruiter.post("/api/v1/jobs", json={"title": " "})
    assert answer.status_code == 422
    assert answer.json()["errors"][0]["pointer"] == "#/title"
    unknown = await recruiter.post("/api/v1/jobs", json={"title": "x", "status": "open"})
    assert unknown.status_code == 422


async def test_listing_filters_and_searches(recruiter: AsyncClient) -> None:
    await new_job(recruiter, title="Data Analyst")
    second = await new_job(recruiter, title="Backend Engineer")
    everything = (await recruiter.get("/api/v1/jobs")).json()
    assert [j["title"] for j in everything["items"]] == ["Backend Engineer", "Data Analyst"]
    by_number = (await recruiter.get("/api/v1/jobs", params={"q": "JOB-0002"})).json()
    assert [j["id"] for j in by_number["items"]] == [second["id"]]
    drafts = (await recruiter.get("/api/v1/jobs", params={"status": "open"})).json()
    assert drafts["items"] == []
    page = (await recruiter.get("/api/v1/jobs", params={"limit": 1})).json()
    assert len(page["items"]) == 1 and page["next_cursor"] is not None


async def test_the_lifecycle(recruiter: AsyncClient) -> None:
    job = await new_job(recruiter)
    incomplete = await recruiter.post(f"/api/v1/jobs/{job['id']}/status", json={"status": "open"})
    assert (incomplete.status_code, incomplete.json()["code"]) == (422, "job-incomplete")

    await recruiter.patch(
        f"/api/v1/jobs/{job['id']}",
        json={"description": "We build things.", "skills": [{"name": "Python"}]},
    )
    opened = await recruiter.post(f"/api/v1/jobs/{job['id']}/status", json={"status": "open"})
    assert opened.json()["status"] == "open"
    skipped = await recruiter.post(f"/api/v1/jobs/{job['id']}/status", json={"status": "archived"})
    assert (skipped.status_code, skipped.json()["code"]) == (409, "invalid-transition")


async def test_another_organisations_job_does_not_exist(
    recruiter: AsyncClient, signed_in, make_organization: MakeOrganization, make_user
) -> None:
    globex = await make_organization("Globex")
    other = await signed_in(globex, await make_user(globex, roles=["recruiter"]))
    job = await new_job(other)
    assert (await recruiter.get(f"/api/v1/jobs/{job['id']}")).status_code == 404
    edit = await recruiter.patch(f"/api/v1/jobs/{job['id']}", json={"title": "Mine"})
    assert edit.status_code == 404


async def test_a_pasted_description_is_read_reviewed_and_applied(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, audit_count
) -> None:
    job = await new_job(recruiter)
    assert (await recruiter.get(f"/api/v1/jobs/{job['id']}/jd")).status_code == 404

    submitted = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd", data={"text": JD})
    assert (submitted.status_code, submitted.json()["status"]) == (202, "uploaded")
    assert await audit_count(acme, "job.jd_uploaded") == 1  # PRD §97 "JD uploaded"
    early = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd/apply",
        json={"document_id": submitted.json()["id"]},
    )
    assert (early.status_code, early.json()["code"]) == (409, "not-parsed")

    await process_document(services, acme, UUID(submitted.json()["id"]))
    review = (await recruiter.get(f"/api/v1/jobs/{job['id']}/jd")).json()
    assert review["status"] == "parsed"
    assert [s["name"] for s in review["extraction"]["required_skills"]] == ["Python"]
    assert review["extraction"]["dropped"] == 1
    assert "5+ years of Python" in review["text"]

    applied = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd/apply",
        json={
            "document_id": review["id"],
            "title": "Senior Python Engineer",
            "skills": [{"name": "Python"}],
            "responsibilities": ["Design and build REST APIs"],
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert (body["title"], body["jd_document_id"]) == ("Senior Python Engineer", review["id"])
    assert body["description"].startswith("Senior Python Engineer")
    versions = (await recruiter.get(f"/api/v1/jobs/{job['id']}/versions")).json()
    assert versions["items"][0]["reason"] == "jd-applied"
    assert await audit_count(acme, "job.jd_applied") == 1


async def test_an_uploaded_description_file(
    recruiter: AsyncClient, blobs: MemoryBlobs, make_docx: Callable[..., bytes]
) -> None:
    job = await new_job(recruiter)
    docx = make_docx(*JD.split("\n"))
    answer = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd",
        files={"file": ("Senior JD.docx", docx, "application/octet-stream")},
    )
    assert answer.status_code == 202, answer.text
    assert (answer.json()["filename"], answer.json()["size"]) == ("Senior JD.docx", len(docx))
    assert len(blobs.blobs) == 1

    # Images are read with OCR since C8-23; a GIF still isn't a document.
    image = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd",
        files={"file": ("jd.gif", b"GIF89a" + bytes(64), "image/gif")},
    )
    assert (image.status_code, image.json()["code"]) == (422, "unsupported-type")
    assert image.json()["errors"][0]["pointer"] == "#/file"

    neither = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd", data={})
    assert (neither.status_code, neither.json()["code"]) == (422, "description-required")


async def test_a_failed_description_can_be_retried(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, app_db: Database
) -> None:
    job = await new_job(recruiter)
    broken = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd",
        files={"file": ("b.pdf", b"%PDF-1.4\nnot really a pdf", "application/pdf")},
    )
    document_id = UUID(broken.json()["id"])
    await process_document(services, acme, document_id)
    failed = (await recruiter.get(f"/api/v1/jobs/{job['id']}/jd")).json()
    assert (failed["status"], failed["error_code"]) == ("failed", "unreadable")

    retried = await recruiter.post(f"/api/v1/documents/{document_id}/retry")
    assert (retried.status_code, retried.json()["status"]) == (200, "uploaded")
    again = await recruiter.post(f"/api/v1/documents/{document_id}/retry")
    assert (again.status_code, again.json()["code"]) == (409, "not-retryable")
    async with app_db.tenant(acme) as session:
        assert (await session.get_one(Document, document_id)).error_code is None


async def test_skills_are_suggested(recruiter: AsyncClient) -> None:
    answer = (await recruiter.get("/api/v1/skills", params={"q": "kube"})).json()
    assert answer[0]["name"] == "Kubernetes"
    assert (await recruiter.get("/api/v1/skills", params={"q": " "})).json() == []


async def test_the_form_choices(
    signed_in, acme: UUID, make_user, blobs: MemoryBlobs, app_db: Database
) -> None:
    user = await make_user(acme, roles=["recruiter"])
    client = await signed_in(acme, user)
    async with app_db.tenant(acme) as session:
        department = Department(organization_id=acme, name="Engineering")
        session.add(department)
        await session.flush()
        session.add(Team(organization_id=acme, name="Platform", department_id=department.id))
        session.add(Department(organization_id=acme, name="Old", archived_at=func.now()))
    choices = (await client.get("/api/v1/jobs/choices")).json()
    assert [d["name"] for d in choices["departments"]] == ["Engineering"]
    assert [t["name"] for t in choices["teams"]] == ["Platform"]
    assert str(user) in [p["id"] for p in choices["people"]]


async def limited(
    signed_in, acme: UUID, make_user, admin_engine: AsyncEngine, role: str = "recruiter"
) -> AsyncClient:
    """Someone who reaches only their own teams' jobs and their own."""
    user = await make_user(acme, roles=[role])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'teams' WHERE id = :id"), {"id": user}
        )
    return await signed_in(acme, user)


async def test_assigning_a_job_out_of_reach_is_refused_not_a_missing_job(
    signed_in, acme: UUID, make_user, admin_engine: AsyncEngine, app_db: Database
) -> None:
    # An admin limited to their teams: a recruiter can't give a job away at all.
    client = await limited(signed_in, acme, make_user, admin_engine, role="org_admin")
    colleague = await make_user(acme, roles=["recruiter"])
    async with app_db.tenant(acme) as session:
        other_team = Team(organization_id=acme, name="Elsewhere")
        session.add(other_team)
        await session.flush()
        other_team_id = str(other_team.id)
    refused = await client.post(
        "/api/v1/jobs",
        json={"title": "Engineer", "recruiter_id": str(colleague), "team_id": other_team_id},
    )
    assert (refused.status_code, refused.json()["code"]) == (403, "outside-your-scope")
    assert (await client.get("/api/v1/jobs")).json()["items"] == []  # and nothing was saved
    own = await new_job(client)
    moved = await client.patch(
        f"/api/v1/jobs/{own['id']}",
        json={"recruiter_id": str(colleague), "team_id": other_team_id},
    )
    assert (moved.status_code, moved.json()["code"]) == (403, "outside-your-scope")
    assert (await client.get(f"/api/v1/jobs/{own['id']}")).json()["team_id"] is None


async def test_a_document_in_a_job_out_of_reach_is_not_found_whatever_the_permission(
    signed_in, acme: UUID, make_user, admin_engine: AsyncEngine, recruiter: AsyncClient
) -> None:
    job = await new_job(recruiter)
    submitted = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd", data={"text": JD})
    outsider = await limited(signed_in, acme, make_user, admin_engine)
    answer = await outsider.post(f"/api/v1/documents/{submitted.json()['id']}/retry")
    assert (answer.status_code, answer.json()["code"]) == (404, "document-not-found")


async def test_applying_a_description_twice_is_one_version(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job = await new_job(recruiter)
    submitted = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd", data={"text": JD})
    await process_document(services, acme, UUID(submitted.json()["id"]))
    body = {"document_id": submitted.json()["id"], "skills": [{"name": "Python"}]}
    first = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd/apply", json=body)
    again = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd/apply", json=body)
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json()["version"] == first.json()["version"]
    keyed = {"Idempotency-Key": "apply-once-0001"}
    one = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd/apply", json={**body, "title": "Staff"}, headers=keyed
    )
    two = await recruiter.post(
        f"/api/v1/jobs/{job['id']}/jd/apply", json={**body, "title": "Staff"}, headers=keyed
    )
    assert one.json() == two.json()


async def test_salaries_the_database_cannot_hold_are_a_field_error(recruiter: AsyncClient) -> None:
    job = await new_job(recruiter)
    answer = await recruiter.patch(f"/api/v1/jobs/{job['id']}", json={"salary_max": 1e15})
    assert (answer.status_code, answer.json()["errors"][0]["pointer"]) == (422, "#/salary_max")


async def test_the_versions_are_paged_newest_first(recruiter: AsyncClient) -> None:
    job = await new_job(recruiter)
    for place in ("Pune", "Delhi", "Goa"):
        await recruiter.patch(f"/api/v1/jobs/{job['id']}", json={"location": place})
    page = (await recruiter.get(f"/api/v1/jobs/{job['id']}/versions", params={"limit": 3})).json()
    assert [v["version"] for v in page["items"]] == [4, 3, 2]
    rest = (
        await recruiter.get(
            f"/api/v1/jobs/{job['id']}/versions",
            params={"limit": 3, "cursor": page["next_cursor"]},
        )
    ).json()
    assert [v["version"] for v in rest["items"]] == [1] and rest["next_cursor"] is None


async def test_uploads_need_blob_storage(signed_in, acme: UUID, make_user) -> None:
    client = await signed_in(acme, await make_user(acme, roles=["recruiter"]))
    job = await new_job(client)
    answer = await client.post(
        f"/api/v1/jobs/{job['id']}/jd",
        files={"file": ("jd.txt", b"We need a Go developer.", "text/plain")},
    )
    assert (answer.status_code, answer.json()["code"]) == (503, "storage-unavailable")


# Uploading a job (C8-23): a draft job from one file, filled in once the file is read.


async def import_job(client: AsyncClient, name: str, data: bytes, key: str | None = None) -> Any:
    return await client.post(
        "/api/v1/jobs/import",
        files={"file": (name, data, "application/octet-stream")},
        headers={"Idempotency-Key": key} if key else {},
    )


def png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (40, 20), "white").save(out, "PNG")
    return out.getvalue()


async def test_a_job_is_created_from_an_uploaded_file(
    recruiter: AsyncClient, blobs: MemoryBlobs, acme: UUID, audit_count, make_docx
) -> None:
    docx = make_docx(*JD.split("\n"))
    answer = await import_job(recruiter, "C:\\Jobs\\Senior Python Engineer.docx", docx)
    assert answer.status_code == 201, answer.text
    job = answer.json()
    assert (job["title"], job["status"], job["version"]) == ("Senior Python Engineer", "draft", 1)
    assert job["latest_document"]["filename"] == "Senior Python Engineer.docx"
    assert job["latest_document"]["status"] == "uploaded"
    assert job["jd_document_id"] is None  # nothing is applied until the file is read
    assert len(blobs.blobs) == 1
    assert await audit_count(acme, "job.imported") == 1
    versions = (await recruiter.get(f"/api/v1/jobs/{job['id']}/versions")).json()["items"]
    assert [v["reason"] for v in versions] == ["imported"]


async def test_importing_again_with_the_same_key_is_one_job(recruiter: AsyncClient) -> None:
    data = b"We need a Go developer."
    first = await import_job(recruiter, "Go developer.txt", data, "import-go-developer")
    again = await import_job(recruiter, "Go developer.txt", data, "import-go-developer")
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["id"] == again.json()["id"]
    assert len((await recruiter.get("/api/v1/jobs")).json()["items"]) == 1


async def test_a_refused_file_creates_no_job(recruiter: AsyncClient, blobs: MemoryBlobs) -> None:
    refused = await import_job(recruiter, "photo.gif", b"GIF89a" + bytes(64))
    assert (refused.status_code, refused.json()["code"]) == (422, "unsupported-type")
    assert refused.json()["errors"][0]["pointer"] == "#/file"
    empty = await import_job(recruiter, "empty.pdf", b"")
    assert (empty.status_code, empty.json()["code"]) == (422, "empty")
    assert (await recruiter.get("/api/v1/jobs")).json()["items"] == []
    assert blobs.blobs == {}


async def test_an_imported_job_fills_itself_in_once_read(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, audit_count
) -> None:
    imported = (await import_job(recruiter, "job.txt", JD.encode())).json()
    assert imported["title"] == "job"
    await process_document(services, acme, UUID(imported["latest_document"]["id"]))

    job = (await recruiter.get(f"/api/v1/jobs/{imported['id']}")).json()
    assert (job["title"], job["status"], job["version"]) == ("Senior Python Engineer", "draft", 2)
    assert [(s["name"], s["importance"]) for s in job["skills"]] == [("Python", "required")]
    assert job["experience_min"] == 5
    assert job["responsibilities"] == ["Design and build REST APIs"]
    assert job["description"].startswith("Senior Python Engineer")
    assert job["jd_document_id"] == imported["latest_document"]["id"]
    versions = (await recruiter.get(f"/api/v1/jobs/{imported['id']}/versions")).json()["items"]
    assert [v["reason"] for v in versions] == ["jd-applied", "imported"]
    assert await audit_count(acme, "job.jd_applied") == 1


async def test_a_persons_edit_wins_over_the_file(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    imported = (await import_job(recruiter, "job.txt", JD.encode())).json()
    edited = await recruiter.patch(
        f"/api/v1/jobs/{imported['id']}", json={"title": "Platform lead"}
    )
    assert edited.status_code == 200
    await process_document(services, acme, UUID(imported["latest_document"]["id"]))
    job = (await recruiter.get(f"/api/v1/jobs/{imported['id']}")).json()
    assert (job["title"], job["version"], job["skills"]) == ("Platform lead", 2, [])
    # The description is read and waits for review, as for any job.
    assert (await recruiter.get(f"/api/v1/jobs/{imported['id']}/jd")).json()["status"] == "parsed"


async def test_a_description_that_says_it_was_read_is_in_the_job(
    recruiter: AsyncClient,
    acme: UUID,
    services: DocumentServices,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reading may end between two queries of one answer. The upload list stops asking at
    "read", so what it was told last has to be the filled-in job (Q45)."""
    counted = jobs.job_counts
    unread: list[UUID] = []

    async def read_meanwhile(session: AsyncSession, job_ids: Sequence[UUID]) -> Any:
        while unread:
            await process_document(services, acme, unread.pop())
        return await counted(session, job_ids)

    monkeypatch.setattr(jobs, "job_counts", read_meanwhile)
    for path in ("/api/v1/jobs/{}", "/api/v1/jobs"):
        imported = (await import_job(recruiter, "job.txt", JD.encode())).json()
        unread.append(UUID(imported["latest_document"]["id"]))
        answer = (await recruiter.get(path.format(imported["id"]))).json()
        told = next(j for j in answer.get("items", [answer]) if j["id"] == imported["id"])
        assert (told["title"], told["description_status"]) == ("Senior Python Engineer", "parsed")


async def import_text(client: AsyncClient, text: str, key: str | None = None) -> Any:
    return await client.post(
        "/api/v1/jobs/import",
        data={"text": text},
        headers={"Idempotency-Key": key} if key else {},
    )


async def test_a_job_is_created_from_pasted_text_and_fills_itself_in(
    recruiter: AsyncClient,
    services: DocumentServices,
    blobs: MemoryBlobs,
    acme: UUID,
    audit_count,
) -> None:
    answer = await import_text(recruiter, "\n\n  " + JD)
    assert answer.status_code == 201, answer.text
    imported = answer.json()
    # Titled from its first line until it is read.
    assert (imported["title"], imported["status"]) == ("Senior Python Engineer", "draft")
    assert imported["latest_document"]["filename"] is None
    assert imported["latest_document"]["content_type"] == "text/plain"
    assert blobs.blobs == {}  # pasted text is kept with the document, not as a file
    assert await audit_count(acme, "job.imported") == 1

    await process_document(services, acme, UUID(imported["latest_document"]["id"]))
    job = (await recruiter.get(f"/api/v1/jobs/{imported['id']}")).json()
    assert [(s["name"], s["importance"]) for s in job["skills"]] == [("Python", "required")]
    assert job["jd_document_id"] == imported["latest_document"]["id"]


async def test_a_long_first_line_makes_a_short_title(recruiter: AsyncClient) -> None:
    line = "We are hiring a backend engineer to build payment systems " * 4
    answer = await import_text(recruiter, line + "\nPython, Kafka")
    assert answer.status_code == 201, answer.text
    title = answer.json()["title"]
    assert len(title) <= 80
    assert line.startswith(title)
    assert not title.endswith(" ")


async def test_pasting_nothing_creates_no_job(recruiter: AsyncClient) -> None:
    blank = await import_text(recruiter, "   \n  ")
    assert (blank.status_code, blank.json()["code"]) == (422, "description-required")
    neither = await recruiter.post("/api/v1/jobs/import", data={})
    assert (neither.status_code, neither.json()["code"]) == (422, "description-required")
    too_long = await import_text(recruiter, "a" * 100_001)
    assert (too_long.status_code, too_long.json()["code"]) == (422, "too-long")
    assert (await recruiter.get("/api/v1/jobs")).json()["items"] == []


async def test_a_description_for_an_ordinary_job_still_waits_for_review(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job = await new_job(recruiter)
    submitted = await recruiter.post(f"/api/v1/jobs/{job['id']}/jd", data={"text": JD})
    await process_document(services, acme, UUID(submitted.json()["id"]))
    after = (await recruiter.get(f"/api/v1/jobs/{job['id']}")).json()
    assert (after["title"], after["version"], after["jd_document_id"]) == ("Engineer", 1, None)


async def test_a_job_description_image_is_read_with_ocr(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    ocr = services.ai.ocr
    assert isinstance(ocr, MockOCR)
    ocr.scripted["jd.ocr"] = JD
    imported = (await import_job(recruiter, "scan.png", png())).json()
    await process_document(services, acme, UUID(imported["latest_document"]["id"]))
    review = (await recruiter.get(f"/api/v1/jobs/{imported['id']}/jd")).json()
    assert review["status"] == "parsed", review
    assert "5+ years of Python" in review["text"]
    job = (await recruiter.get(f"/api/v1/jobs/{imported['id']}")).json()
    assert job["title"] == "Senior Python Engineer"


# The matching criteria (C8-35, ADR-0093): skills with their settings and typed requirements.

CRITERIA: dict[str, Any] = {
    "skills": [
        {
            "name": "Python",
            "importance": "required",
            "kind": "technical",
            "weight": 3,
            "mandatory": True,
            "min_evidence": "professional",
            "alternatives": ["Django"],
        },
        {"name": "Communication", "importance": "preferred", "kind": "soft"},
    ],
    "requirements": [
        {"kind": "experience", "statement": "At least 5 years of experience", "mandatory": True},
        {
            "kind": "education",
            "statement": "A bachelor's degree in computer science",
            "rule": {"level": "bachelor", "fields": ["Computer Science"]},
            "on_fail": "review",
        },
    ],
    "alternative_titles": ["Platform Engineer"],
    "seniority": "senior",
    "industry": "Payments",
    "experience_min": 5,
}


async def test_a_jobs_criteria_are_read_and_replaced(recruiter: AsyncClient) -> None:
    job = await new_job(recruiter)
    url = f"/api/v1/jobs/{job['id']}/criteria"
    saved = await recruiter.put(url, json=CRITERIA)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["version"] == 2
    python = body["skills"][0]
    assert {k: python[k] for k in ("weight", "mandatory", "min_evidence", "alternatives")} == {
        "weight": 3,
        "mandatory": True,
        "min_evidence": "professional",
        "alternatives": ["Django"],
    }
    assert python["origin"] == "recruiter"
    assert body["skills"][1]["kind"] == "soft"
    assert [(r["kind"], r["mandatory"], r["on_fail"]) for r in body["requirements"]] == [
        ("experience", True, "not_eligible"),
        ("education", False, "review"),
    ]
    assert body["requirements"][1]["rule"] == {"level": "bachelor", "fields": ["Computer Science"]}
    assert (body["seniority"], body["industry"], body["experience_min"]) == (
        "senior",
        "Payments",
        5,
    )

    assert (await recruiter.get(url)).json() == body
    detail = (await recruiter.get(f"/api/v1/jobs/{job['id']}")).json()
    assert detail["alternative_titles"] == ["Platform Engineer"]
    assert [r["kind"] for r in detail["requirements"]] == ["experience", "education"]
    assert detail["skills"][0]["weight"] == 3
    versions = (await recruiter.get(f"/api/v1/jobs/{job['id']}/versions")).json()["items"]
    assert versions[0]["reason"] == "criteria"
    assert versions[0]["snapshot"]["requirements"][0]["kind"] == "experience"


async def test_criteria_are_checked_by_the_api(recruiter: AsyncClient) -> None:
    job = await new_job(recruiter)
    url = f"/api/v1/jobs/{job['id']}/criteria"
    bad_rule = {
        **CRITERIA,
        "requirements": [{"kind": "education", "statement": "Degree", "rule": {"grade": 1}}],
    }
    refused = await recruiter.put(url, json=bad_rule)
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid-rule")
    assert refused.json()["errors"][0]["pointer"] == "#/requirements"
    bad_weight = {**CRITERIA, "skills": [{"name": "Python", "weight": 9}]}
    assert (await recruiter.put(url, json=bad_weight)).status_code == 422
    # Nothing changed.
    assert (await recruiter.get(url)).json()["version"] == 1


async def test_who_may_read_and_change_the_criteria(
    signed_in, acme: UUID, make_user, recruiter: AsyncClient, admin_engine: AsyncEngine
) -> None:
    manager_id = await make_user(acme, roles=["hiring_manager"])
    job = await new_job(recruiter, hiring_manager_id=str(manager_id))
    url = f"/api/v1/jobs/{job['id']}/criteria"
    manager = await signed_in(acme, manager_id)
    assert (await manager.get(url)).status_code == 200
    assert (await manager.put(url, json=CRITERIA)).status_code == 403
    # Another recruiter limited to their own jobs (C8-23) doesn't reach it.
    other_id = await make_user(acme, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": other_id}
        )
    other = await signed_in(acme, other_id)
    assert (await other.get(url)).status_code == 404
    assert (await other.put(url, json=CRITERIA)).status_code == 404
