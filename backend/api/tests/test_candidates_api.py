"""Resume upload, candidates and applications over HTTP (SP-04b Task 8). Who may call each route
is the authorisation matrix's job; these check what the routes do."""

import zipfile
from collections.abc import Awaitable, Callable, Sequence
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.candidates.files import opens_inline
from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.storage.paths import BlobPath, safe_filename

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

ASHA = (
    "Asha Rao\nasha.rao@example.test | +91 98765 43210 | Pune\n\nSkills\nPython\n\n"
    "Experience\nSenior Engineer, Acme Software (2020 - present)\n"
)
RAVI = "Ravi Kumar\nravi.kumar@example.test\n\nSkills\nGo\n"


def answer(messages: Sequence[ChatMessage]) -> Any:
    def quoted(value: str) -> dict[str, str]:
        return {"value": value, "quote": value}

    if "Ravi Kumar" in messages[-1]["content"]:
        return {
            "name": quoted("Ravi Kumar"),
            "email": quoted("ravi.kumar@example.test"),
            "skills": [{"name": "Go", "quote": "Go"}],
        }
    return {
        "name": quoted("Asha Rao"),
        "email": quoted("asha.rao@example.test"),
        "location": quoted("Pune"),
        "skills": [{"name": "Python", "quote": "Python"}],
        "positions": [
            {
                "company": "Acme Software",
                "title": "Senior Engineer",
                "current": True,
                "quote": "Senior Engineer, Acme Software",
            }
        ],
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

    def download_url(
        self,
        organization_id: UUID,
        path: BlobPath,
        expires: Any = None,
        filename: Any = None,
        inline: bool = False,
    ) -> str:
        if filename is not None:
            safe_filename(filename)  # the real service refuses a name it can't put in a header
        shown = "&inline=True" if inline else ""
        return f"https://storage.test/{path}?download={filename}{shown}"


@pytest.fixture
def blobs(api: FastAPI) -> MemoryBlobs:
    store = MemoryBlobs()
    api.state.storage = store
    return store


@pytest.fixture
def services(app_db: Database, blobs: MemoryBlobs) -> DocumentServices:
    ai = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(ai.llm, MockLLM)
    ai.llm.scripted["resume.parse"] = answer
    return DocumentServices(db=app_db, blobs=blobs, scanner=FakeScanner(), ai=ai)


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter(signed_in, acme: UUID, make_user, blobs: MemoryBlobs) -> AsyncClient:
    return await signed_in(acme, await make_user(acme, roles=["recruiter"]))


async def new_job(client: AsyncClient) -> str:
    created = await client.post("/api/v1/jobs", json={"title": "Engineer"})
    return str(created.json()["id"])


async def upload(client: AsyncClient, job_id: str, name: str, data: bytes) -> dict[str, Any]:
    answer_ = await client.post(
        f"/api/v1/jobs/{job_id}/resumes", files={"file": (name, data, "application/octet-stream")}
    )
    assert answer_.status_code == 202, answer_.text
    return dict(answer_.json())


async def test_uploaded_resumes_become_candidates_of_the_job(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, audit_count
) -> None:
    job_id = await new_job(recruiter)
    bundle = BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("asha.txt", ASHA)
        archive.writestr("ravi.txt", RAVI)
    zipped = await upload(recruiter, job_id, "batch.zip", bundle.getvalue())
    assert (zipped["kind"], zipped["status"]) == ("archive", "uploaded")
    assert await audit_count(acme, "resume.uploaded") >= 1  # PRD §97

    await process_document(services, acme, UUID(zipped["id"]))
    entries = (
        await recruiter.get(f"/api/v1/jobs/{job_id}/resumes", params={"parent_id": zipped["id"]})
    ).json()["items"]
    assert sorted(entry["filename"] for entry in entries) == ["asha.txt", "ravi.txt"]
    for entry in entries:
        await process_document(services, acme, UUID(entry["id"]))

    listed = (await recruiter.get(f"/api/v1/jobs/{job_id}/resumes")).json()["items"]
    parsed = {item["filename"]: item for item in listed}
    assert parsed["batch.zip"]["flags"]["entries"] == 2
    assert parsed["asha.txt"]["candidate"]["name"] == "Asha Rao"

    applications = (await recruiter.get(f"/api/v1/jobs/{job_id}/applications")).json()
    assert sorted(a["candidate"]["name"] for a in applications["items"]) == [
        "Asha Rao",
        "Ravi Kumar",
    ]
    asha = next(a for a in applications["items"] if a["candidate"]["name"] == "Asha Rao")
    assert asha["stage"] == "parsed"
    assert asha["candidate"]["headline"] == "Senior Engineer at Acme Software"
    assert asha["candidate"]["skills"] == ["Python"]

    # The ones not ranked yet, to choose from on the Ranking tab (C8-33).
    url = f"/api/v1/jobs/{job_id}/applications"
    unranked = (await recruiter.get(url, params={"stage": "parsed"})).json()["items"]
    assert len(unranked) == 2
    assert (await recruiter.get(url, params={"stage": "ranked"})).json()["items"] == []
    assert (await recruiter.get(url, params={"stage": "lost"})).status_code == 422


async def test_a_candidate_reads_with_evidence_applications_and_resumes(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, "asha.txt", ASHA.encode())
    await process_document(services, acme, UUID(document["id"]))

    found = (await recruiter.get("/api/v1/candidates", params={"q": "asha.rao@"})).json()
    [summary] = found["items"]
    candidate = (await recruiter.get(f"/api/v1/candidates/{summary['id']}")).json()
    assert candidate["email"] == "asha.rao@example.test"
    assert candidate["profile"]["positions"][0]["quote"] == "Senior Engineer, Acme Software"
    assert candidate["profile"]["positions"][0]["page"] == 1
    assert [(a["job_id"], a["job_reference"], a["stage"]) for a in candidate["applications"]] == [
        (job_id, "JOB-0001", "parsed")
    ]
    assert [d["filename"] for d in candidate["documents"]] == ["asha.txt"]

    by_job = (await recruiter.get("/api/v1/candidates", params={"job_id": job_id})).json()
    assert [c["id"] for c in by_job["items"]] == [summary["id"]]


async def test_a_resume_downloads_through_a_signed_link(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, "asha.txt", ASHA.encode())
    await process_document(services, acme, UUID(document["id"]))
    answer_ = await recruiter.get(
        f"/api/v1/documents/{document['id']}/download", follow_redirects=False
    )
    assert answer_.status_code == 307
    assert answer_.headers["location"].startswith("https://storage.test/")
    assert "download=asha.txt" in answer_.headers["location"]


@pytest.mark.parametrize(
    ("name", "offered"),
    [
        ("Asha Rao - Résumé (1).txt", "Asha_Rao_-_Resume_1.txt"),
        ("résumé.txt", "resume.txt"),
        ("简历.txt", "resume.txt"),
        ("...", "resume"),
    ],
)
async def test_a_resume_with_an_ordinary_file_name_downloads(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, name: str, offered: str
) -> None:
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, name, ASHA.encode())
    await process_document(services, acme, UUID(document["id"]))
    answer_ = await recruiter.get(
        f"/api/v1/documents/{document['id']}/download", follow_redirects=False
    )
    assert answer_.status_code == 307
    assert answer_.headers["location"].endswith(f"download={offered}")


