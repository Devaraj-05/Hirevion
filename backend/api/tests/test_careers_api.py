"""Careers pages over HTTP (Q104; ADR-0151): an organisation opens its page, a recruiter shows a
job on it, somebody applies, confirms their address, and is a candidate of the job like the rest."""

from __future__ import annotations

import hashlib
import re
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from itertools import count
from typing import Any
from uuid import UUID, uuid4

import docx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.careers import routes
from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE
from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.careers import forms
from hirevion_core.careers.applications import CareersSweeper
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.storage.paths import BlobPath

pytestmark = pytest.mark.db

PORTAL = "https://candidate.hirevion.localhost"
PASSWORD = "a long candidate passphrase"  # noqa: S105 (a test password)
PAGE = {"accept": "text/html,application/xhtml+xml"}
QUESTIONS = [
    {"id": "start", "kind": "yes_no", "label": "Can you start in March?", "required": True},
    {"id": "why", "kind": "text", "label": "Why this job?"},
]


class MemoryBlobs:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put(self, path: BlobPath, data: bytes, content_type: str) -> None:
        self.blobs[str(path)] = data

    async def get(self, path: BlobPath) -> bytes:
        return self.blobs[str(path)]

    async def delete(self, path: BlobPath) -> None:
        self.blobs.pop(str(path), None)


def word_file(*lines: str) -> bytes:
    document, out = docx.Document(), BytesIO()
    for line in lines:
        document.add_paragraph(line)
    document.save(out)
    return out.getvalue()


RESUME = word_file("Asha Rao", "asha@example.test", "Skills", "Python")


def answer(messages: Sequence[ChatMessage]) -> Any:
    """What the resume says: another name and address than the form."""
    return {
        "name": {"value": "Asha Rao", "quote": "Asha Rao"},
        "email": {"value": "asha@example.test", "quote": "asha@example.test"},
        "skills": [{"name": "Python", "quote": "Python"}],
    }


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


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test fills in the form at once, and does little work for it."""
    monkeypatch.setattr(forms, "LEAST_SECONDS", 0)
    monkeypatch.setattr(forms, "WORK_BITS", 4)
    monkeypatch.setattr(forms.worked, "__defaults__", (4,))


@pytest.fixture
async def visitor(api: FastAPI) -> AsyncIterator[Callable[..., AsyncClient]]:
    """Makes browser-like clients on the candidates' host, each with an address of its own."""
    clients: list[AsyncClient] = []

    def make(ip: str | None = None) -> AsyncClient:
        address = ip or f"198.51.{len(clients)}.{uuid4().int % 250 + 1}"
        transport = ASGITransport(app=api, raise_app_exceptions=False, client=(address, 1))
        client = AsyncClient(transport=transport, base_url=PORTAL, headers={"Origin": PORTAL})
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


class Scene:
    def __init__(self, **parts: Any) -> None:
        self.__dict__.update(parts)

    org: UUID
    admin: AsyncClient
    recruiter: AsyncClient
    job: str
    slug: str


@pytest.fixture
async def acme(signed_in, make_organization, make_user, blobs: MemoryBlobs) -> Scene:
    """An organisation with an open page and one job on it."""
    org = await make_organization("Acme")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    slug = f"acme-{org.hex[-8:]}"
    opened = await admin.put(
        "/api/v1/organization/careers",
        json={"slug": slug, "enabled": True, "intro": "We build tools.", "privacy_url": None},
    )
    assert opened.status_code == 200, opened.text
    job = await make_job(recruiter)
    return Scene(org=org, admin=admin, recruiter=recruiter, job=job, slug=slug)


