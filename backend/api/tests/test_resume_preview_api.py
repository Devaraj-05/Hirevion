"""Opening a candidate's resume (ADR-0106). The file is an untrusted upload full of personal data:
who may open it, that it is recorded, that only a clean file opens, and that nothing in it runs."""

import re
from base64 import b64decode
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.storage.paths import BlobPath

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

RESUME = "Asha Rao\nasha.rao@example.test\n\nSkills\nPython\n"
SCRIPT = "<script>fetch('/api/v1/users')</script>"
PAGE = "BT /F1 24 Tf 72 700 Td (Asha Rao, Python developer at Acme) Tj ET"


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
    ai.llm.scripted["resume.parse"] = {
        "name": {"value": "Asha Rao", "quote": "Asha Rao"},
        "skills": [{"name": "Python", "quote": "Python"}],
    }
    return DocumentServices(db=app_db, blobs=blobs, scanner=FakeScanner(), ai=ai)


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter(signed_in, acme: UUID, make_user, blobs: MemoryBlobs) -> AsyncClient:
    return await signed_in(acme, await make_user(acme, roles=["recruiter"]))


async def upload(client: AsyncClient, name: str, data: bytes) -> tuple[str, str]:
    """A new job and a resume uploaded to it: their ids."""
    job = (await client.post("/api/v1/jobs", json={"title": "Engineer"})).json()["id"]
    sent = await client.post(
        f"/api/v1/jobs/{job}/resumes", files={"file": (name, data, "application/octet-stream")}
    )
    assert sent.status_code == 202, sent.text
    return str(job), str(sent.json()["id"])


def preview(document_id: str) -> str:
    return f"/api/v1/documents/{document_id}/preview"


async def test_a_pdf_opens_as_pictures_of_its_pages_with_its_text(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    make_pdf_pages: Callable[..., bytes],
) -> None:
    # Active content of the kinds a PDF can carry: none of it may come back.
    data = make_pdf_pages(*[PAGE] * 4, title="app.alert(1)").replace(
        b"/Type /Catalog", b"/Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert\\(1\\)) >>"
    )
    job_id, document_id = await upload(recruiter, "asha.pdf", data)
    await process_document(services, acme, UUID(document_id))

    answer = await recruiter.get(preview(document_id))
    assert answer.status_code == 200, answer.text
    # JSON, never the file: nothing the browser would open as a document of ours.
    assert answer.headers["content-type"] == "application/json"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert (body["document_id"], body["filename"], body["candidate"]["name"]) == (
        document_id,
        "asha.pdf",
        "Asha Rao",
    )
    assert (body["page_count"], [page["number"] for page in body["pages"]], body["next_page"]) == (
        4,
        [1, 2, 3],
        4,
    )
    for page in body["pages"]:
        kind, _, encoded = page["image"].partition(",")
        assert kind == "data:image/jpeg;base64"
        picture = b64decode(encoded)
        assert picture.startswith(b"\xff\xd8\xff") and b"JavaScript" not in picture
    assert "Python developer at Acme" in body["text"]
    assert "alert" not in answer.text

    rest = (await recruiter.get(preview(document_id), params={"page": 4})).json()
    assert ([page["number"] for page in rest["pages"]], rest["next_page"]) == ([4], None)
    assert (await recruiter.get(preview(document_id), params={"page": 0})).status_code == 422

    [listed] = (await recruiter.get(f"/api/v1/jobs/{job_id}/resumes")).json()["items"]
    assert listed["viewable"] is True


async def test_a_web_page_opens_as_plain_text_without_its_scripts(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    page = f"<!doctype html><html><body><p>Asha Rao</p><p>Python</p>{SCRIPT}</body></html>"
    _, document_id = await upload(recruiter, "asha.html", page.encode())
    await process_document(services, acme, UUID(document_id))
    answer = await recruiter.get(preview(document_id))
    assert answer.headers["content-type"] == "application/json"
    body = answer.json()
    assert (body["pages"], body["page_count"], body["next_page"]) == ([], 0, None)
    assert body["text"].split() == ["Asha", "Rao", "Python"]
    assert "script" not in answer.text and "fetch(" not in answer.text


async def test_each_opening_is_recorded_with_who_and_whose(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    audit_count,
    admin_engine: AsyncEngine,
) -> None:
    _, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    assert (await recruiter.get(preview(document_id))).status_code == 409
    assert await audit_count(acme, "candidate.resume_viewed") == 0  # refused, so not opened
    await process_document(services, acme, UUID(document_id))
    for _ in range(2):
        assert (await recruiter.get(preview(document_id))).status_code == 200
    assert await audit_count(acme, "candidate.resume_viewed") == 2
    async with admin_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT actor_id, resource_type, resource_id, details FROM audit_logs "
                    "WHERE organization_id = :o AND action = 'candidate.resume_viewed' LIMIT 1"
                ),
                {"o": acme},
            )
        ).one()
    assert row.actor_id is not None
    assert (row.resource_type, str(row.resource_id)) == ("document", document_id)
    assert row.details["candidate_id"] and row.details["page"] == 1
    assert "Asha" not in str(row.details)  # who it is, by id; not their personal data


