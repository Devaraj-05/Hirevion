"""The hybrid matching engine end to end (C8-38, ADR-0096): passages embedded once per resume and
per job version, pgvector retrieval, the deterministic skill matrix, one checked evidence call, and
experience relevance."""

import hashlib
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from hirevion_core.access.actor import Actor
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockEmbeddings, MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.models import Application, Candidate, Document, DocumentPassage, Job
from hirevion_core.screening import passages
from hirevion_core.screening.evidence import PURPOSE as EVIDENCE
from hirevion_core.screening.matching import match_application

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

RESUME = (
    "Asha Rao\nasha.rao@example.test\n\n"
    "Summary\nAsha Rao: backend engineer building payment APIs\n\n"
    "Experience\nSenior Backend Engineer, Acme Payments (2020-01 - 2024-12)\n"
    "- Built payment APIs in Python for UPI transfers\nPython, Next.js\n\n"
    "Projects\nCluster autoscaler for Kubernetes workloads\n"
)
PROFILE = {
    "name": {"value": "Asha Rao", "quote": "Asha Rao"},
    "summary": {
        "value": "Backend engineer",
        "quote": "Asha Rao: backend engineer building payment APIs",
    },
    "skills": [{"name": "Python", "years": None, "quote": "Python"}],
    "positions": [
        {
            "company": "Acme Payments",
            "title": "Senior Backend Engineer",
            "start": "2020-01",
            "end": "2024-12",
            "quote": "Senior Backend Engineer, Acme Payments",
            "responsibilities": [
                {"text": "Payment APIs", "quote": "Built payment APIs in Python for UPI transfers"}
            ],
            "technologies": ["Python", "Next.js"],
            "technologies_quote": "Python, Next.js",
        }
    ],
    "projects": [
        {
            "name": "Cluster",
            "quote": "Cluster autoscaler for Kubernetes workloads",
            "technologies": ["Kubernetes"],
            "technologies_quote": "Kubernetes workloads",
        }
    ],
}


def bag(texts: list[str]) -> list[list[float]]:
    """Bag-of-words vectors: texts sharing words are close, as real embeddings would be."""
    out = []
    for text in texts:
        vector = [0.0] * 1536
        vector[0] = 0.05  # never the zero vector
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if len(word) > 2:
                vector[1 + int(hashlib.sha256(word.encode()).hexdigest(), 16) % 1535] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        out.append([value / norm for value in vector])
    return out


def answer(messages: Sequence[ChatMessage]) -> Any:
    """A careful reader: a skill matches only where a proposed passage names it; everything else
    is partly shown by its first proposed passage's first line."""
    sent = messages[-1]["content"]
    texts = dict(re.findall(r'<passage id="(P\d+)" kind="\w+">\n(.*?)\n</passage>', sent, re.S))
    verdicts = []
    for identifier, kind, text, offered in re.findall(
        r"^(C\d+) \| (\w+) \| (.*?) \| passages: (.*)$", sent, re.M
    ):
        cited = [p for p in offered.split(", ") if p in texts and texts[p].strip()]
        if kind == "skill":
            name = text.split(" (")[0]
            cited = [p for p in cited if name.lower() in texts[p].lower()]
            status = "match" if cited else "unknown"
        else:
            status = "match" if kind == "seniority" else "partial"
        evidence = (
            [{"passage": cited[0], "quote": texts[cited[0]].splitlines()[0]}] if cited else []
        )
        verdicts.append(
            {
                "criterion": identifier,
                "status": status if evidence else "unknown",
                "evidence": evidence,
                "reasoning": "Shown in the passage",
                "confidence": "medium",
            }
        )
    return {"verdicts": verdicts}


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
def ai(app_db: Database) -> AiServices:
    services = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(services.llm, MockLLM) and isinstance(services.embeddings, MockEmbeddings)
    services.llm.scripted[EVIDENCE] = answer
    services.embeddings.scripted[passages.RESUME_PURPOSE] = bag
    services.embeddings.scripted[passages.JOB_PURPOSE] = bag
    return services


async def setup(app_db: Database, acme: Actor) -> tuple[Job, Application]:
    async with app_db.tenant(acme.organization_id) as session:
        job = await jobs.create_job(
            session,
            acme,
            JobChanges(
                title="Backend Engineer",
                experience_min=Decimal(4),
                responsibilities=[
                    "Build payment APIs in Python",
                    "Run Kubernetes clusters in production",
                ],
                domain=["Payments"],
                seniority="senior",
                skills=[
                    SkillInput("Python"),
                    SkillInput("React", "preferred"),
                    SkillInput("Kubernetes"),
                    SkillInput("Terraform"),
                ],
            ),
        )
        document = Document(
            organization_id=acme.organization_id,
            kind="resume",
            job_id=job.id,
            sha256="b" * 64,
            text=RESUME,
            status="parsed",
            created_by=acme.user_id,
        )
        session.add(document)
        await session.flush()
        await profiles.build(
            session, document, ResumeResult(PROFILE, 0, "fake"), flags={}, embedding=None
        )
        document.extraction = dict(PROFILE)
        application = await session.scalar(select(Application))
        assert application is not None
        return job, application