async def make_job(recruiter: AsyncClient, *, publish: bool = True, **extra: Any) -> str:
    made = await recruiter.post(
        "/api/v1/jobs",
        json={
            "title": "Backend Engineer",
            "location": "Pune",
            "description": "Look after our services.",
            "work_model": "hybrid",
            "skills": [{"name": "Python"}],
            **extra,
        },
    )
    assert made.status_code == 201, made.text
    job = str(made.json()["id"])
    opened = await recruiter.post(f"/api/v1/jobs/{job}/status", json={"status": "open"})
    assert opened.status_code == 200, opened.text
    if publish:
        await show(recruiter, job)
    return job


async def show(recruiter: AsyncClient, job: str, **extra: Any) -> dict[str, Any]:
    body = {"published": True, "closes_on": None, "questions": QUESTIONS, **extra}
    shown = await recruiter.put(f"/api/v1/jobs/{job}/posting", json=body)
    assert shown.status_code == 200, shown.text
    return dict(shown.json())


def solved(ticket: str, bits: int) -> str:
    for number in count():
        digest = hashlib.sha256(f"{ticket}:{number}".encode()).digest()
        if int.from_bytes(digest, "big") >> (256 - bits) == 0:
            return str(number)
    raise AssertionError


async def job_page(client: AsyncClient, scene: Scene, job: str | None = None) -> dict[str, Any]:
    found = await client.get(f"/api/v1/careers/{scene.slug}/jobs/{job or scene.job}")
    assert found.status_code == 200, found.text
    return dict(found.json())


async def send(
    client: AsyncClient,
    scene: Scene,
    *,
    email: str = "asha@example.test",
    headers: dict[str, str] | None = None,
    resume: tuple[str, bytes] | None = ("cv.docx", RESUME),
    work: bool = True,
    ticket: str | None = None,
    **fields: Any,
) -> Response:
    form = (await job_page(client, scene))["form"]
    ticket = ticket or form["ticket"]
    data: dict[str, Any] = {
        "name": "Asha R",
        "email": email,
        "phone": "+91 98765 43210",
        "agree": ["application", "ai_screening"],
        "answer_start": "yes",
        "ticket": ticket,
        **({"solution": solved(ticket, form["work_bits"])} if work else {}),
        **fields,
    }
    return await client.post(
        f"/api/v1/careers/{scene.slug}/jobs/{scene.job}/applications",
        data=data,
        files={"resume": (*resume, "application/octet-stream")} if resume else None,
        headers=headers or {},
    )


async def mails(admin_engine: AsyncEngine, to: str, template: str) -> list[dict[str, str]]:
    async with admin_engine.connect() as conn:
        found = await conn.scalars(
            text(
                "SELECT payload FROM outbox_events WHERE topic = 'mail' "
                "AND payload->>'to' = :to AND payload->>'template' = :template ORDER BY id"
            ),
            {"to": to, "template": template},
        )
    return [opened_context(load_mail_settings(), payload) for payload in found]


async def link(admin_engine: AsyncEngine, to: str = "asha@example.test") -> str:
    *_, last = await mails(admin_engine, to, "careers_confirm")
    found = re.fullmatch(rf"{re.escape(PORTAL)}/careers/confirm/([\w-]+)", last["link"])
    assert found is not None
    return found[1]


async def confirm(client: AsyncClient, admin_engine: AsyncEngine, **who: str) -> dict[str, Any]:
    token = await link(admin_engine, **who)
    done = await client.post(f"/api/v1/careers/confirmations/{token}")
    assert done.status_code == 200, done.text
    return dict(done.json())


async def rows(admin_engine: AsyncEngine, org: UUID, table: str) -> int:
    async with admin_engine.connect() as conn:
        return int(
            await conn.scalar(
                text(f"SELECT count(*) FROM {table} WHERE organization_id = :org"),  # noqa: S608
                {"org": org},
            )
            or 0
        )


# The page