async def test_only_a_file_found_clean_opens(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    eicar: bytes,
    admin_engine: AsyncEngine,
    audit_count,
) -> None:
    job_id, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    waiting = await recruiter.get(preview(document_id))
    assert (waiting.status_code, waiting.json()["code"]) == (409, "not-scanned")
    [listed] = (await recruiter.get(f"/api/v1/jobs/{job_id}/resumes")).json()["items"]
    assert listed["viewable"] is False
    async with admin_engine.begin() as conn:  # the scanner was down until the last try
        await conn.execute(
            text(
                "UPDATE documents SET status = 'failed', error_code = 'retries-exhausted' "
                "WHERE id = :id"
            ),
            {"id": document_id},
        )
    never = await recruiter.get(preview(document_id))
    assert (never.status_code, never.json()["code"]) == (409, "not-scanned")

    _, infected = await upload(recruiter, "bad.txt", eicar)
    await process_document(services, acme, UUID(infected))
    blocked = await recruiter.get(preview(infected))
    assert (blocked.status_code, blocked.json()["code"]) == (409, "quarantined")
    assert await audit_count(acme, "candidate.resume_viewed") == 0


async def test_a_file_changed_since_its_scan_does_not_open(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    blobs: MemoryBlobs,
    audit_count,
) -> None:
    _, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    await process_document(services, acme, UUID(document_id))
    [path] = blobs.blobs
    blobs.blobs[path] = b"%PDF-1.7 something else"
    answer = await recruiter.get(preview(document_id))
    assert (answer.status_code, answer.json()["code"]) == (409, "file-changed")
    assert await audit_count(acme, "candidate.resume_viewed") == 0


async def test_a_resume_out_of_reach_does_not_exist(
    recruiter: AsyncClient,
    services: DocumentServices,
    acme: UUID,
    signed_in,
    make_user,
    make_organization: MakeOrganization,
    admin_engine: AsyncEngine,
) -> None:
    _, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    await process_document(services, acme, UUID(document_id))

    globex = await make_organization("Globex")
    for role in ("org_admin", "recruiter"):  # another tenant, whatever their role
        other = await signed_in(globex, await make_user(globex, roles=[role]))
        answer = await other.get(preview(document_id))
        assert (answer.status_code, answer.json()["code"]) == (404, "document-not-found")

    own = await make_user(acme, roles=["recruiter"])  # a colleague limited to their own jobs
    async with admin_engine.begin() as conn:
        await conn.execute(text("UPDATE users SET access_scope = 'own' WHERE id = :u"), {"u": own})
    assert (await (await signed_in(acme, own)).get(preview(document_id))).status_code == 404

    interviewer = await signed_in(acme, await make_user(acme, roles=["interviewer"]))
    refused = await interviewer.get(preview(document_id))
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")


async def test_access_ends_with_the_session(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    """Nothing in the answer is a link that outlives the reader's access: every opening is asked
    for, and checked, again."""
    _, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    await process_document(services, acme, UUID(document_id))
    opened = await recruiter.get(preview(document_id))
    assert opened.status_code == 200 and not re.search(r"https?://|sig=", opened.text)
    assert (await recruiter.post("/api/v1/auth/logout")).status_code < 300
    assert (await recruiter.get(preview(document_id))).status_code == 401


async def test_a_job_description_is_not_a_resume(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    job = (await recruiter.post("/api/v1/jobs", json={"title": "Engineer"})).json()["id"]
    sent: Any = await recruiter.post(
        f"/api/v1/jobs/{job}/jd", files={"file": ("jd.txt", b"Python developer", "text/plain")}
    )
    assert sent.status_code < 300, sent.text
    answer = await recruiter.get(preview(sent.json()["id"]))
    assert (answer.status_code, answer.json()["code"]) == (404, "document-not-found")


async def test_blind_screening_hides_nothing_from_the_recruiter_that_the_resume_would_show(
    recruiter: AsyncClient, services: DocumentServices, acme: UUID
) -> None:
    """Blind screening hides the name from the AI only (ADR-0016): a reader with
    `candidates.view` already sees the candidate's name and contact details on a blind job. If
    this ever fails because names are hidden from people too, the preview must refuse as well."""
    job_id, document_id = await upload(recruiter, "asha.txt", RESUME.encode())
    await process_document(services, acme, UUID(document_id))
    config = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-config")).json()
    assert config["blind"] is True
    [applied] = (await recruiter.get(f"/api/v1/jobs/{job_id}/applications")).json()["items"]
    assert applied["candidate"]["name"] == "Asha Rao"
    assert (await recruiter.get(preview(document_id))).status_code == 200