async def test_a_resume_opens_in_the_browser_when_it_can_show_it(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID, admin_engine: AsyncEngine
) -> None:
    """C8-44: a recruiter reads the resume itself, not only what the AI took from it."""
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, "asha.txt", ASHA.encode())
    url = f"/api/v1/jobs/{job_id}/resumes"
    [waiting] = (await recruiter.get(url)).json()["items"]
    assert waiting["can_open"] is False  # not scanned yet
    await process_document(services, acme, UUID(document["id"]))
    [ready] = (await recruiter.get(url)).json()["items"]
    assert ready["can_open"] is True

    opened = await recruiter.get(
        f"/api/v1/documents/{document['id']}/download",
        params={"view": "true"},
        follow_redirects=False,
    )
    assert opened.status_code == 307
    assert opened.headers["location"].endswith("asha.txt&inline=True")
    async with admin_engine.connect() as conn:
        details = await conn.scalar(
            text(
                "SELECT details FROM audit_logs WHERE organization_id = :org "
                "AND action = 'candidate.resume_downloaded'"
            ),
            {"org": acme},
        )
    assert details["view"] is True


def test_only_files_a_browser_shows_safely_open_in_it() -> None:
    assert opens_inline("application/pdf") and opens_inline("image/png")
    assert not opens_inline("text/html") and not opens_inline("image/svg+xml")
    assert not opens_inline(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert not opens_inline(None)


async def test_a_file_that_has_not_been_scanned_cannot_be_downloaded(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, "asha.txt", ASHA.encode())
    waiting = await recruiter.get(
        f"/api/v1/documents/{document['id']}/download", follow_redirects=False
    )
    assert (waiting.status_code, waiting.json()["code"]) == (409, "not-scanned")
    bundle = BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("asha.txt", ASHA)
    zipped = await upload(recruiter, job_id, "batch.zip", bundle.getvalue())
    await process_document(services, acme, UUID(zipped["id"]))  # opened, never scanned whole
    container = await recruiter.get(
        f"/api/v1/documents/{zipped['id']}/download", follow_redirects=False
    )
    assert (container.status_code, container.json()["code"]) == (409, "not-scanned")


async def test_unsupported_files_are_refused_with_a_reason(recruiter: AsyncClient) -> None:
    job_id = await new_job(recruiter)
    refused = await recruiter.post(
        f"/api/v1/jobs/{job_id}/resumes",
        files={"file": ("song.mp3", b"ID3\x04\x00\x00binary\x00", "audio/mpeg")},
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "unsupported-type")
    assert refused.json()["errors"][0]["pointer"] == "#/file"


async def test_a_hiring_manager_reads_but_cannot_upload_or_retry(
    signed_in, acme: UUID, make_user, recruiter: AsyncClient
) -> None:
    job_id = await new_job(recruiter)
    document = await upload(recruiter, job_id, "asha.txt", ASHA.encode())
    manager = await signed_in(acme, await make_user(acme, roles=["hiring_manager"]))
    assert (await manager.get(f"/api/v1/jobs/{job_id}/resumes")).status_code == 200
    retry = await manager.post(f"/api/v1/documents/{document['id']}/retry")
    assert (retry.status_code, retry.json()["code"]) == (403, "forbidden")


# The Resumes tab's figures (C8-24): how many there are, read, being read and failed.


async def test_a_jobs_resumes_are_summed_up(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    signed_in,
    make_user,
    admin_engine: AsyncEngine,
) -> None:
    job_id = await new_job(recruiter)
    summary_url = f"/api/v1/jobs/{job_id}/resumes/summary"
    empty = (await recruiter.get(summary_url)).json()
    assert empty == {"files": 0, "resumes": 0, "ready": 0, "reading": 0, "failed": 0}

    bundle = BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("asha.txt", ASHA)
        archive.writestr("ravi.txt", RAVI)
    zipped = await upload(recruiter, job_id, "batch.zip", bundle.getvalue())
    await process_document(services, acme, UUID(zipped["id"]))
    entries = (
        await recruiter.get(f"/api/v1/jobs/{job_id}/resumes", params={"parent_id": zipped["id"]})
    ).json()["items"]
    asha = next(entry for entry in entries if entry["filename"] == "asha.txt")
    await process_document(services, acme, UUID(asha["id"]))
    blank = await upload(recruiter, job_id, "blank.txt", b"   \n  ")
    await process_document(services, acme, UUID(blank["id"]))

    summary = (await recruiter.get(summary_url)).json()
    # The ZIP is a file to list but not a resume; Ravi's entry hasn't been read yet.
    assert summary == {"files": 4, "resumes": 3, "ready": 1, "reading": 1, "failed": 1}

    # Another recruiter limited to their own work (C8-23) can't see this job's resumes.
    other = await make_user(acme, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": other}
        )
    stranger = await signed_in(acme, other)
    assert (await stranger.get(summary_url)).status_code == 404