async def test_the_page_is_off_until_an_admin_opens_it(
    signed_in, make_organization, make_user, visitor, audit_count
) -> None:
    org = await make_organization("Globex")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    settings = (await admin.get("/api/v1/organization/careers")).json()
    assert settings["enabled"] is False and settings["saved"] is False
    assert settings["slug"].startswith("globex-") and settings["jobs_shown"] == 0
    guest = visitor()
    assert (await guest.get(f"/api/v1/careers/{settings['slug']}")).status_code == 404

    saved = await admin.put(
        "/api/v1/organization/careers",
        json={**settings, "enabled": True, "privacy_url": "https://globex.example/privacy"},
    )
    assert saved.json()["url"] == f"{PORTAL}/careers/{settings['slug']}"
    page = (await guest.get(f"/api/v1/careers/{settings['slug'].upper()}")).json()
    assert page["organization"]["brand"]["name"] == "Globex" and page["jobs"] == []
    assert page["organization"]["privacy_url"] == "https://globex.example/privacy"
    assert await audit_count(org, "careers.page_changed") == 1

    await admin.put("/api/v1/organization/careers", json={**settings, "enabled": False})
    assert (await guest.get(f"/api/v1/careers/{settings['slug']}")).status_code == 404


async def test_an_address_belongs_to_one_organisation(
    acme: Scene, signed_in, make_organization, make_user
) -> None:
    other = await make_organization("Globex")
    admin = await signed_in(other, await make_user(other, roles=["org_admin"]))
    taken = await admin.put(
        "/api/v1/organization/careers", json={"slug": acme.slug, "enabled": True}
    )
    assert taken.status_code == 409 and taken.json()["code"] == "slug-taken"
    assert taken.json()["errors"][0]["pointer"] == "#/slug"
    assert (await admin.get("/api/v1/organization/careers")).json()["saved"] is False


async def test_only_what_the_recruiter_shows_is_there(acme: Scene, visitor) -> None:
    guest = visitor()
    hidden = await make_job(acme.recruiter, publish=False, title="Secret role")
    page = (await guest.get(f"/api/v1/careers/{acme.slug}")).json()
    assert [job["id"] for job in page["jobs"]] == [acme.job] and page["total"] == 1
    assert set(page["jobs"][0]) == {
        "id",
        "title",
        "location",
        "work_model",
        "employment_type",
        "department",
        "posted_at",
        "closes_on",
    }
    assert (await guest.get(f"/api/v1/careers/{acme.slug}/jobs/{hidden}")).status_code == 404
    assert (await guest.get(f"/api/v1/careers/{acme.slug}/jobs/{uuid4()}")).status_code == 404

    found = await job_page(guest, acme)
    assert found["is_open"] and found["description"] == "Look after our services."
    assert [question["id"] for question in found["form"]["questions"]] == ["start", "why"]
    assert [ask["required"] for ask in found["form"]["consents"]] == [True, True, False]
    sitemap = (await guest.get(f"/api/v1/careers/{acme.slug}/sitemap")).json()
    assert [job["id"] for job in sitemap["jobs"]] == [acme.job]

    # Taken off: gone, not "closed".
    await show(acme.recruiter, acme.job, published=False)
    assert (await guest.get(f"/api/v1/careers/{acme.slug}/jobs/{acme.job}")).status_code == 404


async def test_the_list_is_narrowed_and_paged(acme: Scene, visitor) -> None:
    await make_job(acme.recruiter, title="Data Analyst", location="Chennai", work_model="remote")
    await make_job(acme.recruiter, title="100% Designer", location="Pune", work_model=None)
    guest = visitor()

    async def titles(**params: Any) -> list[str]:
        found = (await guest.get(f"/api/v1/careers/{acme.slug}", params=params)).json()
        assert found["total"] == len(found["jobs"])
        return [job["title"] for job in found["jobs"]]

    assert await titles() == ["100% Designer", "Data Analyst", "Backend Engineer"]
    assert await titles(q="engineer pune") == ["Backend Engineer"]
    assert await titles(q="100%") == ["100% Designer"] and await titles(q="_") == []
    assert await titles(location="Chennai") == ["Data Analyst"]
    assert await titles(work_model="hybrid", employment_type="full_time") == ["Backend Engineer"]
    first = (await guest.get(f"/api/v1/careers/{acme.slug}", params={"limit": 2})).json()
    assert first["total"] == 3 and first["filters"]["locations"] == ["Chennai", "Pune"]
    assert first["filters"]["work_models"] == ["hybrid", "remote"]
    more = {"limit": 2, "cursor": first["next_cursor"]}
    rest = (await guest.get(f"/api/v1/careers/{acme.slug}", params=more)).json()
    assert [job["title"] for job in rest["jobs"]] == ["Backend Engineer"]


