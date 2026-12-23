"""Resumes in other languages through the real pipeline and screening (audit Q105, ADR-0136): from
the file to the score, which is the one the English resume gets."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from PIL import Image
from sqlalchemy import select

from hirevion_core.access.actor import Actor
from hirevion_core.access.scope import ResourceScope
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM, MockOCR
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiUnavailable, ChatMessage
from hirevion_core.candidates.search import SearchFilters, search
from hirevion_core.db.session import Database
from hirevion_core.documents import intake
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput
from hirevion_core.models import Application, Document, Job, ScreeningResult
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.evidence import PURPOSE as EVIDENCE
from hirevion_core.storage.paths import BlobPath

from ..language_resumes import RESUMES, answer, lines_of, pdf_of, text_of
from ..test_languages import POLISH

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
ENGLISH = RESUMES["en"]


class MemoryBlobs:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put(self, path: BlobPath, data: bytes, content_type: str) -> None:
        self.blobs[str(path)] = data

    async def get(self, path: BlobPath) -> bytes:
        return self.blobs[str(path)]

    async def delete(self, path: BlobPath) -> None:
        self.blobs.pop(str(path), None)


def parse_answer(messages: Sequence[ChatMessage]) -> Any:
    sent = messages[-1]["content"]
    return answer(next(code for code in RESUMES if RESUMES[code]["duty"] in sent))


def judge(messages: Sequence[ChatMessage]) -> Any:
    """Says the resume shows the responsibility, and quotes the line that does."""
    sent = messages[-1]["content"]
    criterion = re.search(r"C\d+(?=[^\n]*Build payment APIs)", sent)
    line = sent.index(ENGLISH["duty"])
    passage = re.findall(r"\bP\d+\b", sent[:line])[-1]
    assert criterion is not None
    return {
        "verdicts": [
            {
                "criterion": criterion.group(),
                "status": "match",
                "evidence": [{"passage": passage, "quote": ENGLISH["duty"]}],
                "reasoning": "It says so",
                "confidence": "high",
            }
        ]
    }


@pytest.fixture
def ai(app_db: Database) -> AiServices:
    services = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(services.llm, MockLLM)
    services.llm.scripted["resume.parse"] = parse_answer
    services.llm.scripted[EVIDENCE] = judge
    return services


@pytest.fixture
def services(app_db: Database, ai: AiServices) -> DocumentServices:
    return DocumentServices(db=app_db, blobs=MemoryBlobs(), scanner=FakeScanner(), ai=ai)


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user: Any) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


async def a_job(app_db: Database, acme: Actor) -> Job:
    async with app_db.tenant(acme.organization_id) as session:
        return await jobs.create_job(
            session,
            acme,
            JobChanges(
                title="Backend Engineer",
                location="Bengaluru",
                experience_min=Decimal(4),
                responsibilities=["Build payment APIs"],
                skills=[
                    SkillInput("Python", mandatory=True),
                    SkillInput("Django"),
                    SkillInput("Kafka"),
                ],
                requirements=[
                    RequirementInput("relocation", "Lives in or moves to Bengaluru"),
                    RequirementInput("experience", "At least 4 years", mandatory=True),
                ],
            ),
        )


async def read(
    services: DocumentServices, acme: Actor, job: Job, data: bytes, name: str
) -> Document:
    async with services.db.tenant(acme.organization_id) as session:
        document = await intake.submit_resume_file(
            session, acme, job.id, data, name, services.blobs
        )
    await process_document(services, acme.organization_id, document.id)
    async with services.db.tenant(acme.organization_id) as session:
        return await session.get_one(Document, document.id)


async def screened(services: DocumentServices, acme: Actor, document: Document) -> ScreeningResult:
    async with services.db.tenant(acme.organization_id) as session:
        application = await session.scalar(
            select(Application.id).where(Application.document_id == document.id)
        )
    assert application is not None
    result = await screen_application(services.db, services.ai, acme.organization_id, application)
    assert result is not None
    return result


async def test_the_score_is_the_same_in_every_language(
    services: DocumentServices, acme: Actor
) -> None:
    job = await a_job(services.db, acme)
    seen: dict[str, Any] = {}
    for code in RESUMES:
        document = await read(services, acme, job, pdf_of(lines_of(code)), f"{code}.pdf")
        assert (document.status, document.language) == ("parsed", code)
        result = await screened(services, acme, document)
        assert result.criteria is not None and result.eligibility is not None
        seen[code] = (
            result.score,
            result.match_category,
            result.categories,
            result.relevant_months,
            result.strengths,
            [(item["key"], item["status"]) for item in result.eligibility["items"]],
        )
        # What it rests on is shown in the resume's own words, with the English beside them.
        (responsibility,) = [c for c in result.criteria["criteria"] if c["status"] == "match"]
        (cited,) = responsibility["evidence"]
        assert cited["quote"] == ENGLISH["duty"]
        moving = next(i for i in result.eligibility["items"] if i["kind"] == "relocation")
        assert (moving["status"], moving["quote"]) == ("pass", ENGLISH["relocate"])
        if code == "en":
            assert "original" not in cited and "original" not in moving
        else:
            assert cited["original"] == RESUMES[code]["duty"]
            assert moving["original"] == RESUMES[code]["relocate"]
        assert result.versions["language"] == code
        assert {"reason": "language-untested"} not in result.warnings
    assert seen["en"][0] > 60
    for code, found in seen.items():
        assert found == seen["en"], code


async def test_a_picture_of_a_resume_is_read_in_its_own_language(
    services: DocumentServices, acme: Actor
) -> None:
    ocr = services.ai.ocr
    assert isinstance(ocr, MockOCR)
    ocr.scripted["resume.ocr"] = text_of("ta")
    picture = BytesIO()
    Image.new("L", (600, 800), 255).save(picture, "PNG")
    job = await a_job(services.db, acme)
    document = await read(services, acme, job, picture.getvalue(), "scan.png")
    assert (document.status, document.language) == ("parsed", "ta")
    assert document.text is not None and RESUMES["ta"]["duty"] in document.text
    assert ocr.calls == 1


async def test_a_pdf_in_the_drawn_order_is_read_from_its_picture(
    services: DocumentServices, acme: Actor
) -> None:
    """An old Hindi PDF keeps the vowel sign before its letter: its text is not the resume's."""
    ocr = services.ai.ocr
    assert isinstance(ocr, MockOCR)
    ocr.scripted["resume.ocr"] = text_of("hi")
    drawn = [re.sub("(.)\u093f", "\u093f\\1", line) for line in lines_of("hi")]
    job = await a_job(services.db, acme)
    document = await read(services, acme, job, pdf_of(drawn), "old.pdf")
    assert ocr.calls == 1
    assert document.text is not None and RESUMES["hi"]["duty"] in document.text