async def test_an_application_is_matched_end_to_end(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    sent: list[str] = []

    def recorded(messages: Sequence[ChatMessage]) -> Any:
        sent.append(messages[-1]["content"])
        return answer(messages)

    assert isinstance(ai.llm, MockLLM)
    ai.llm.scripted[EVIDENCE] = recorded
    result = await match_application(app_db, ai, acme.organization_id, application.id, blind=True)
    assert result is not None and result["version"] == 1
    assert ai.llm.calls == 1  # one evidence call per application

    skills = {record["name"]: record for record in result["skills"]}
    assert (skills["Python"]["match"], skills["Python"]["status"]) == ("direct", "match")
    assert (skills["Python"]["source"], skills["Python"]["verdict"]) == ("rules", None)
    assert (skills["React"]["match"], skills["React"]["via"], skills["React"]["status"]) == (
        "related",
        "Next.js",
        "partial",
    )
    assert skills["React"]["verdict"]["status"] == "unknown"  # judged; nothing names React
    assert (skills["Kubernetes"]["match"], skills["Kubernetes"]["level"]) == ("direct", "project")
    assert (skills["Terraform"]["match"], skills["Terraform"]["status"]) == ("none", "no_match")

    criteria = {(item["kind"], item["ordinal"]): item for item in result["criteria"]}
    payments = criteria[("responsibility", 0)]
    assert (payments["status"], payments["level"]) == ("partial", "professional")
    assert payments["evidence"][0]["quote"] == "Senior Backend Engineer, Acme Payments"
    assert payments["retrieved"][0]["similarity"] > payments["retrieved"][-1]["similarity"]
    assert criteria[("seniority", None)]["status"] == "match"
    assert {kind for kind, _ in criteria} == {"responsibility", "projects", "domain", "seniority"}

    experience = result["experience"]
    assert (experience["relevant_positions"], experience["relevant_months"]) == ([0], 60)
    assert experience["seniority"]["alignment"] == "aligned"
    assert experience["best_title_similarity"] > 0

    # Blind: the passages the AI read hold no name.
    assert "Asha" not in sent[0]
    assert {item["kind"] for item in result["passages"].values()} <= {
        "summary",
        "position",
        "project",
    }
    assert result["embedding_model"] == "mock-embedding"


async def test_job_passages_are_embedded_once_per_version_and_retrieval_finds_the_closest(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, application = await setup(app_db, acme)
    await match_application(app_db, ai, acme.organization_id, application.id, blind=False)
    assert isinstance(ai.embeddings, MockEmbeddings)
    calls = ai.embeddings.calls
    await match_application(app_db, ai, acme.organization_id, application.id, blind=False)
    assert ai.embeddings.calls == calls  # nothing embedded twice

    async with app_db.tenant(acme.organization_id) as session:
        found = await passages.retrieve(
            session,
            job_id=job.id,
            job_version=job.version,
            document_id=application.document_id,  # type: ignore[arg-type]
            k=2,
        )
        stored = {
            row.id: row for row in await passages.of_document(session, application.document_id)
        }  # type: ignore[arg-type]
        assert all(len(items) == 2 for items in found.values())
        best = found[("responsibility", 1)][0]  # "Run Kubernetes clusters in production"
        assert stored[best.passage_id].kind == "project"
        assert found[("responsibility", 0)][0].kind == "position"

        await jobs.update_job(
            session, acme, job.id, JobChanges(responsibilities=["Design payment APIs"])
        )
    await match_application(app_db, ai, acme.organization_id, application.id, blind=False)
    async with app_db.tenant(acme.organization_id) as session:
        versions = (
            await session.scalars(
                select(DocumentPassage.job_version)
                .where(DocumentPassage.job_id == job.id)
                .distinct()
                .order_by(DocumentPassage.job_version)
            )
        ).all()
    assert list(versions) == [job.version, job.version + 1]


async def test_another_embedding_model_is_embedded_again_on_both_sides(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, application = await setup(app_db, acme)
    await match_application(app_db, ai, acme.organization_id, application.id, blind=False)
    # The provider moves on, and the resume's passages are embedded anew (as the pipeline does
    # for each new resume): the job's, from the old model, are embedded again to match.
    assert isinstance(ai.embeddings, MockEmbeddings)
    ai.embeddings.model = "another-embedding"
    async with app_db.tenant(acme.organization_id) as session:
        for row in await passages.of_document(session, application.document_id):  # type: ignore[arg-type]
            await session.delete(row)
    result = await match_application(app_db, ai, acme.organization_id, application.id, blind=False)
    assert result is not None and result["embedding_model"] == "another-embedding"
    async with app_db.tenant(acme.organization_id) as session:
        models = set(
            (
                await session.scalars(
                    select(DocumentPassage.model).where(
                        (DocumentPassage.document_id == application.document_id)
                        | (DocumentPassage.job_id == job.id)
                    )
                )
            ).all()
        )
    assert models == {"another-embedding"}
    assert result["criteria"]  # retrieval still proposes passages


async def test_a_resume_that_was_never_read_is_unread(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        document = await session.get_one(Document, application.document_id)
        document.extraction = None
        candidate = await session.get_one(Candidate, application.candidate_id)
        candidate.profile = {}
    result = await match_application(app_db, ai, acme.organization_id, application.id, blind=True)
    assert result is not None
    assert (result["skills"], result["warnings"]) == ([], [{"reason": "resume-unread"}])
    assert isinstance(ai.llm, MockLLM) and ai.llm.calls == 0
    assert (
        await match_application(app_db, ai, acme.organization_id, UUID(int=9), blind=True) is None
    )