async def test_a_job_closes_with_the_job_and_on_its_last_day(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    today = datetime.now(UTC).date()
    past = await acme.recruiter.put(
        f"/api/v1/jobs/{acme.job}/posting",
        json={"published": True, "closes_on": str(today - timedelta(days=2))},
    )
    assert past.status_code == 422 and past.json()["code"] == "date-passed"
    shown = await show(acme.recruiter, acme.job, closes_on=str(today + timedelta(days=5)))
    assert shown["shown"] and shown["url"] == f"{PORTAL}/careers/{acme.slug}/jobs/{acme.job}"
    ticket = (await job_page(guest, acme))["form"]["ticket"]
    path = f"/api/v1/careers/{acme.slug}/jobs/{acme.job}/applications"

    async def is_closed() -> bool:
        found = await job_page(guest, acme)
        listed = (await guest.get(f"/api/v1/careers/{acme.slug}")).json()["total"]
        sent = await guest.post(path, data={"ticket": ticket, "name": "Asha"})
        return (
            not found["is_open"]
            and found["form"] is None
            and found["description"] == ""
            and listed == 0
            and sent.status_code == 410
        )

    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE job_postings SET closes_on = :day WHERE job_id = :job"),
            {"day": date(2026, 1, 1), "job": UUID(acme.job)},
        )
    assert await is_closed()
    assert not (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/posting")).json()["shown"]
    await show(acme.recruiter, acme.job, closes_on=None)
    assert not await is_closed()
    await acme.recruiter.post(f"/api/v1/jobs/{acme.job}/status", json={"status": "closed"})
    assert await is_closed()


async def test_the_pay_is_shown_only_when_asked(acme: Scene, visitor) -> None:
    refused = await acme.recruiter.put(
        f"/api/v1/jobs/{acme.job}/posting", json={"published": True, "show_salary": True}
    )
    assert refused.status_code == 422 and refused.json()["code"] == "no-salary"
    changed = await acme.recruiter.patch(
        f"/api/v1/jobs/{acme.job}",
        json={"salary_min": 1200000, "salary_max": 1800000, "salary_currency": "INR"},
    )
    assert changed.status_code == 200, changed.text
    guest = visitor()
    await show(acme.recruiter, acme.job)
    assert (await job_page(guest, acme))["salary"] is None
    await show(acme.recruiter, acme.job, show_salary=True)
    assert (await job_page(guest, acme))["salary"] == {
        "minimum": 1200000,
        "maximum": 1800000,
        "currency": "INR",
    }


# Applying


async def test_from_the_form_to_a_candidate_of_the_job(
    acme: Scene, visitor, services: DocumentServices, admin_engine: AsyncEngine, audit_count
) -> None:
    guest = visitor()
    sent = await send(guest, acme, answer_why="I like services.")
    assert sent.status_code == 202 and sent.json() == {"status": "check-email"}
    # Nothing counts yet, and nobody sees it.
    assert await rows(admin_engine, acme.org, "candidates") == 0
    assert await rows(admin_engine, acme.org, "applications") == 0
    assert await rows(admin_engine, acme.org, "documents") == 0

    # Opening the link changes nothing: mail programs open links.
    token = await link(admin_engine)
    looked = (await guest.get(f"/api/v1/careers/confirmations/{token}")).json()
    assert looked["state"] == "waiting" and looked["job_title"] == "Backend Engineer"
    assert looked["filename"] == "cv.docx" and looked["account_token"] is None
    assert await rows(admin_engine, acme.org, "applications") == 0

    done = await confirm(guest, admin_engine)
    assert done["state"] == "confirmed" and done["account_token"]
    listed = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/applications")).json()["items"]
    [application] = listed
    assert application["candidate"]["name"] == "Asha R" and application["stage"] == "uploaded"
    again = await guest.post(f"/api/v1/careers/confirmations/{token}")
    assert again.json()["state"] == "confirmed" and again.json()["account_token"] is None
    assert await rows(admin_engine, acme.org, "applications") == 1
    assert await audit_count(acme.org, "careers.applied") == 1

    # The resume goes the way of every upload.
    [resume] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/resumes")).json()["items"]
    await process_document(services, acme.org, UUID(resume["id"]))
    [application] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/applications")).json()[
        "items"
    ]
    assert application["stage"] == "parsed"
    assert application["candidate"]["skills"] == ["Python"]
    async with admin_engine.connect() as conn:
        source = await conn.scalar(
            text("SELECT source FROM applications WHERE organization_id = :o"), {"o": acme.org}
        )
    assert source == "careers"

    # The recruiter reads what was sent, with the questions as they were asked.
    await show(acme.recruiter, acme.job, questions=[])
    path = f"/api/v1/applications/{application['id']}/sent-forms"
    [form] = (await acme.recruiter.get(path)).json()
    assert [(a["label"], a["answer"]) for a in form["answers"]] == [
        ("Can you start in March?", "yes"),
        ("Why this job?", "I like services."),
    ]
    assert form["phone"] == "9876543210" and form["future_jobs"] is False