async def test_it_is_found_in_english_and_in_its_own_language(
    services: DocumentServices, acme: Actor
) -> None:
    job = await a_job(services.db, acme)
    document = await read(services, acme, job, pdf_of(lines_of("hi")), "hi.pdf")
    await read(services, acme, job, pdf_of(lines_of("de")), "de.pdf")
    everything = ResourceScope(acme.user_id, organization_wide=True, team_ids=frozenset())
    async with services.db.tenant(acme.organization_id) as session:
        for words, count in (
            ("Priya Sharma", 1),  # her name in Latin letters
            ("प्रिया शर्मा", 1),
            ("भुगतान", 1),
            ("Zahlungs", 1),
            ("payment APIs", 2),
        ):
            page = await search(session, everything, SearchFilters(words=words), limit=10)
            assert len(page.found) == count, words
        page = await search(session, everything, SearchFilters(words="relocate"), limit=10)
        hit = next(one for one in page.found if one.candidate.id == document.candidate_id)
        assert "relocate" in "".join(text for text, _ in hit.excerpt).lower()


async def test_a_language_nobody_tried_is_said_to_be_one(
    services: DocumentServices, acme: Actor
) -> None:
    """Polish is read like any other, and the recruiter is asked to read it themselves."""
    assert isinstance(services.ai.llm, MockLLM)
    services.ai.llm.scripted["resume.parse"] = lambda _: {
        "name": {"value": "Zofia Nowak", "quote": "Zofia Nowak", "translation": None},
        "skills": [
            {
                "name": "Python",
                "quote": "Umiejętności: Python, Django, PostgreSQL",
                "translation": "Skills: Python",
            }
        ],
    }
    services.ai.llm.scripted.pop(EVIDENCE)
    job = await a_job(services.db, acme)
    document = await read(services, acme, job, pdf_of(POLISH.split("\n")), "pl.pdf")
    assert (document.status, document.language) == ("parsed", "und")
    result = await screened(services, acme, document)
    assert {"reason": "language-untested"} in result.warnings


# A reading that stops half-way (ADR-0132)


async def test_a_refused_call_doesnt_cost_the_parse_again(
    services: DocumentServices, acme: Actor
) -> None:
    llm, embeddings, ocr = services.ai.llm, services.ai.embeddings, services.ai.ocr
    assert isinstance(llm, MockLLM) and isinstance(ocr, MockOCR)
    ocr.scripted["resume.ocr"] = text_of("fr")

    def refuse(texts: list[str]) -> Any:
        raise AiUnavailable("busy")

    embeddings.scripted["resume.embed"] = refuse  # type: ignore[attr-defined]
    picture = BytesIO()
    Image.new("L", (600, 800), 255).save(picture, "PNG")
    job = await a_job(services.db, acme)
    with pytest.raises(AiUnavailable):
        await read(services, acme, job, picture.getvalue(), "scan.png")
    async with services.db.tenant(acme.organization_id) as session:
        waiting = (await session.scalars(select(Document))).one()
        assert waiting.status == "parsing" and waiting.reading is not None
        assert waiting.extraction is None and waiting.candidate_id is None

    del embeddings.scripted["resume.embed"]  # type: ignore[attr-defined]
    calls = llm.calls
    await process_document(services, acme.organization_id, waiting.id)
    assert (llm.calls, ocr.calls) == (calls, 1)  # neither read nor parsed again
    async with services.db.tenant(acme.organization_id) as session:
        done = await session.get_one(Document, waiting.id)
        assert (done.status, done.reading) == ("parsed", None)
        assert done.flags["pii"] == waiting.flags["pii"]
        assert done.extraction is not None
        assert done.extraction["positions"][0]["original"] == RESUMES["fr"]["job"]