async def test_the_portal_says_where_it_stands(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    await send(guest, acme)
    done = await confirm(guest, admin_engine)
    *_, receipt = await mails(admin_engine, "asha@example.test", "careers_received")
    assert receipt["job"] == "Backend Engineer" and "/invitation/" in receipt["link"]
    chosen = await guest.post(
        "/api/v1/portal/auth/password/set",
        json={"token": done["account_token"], "password": PASSWORD},
    )
    assert chosen.status_code == 204, chosen.text

    async def state() -> str:
        [one] = (await guest.get("/api/v1/portal/applications")).json()
        assert one["job_title"] == "Backend Engineer" and set(one) == {
            "id",
            "job_title",
            "applied_at",
            "updated_at",
            "state",
            "job_open",
        }
        return str(one["state"])

    assert await state() == "received"
    async with admin_engine.begin() as conn:
        # Decided, but nobody has written to them: the portal doesn't tell it first.
        await conn.execute(
            text(
                "UPDATE applications SET stage = 'rejected', hiring_status = 'rejected' "
                "WHERE organization_id = :o"
            ),
            {"o": acme.org},
        )
    assert await state() == "in_review"
    # Someone signed in to the portal can apply too: the form uses no session.
    assert guest.cookies.get(PORTAL_CSRF_COOKIE)
    assert (await send(guest, acme)).status_code == 202


async def test_a_second_application_is_added_to_the_first(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    first = await send(guest, acme)
    assert (await confirm(guest, admin_engine))["state"] == "confirmed"
    second = await send(guest, acme, resume=("newer.docx", word_file("Asha", "Go")))
    # The form's answer doesn't say that they applied before; the mailbox's owner is told.
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert (await confirm(guest, admin_engine))["state"] == "repeated"
    assert await rows(admin_engine, acme.org, "applications") == 1
    assert await rows(admin_engine, acme.org, "documents") == 2
    *_, receipt = await mails(admin_engine, "asha@example.test", "careers_received")
    assert receipt["repeated"] == "yes"
    [application] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/applications")).json()[
        "items"
    ]
    path = f"/api/v1/applications/{application['id']}/sent-forms"
    sent = (await acme.recruiter.get(path)).json()
    assert [(one["filename"], one["repeated"]) for one in sent] == [
        ("newer.docx", True),
        ("cv.docx", False),
    ]


async def test_nobody_writes_into_another_persons_record(
    acme: Scene, visitor, services: DocumentServices, admin_engine: AsyncEngine
) -> None:
    """The same file, name and phone number, from another mailbox: another person, noted as a
    possible duplicate, and the first one's record stays as it was."""
    guest = visitor()
    await send(guest, acme)
    await confirm(guest, admin_engine)
    [first] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/resumes")).json()["items"]
    await process_document(services, acme.org, UUID(first["id"]))
    await send(guest, acme, email="mallory@example.test")
    await confirm(guest, admin_engine, to="mallory@example.test")
    listed = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/resumes")).json()["items"]
    [second] = [one for one in listed if one["id"] != first["id"]]
    await process_document(services, acme.org, UUID(second["id"]))
    async with admin_engine.connect() as conn:
        people = (
            await conn.execute(
                text(
                    "SELECT id, email, resume_document_id, flags->>'possible_duplicate_of' maybe "
                    "FROM candidates WHERE organization_id = :o ORDER BY created_at"
                ),
                {"o": acme.org},
            )
        ).all()
    asha, mallory = people
    assert (asha.email, str(asha.resume_document_id)) == ("asha@example.test", first["id"])
    assert (mallory.email, str(mallory.resume_document_id)) == (
        "mallory@example.test",
        second["id"],
    )
    assert asha.maybe is None and mallory.maybe == str(asha.id)


async def test_the_choice_for_later_jobs_is_kept_by_itself(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    await send(guest, acme)
    await confirm(guest, admin_engine)
    assert await rows(admin_engine, acme.org, "future_job_consents") == 0
    for _ in range(2):  # one that stands, however often they tick it
        await send(guest, acme, agree=["application", "ai_screening", "future_jobs"])
        await confirm(guest, admin_engine)
    async with admin_engine.connect() as conn:
        [kept] = (
            await conn.execute(
                text(
                    "SELECT * FROM future_job_consents WHERE organization_id = :o "
                    "AND withdrawn_at IS NULL"
                ),
                {"o": acme.org},
            )
        ).all()
    assert kept.channel == "careers" and kept.withdrawn_at is None
    assert kept.wording.startswith("Acme may also keep my details for up to 365 days")
    assert kept.keep_until > datetime.now(UTC) + timedelta(days=360)


# What is refused


async def test_the_form_says_what_to_put_right(acme: Scene, visitor, blobs: MemoryBlobs) -> None:
    guest = visitor()
    wrong: list[tuple[dict[str, Any], str, str]] = [
        ({"name": " "}, "name-required", "name"),
        ({"email": "asha@example"}, "email-invalid", "email"),
        ({"email": "a@b.test\r\nBcc: x@y.test"}, "email-invalid", "email"),
        ({"phone": "12"}, "phone-invalid", "phone"),
        ({"answer_start": ""}, "answer-required", "answers/start"),
        ({"agree": ["application"]}, "consent-required", "agree/ai_screening"),
        ({"resume": None}, "resume-empty", "resume"),
        ({"resume": ("cv.pdf", b"MZ\x90\x00 not a pdf")}, "resume-unsupported-type", "resume"),
        ({"resume": ("cv.html", b"<!doctype html><p>x")}, "resume-unsupported-type", "resume"),
        (
            {"resume": ("cv.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024))},
            "resume-too-large",
            "resume",
        ),
        ({"ticket": "nonsense"}, "form-stale", "ticket"),
    ]
    for fields, code, field in wrong:
        refused = await send(guest, acme, **fields)
        assert (refused.status_code, refused.json()["code"]) == (422, code), refused.text
        assert refused.json()["errors"][0]["pointer"] == f"#/{field}"
    assert blobs.blobs == {}


async def test_a_browser_without_scripts_gets_pages(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    page = f"/careers/{acme.slug}/jobs/{acme.job}"
    refused = await send(guest, acme, name="", headers=PAGE, work=False)
    assert refused.status_code == 303
    assert refused.headers["location"] == f"{page}?problem=name-required&field=name#apply"
    sent = await send(guest, acme, headers=PAGE, work=False)
    assert (sent.status_code, sent.headers["location"]) == (303, f"{page}/sent")
    token = await link(admin_engine)
    done = await guest.post(f"/api/v1/careers/confirmations/{token}", headers=PAGE)
    assert (done.status_code, done.headers["location"]) == (303, f"/careers/confirm/{token}")
    assert await rows(admin_engine, acme.org, "applications") == 1
    lost = await guest.post("/api/v1/careers/confirmations/unknown", headers=PAGE)
    assert lost.headers["location"] == "/careers/confirm/unknown"


async def test_programs_are_kept_out(
    acme: Scene, visitor, admin_engine: AsyncEngine, blobs: MemoryBlobs, monkeypatch
) -> None:
    guest = visitor()
    # The field people don't see: the same answer, and nothing kept.
    trapped = await send(guest, acme, home_page="https://spam.example")
    assert (trapped.status_code, trapped.json()) == (202, {"status": "check-email"})
    assert blobs.blobs == {} and await rows(admin_engine, acme.org, "careers_applications") == 0

    # The same form twice is one application.
    ticket = (await job_page(guest, acme))["form"]["ticket"]
    for _ in range(2):
        assert (await send(guest, acme, ticket=ticket)).status_code == 202
    assert await rows(admin_engine, acme.org, "careers_applications") == 1
    # Someone who went back to correct the address is asked for a new form, not told it was sent.
    corrected = await send(guest, acme, ticket=ticket, email="asha.r@example.test")
    assert (corrected.status_code, corrected.json()["code"]) == (422, "form-stale")

    # Sooner than a person could.
    monkeypatch.setattr(forms, "LEAST_SECONDS", 3)
    quick = await send(guest, acme)
    assert quick.status_code == 409 and quick.json()["code"] == "form-too-fast"


async def test_fewer_are_taken_without_the_work(acme: Scene, visitor) -> None:
    guest = visitor()
    answers = [
        (await send(guest, acme, email=f"p{n}@example.test", work=False)).status_code
        for n in range(routes.PLAIN_BY_IP.limit + 1)
    ]
    assert answers == [202] * routes.PLAIN_BY_IP.limit + [429]
    assert (await send(guest, acme, email="last@example.test")).status_code == 202


async def test_a_mailbox_is_never_flooded_and_the_sender_isnt_told(
    acme: Scene, visitor, admin_engine: AsyncEngine
) -> None:
    limit = routes.MAILS_BY_MAILBOX.limit
    for _ in range(limit + 2):  # each from another address
        assert (await send(visitor(), acme, email="flooded@example.test")).json() == {
            "status": "check-email"
        }
    assert len(await mails(admin_engine, "flooded@example.test", "careers_confirm")) == limit
    assert await rows(admin_engine, acme.org, "careers_applications") == limit + 2


async def test_only_our_own_pages_may_send_the_form(acme: Scene, visitor) -> None:
    guest = visitor()
    for origin in ("https://evil.example", "https://app.hirevion.localhost", "null"):
        refused = await send(guest, acme, headers={"Origin": origin})
        assert refused.status_code == 403 and refused.json()["code"] == "csrf-failed"
        confirmed = await guest.post("/api/v1/careers/confirmations/x", headers={"Origin": origin})
        assert confirmed.status_code == 403


# Keeping it apart, and deleting it


async def test_organisations_dont_meet(
    acme: Scene, signed_in, make_organization, make_user, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    await send(guest, acme)
    await confirm(guest, admin_engine)
    [application] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/applications")).json()[
        "items"
    ]
    other = await make_organization("Globex")
    admin = await signed_in(other, await make_user(other, roles=["org_admin"]))
    slug = f"globex-{other.hex[-8:]}"
    await admin.put("/api/v1/organization/careers", json={"slug": slug, "enabled": True})
    assert (await admin.get(f"/api/v1/jobs/{acme.job}/posting")).status_code == 404
    put = await admin.put(f"/api/v1/jobs/{acme.job}/posting", json={"published": False})
    assert put.status_code == 404
    path = f"/api/v1/applications/{application['id']}/sent-forms"
    assert (await admin.get(path)).status_code == 404
    # Its page doesn't show the other's job either.
    assert (await guest.get(f"/api/v1/careers/{slug}/jobs/{acme.job}")).status_code == 404
    assert (await guest.get(f"/api/v1/careers/{slug}")).json()["total"] == 0


async def test_a_recruiter_reads_only_their_own_jobs_forms(
    acme: Scene, signed_in, make_user, visitor, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    await send(guest, acme)
    await confirm(guest, admin_engine)
    [application] = (await acme.recruiter.get(f"/api/v1/jobs/{acme.job}/applications")).json()[
        "items"
    ]
    user = await make_user(acme.org, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": user}
        )
    colleague = await signed_in(acme.org, user)
    path = f"/api/v1/applications/{application['id']}/sent-forms"
    assert (await colleague.get(path)).status_code == 404
    assert (await colleague.get(f"/api/v1/jobs/{acme.job}/posting")).status_code == 404


async def test_what_nobody_confirms_is_deleted(
    acme: Scene, visitor, app_db: Database, blobs: MemoryBlobs, admin_engine: AsyncEngine
) -> None:
    guest = visitor()
    await send(guest, acme)
    await confirm(guest, admin_engine)
    await send(guest, acme, email="ravi@example.test")
    token = await link(admin_engine, "ravi@example.test")
    assert len(blobs.blobs) == 2
    sweeper = CareersSweeper(app_db, blobs)
    await sweeper.run_once()
    assert await rows(admin_engine, acme.org, "careers_applications") == 2  # there is time still
    later = datetime.now(UTC) + timedelta(hours=49)
    assert await sweeper.run_once(later) >= 1
    assert await rows(admin_engine, acme.org, "careers_applications") == 1
    assert len(blobs.blobs) == 1
    gone = await guest.post(f"/api/v1/careers/confirmations/{token}")
    assert gone.status_code == 404 and gone.json()["code"] == "careers-link-not-found"
    async with admin_engine.connect() as conn:
        left = await conn.scalar(
            text("SELECT count(*) FROM mail_deliveries WHERE address = 'ravi@example.test'")
        )
    assert left == 0


async def test_an_erased_person_takes_their_form_along(
    acme: Scene, visitor, app_db: Database, blobs: MemoryBlobs, admin_engine: AsyncEngine
) -> None:
    from hirevion_core.access.actor import Actor
    from hirevion_core.governance.dsr import erase, export_bundle

    class Files(MemoryBlobs):
        async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
            return 0

    guest = visitor()
    await send(guest, acme, answer_why="I like services.")
    await confirm(guest, admin_engine)
    async with app_db.tenant(acme.org) as session:
        candidate = await session.scalar(text("SELECT id FROM candidates"))
        actor = Actor(uuid4(), acme.org, frozenset())
        bundle = await export_bundle(session, actor, candidate, now=datetime.now(UTC))
    [form] = bundle["tables"]["careers_applications"]
    assert form["answers"][1]["answer"] == "I like services." and "token_hash" not in form
    files = Files()
    files.blobs = blobs.blobs
    async with app_db.tenant(acme.org) as session:
        await erase(session, actor, candidate, blobs=files)
    assert await rows(admin_engine, acme.org, "careers_applications") == 0
    assert blobs.blobs == {}
