"""The PRD §107 flow end to end on the mock profile (SP-23 D7-5, master plan §16's golden path).

One organisation's whole hiring story through the real API, in order: a job, its description
read and applied, resumes uploaded and parsed, screening with evidence, a shortlist, a template
with coding, strict proctoring and the third eye, an invitation; the candidate signs in like the
desktop with the password they chose behind the invitation's link (and the emailed device code),
asks for text answers and is granted them, and the interview simulator answers a
voice-and-coding interview while sending the desktop's proctoring events and recording
segments; then the evaluation, the
reports, the candidate's own report as a PDF, the recruiter's decision, the audit trail (§97,
the hash chain verified), analytics, and a data-rights request handled.

The AI is the mock with scripted answers; media is the fake LiveKit; blob storage is Azurite.
What this can't reach (the signed installer, a real webcam, a phone) is covered by the desktop
end-to-end suite and recorded in docs/acceptance/prd-105.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.documents.scan import FakeScanner
from hirevion_core.evaluation.service import evaluate_interview
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.screening.runner import handle_screening_event
from hirevion_core.storage.service import StorageService, ensure_storage, load_storage_settings
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.personas import persona
from hirevion_interview_simulator.run import simulate
from hirevion_interview_simulator.telemetry import send_telemetry

from .test_reports_api import FakeRenderer

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

JD = (
    "Backend Engineer\n\nResponsibilities\n- Build and run Python services on PostgreSQL\n\n"
    "Requirements\n- Python\n- SQL\n"
)
# Name, email, skills, an employer (screening may be blind: the AI sees no name), the AI's score.
PEOPLE = {
    "Asha Rao": ("asha.rao@example.test", ["Python", "SQL"], "Orbit Systems", 92),
    "Ravi Kumar": ("ravi.kumar@example.test", ["Go"], "Comet Labs", 30),
    "Meera Iyer": ("meera.iyer@example.test", ["Python"], "Nebula Data", 64),
}


def resume_text(name: str) -> str:
    email, skills, employer, _ = PEOPLE[name]
    return (
        f"{name}\n{email} | Pune\n\nSkills\n{', '.join(skills)}\n\n"
        f"Experience\nEngineer, {employer} (2019 - present)\n"
    )


def parsed_resume(messages: Sequence[ChatMessage]) -> Any:
    content = messages[-1]["content"]
    name = next(n for n in PEOPLE if n in content)
    email, skills, employer, _ = PEOPLE[name]
    return {
        "name": {"value": name, "quote": name},
        "email": {"value": email, "quote": email},
        "skills": [{"name": s, "quote": s} for s in skills],
        "positions": [
            {"company": employer, "title": "Engineer", "current": True, "quote": employer}
        ],
    }


def extracted_jd(messages: Sequence[ChatMessage]) -> Any:
    return {
        "title": "Backend Engineer",
        "required_skills": [
            {"name": "Python", "quote": "Python"},
            {"name": "SQL", "quote": "SQL"},
        ],
        "responsibilities": [
            {"text": "Build and run Python services", "quote": "Build and run Python services"}
        ],
    }


@pytest.fixture
async def storage() -> AsyncIterator[StorageService]:
    settings = load_storage_settings()
    direct = settings.model_copy(update={"storage_public_endpoint": settings.internal_endpoint})
    await ensure_storage(direct, [ORIGIN])
    service = StorageService(direct)
    yield service
    await service.aclose()


@pytest.fixture
def ai(app_db: Database) -> Any:
    built = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(built.llm, MockLLM)
    built.llm.scripted["resume.parse"] = parsed_resume
    built.llm.scripted["jd.extract"] = extracted_jd
    return built


@pytest.fixture
def api(app_db: Database, valkey: Redis, storage: StorageService, ai: Any) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=ai,
        media=FakeMedia(),
        storage=storage,
        pdf=FakeRenderer(),
    )


async def outbox_payloads(engine: AsyncEngine, organization: UUID) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT payload FROM outbox_events WHERE organization_id = :o ORDER BY created_at"
            ),
            {"o": organization},
        )
        # Links and codes wait sealed in the outbox (ADR-0123); opened as the consumer does.
        found = [dict(row[0]) for row in rows]
        return [
            {**p, "context": opened_context(load_mail_settings(), p)} if "context" in p else p
            for p in found
        ]


def found_token(payloads: list[dict[str, Any]], email: str, key: str) -> str:
    """The newest emailed value for `email` (a mail's `context`): the invitation's link, or a
    device code."""
    for payload in reversed(payloads):
        if "template" not in payload or str(payload.get("to", "")).lower() != email:
            continue
        found = (payload.get("context") or {}).get(key)
        if found:
            return str(found)
    shapes = [
        {k: (sorted(v) if isinstance(v, dict) else v) for k, v in p.items() if k != "html"}
        for p in payloads[-4:]
    ]
    raise AssertionError(f"no {key} was emailed to {email}: {shapes}")


def ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


async def test_the_golden_path(
    paced: Any,
    interviewer_for: Any,
    api: FastAPI,
    ai: Any,
    storage: StorageService,
    signed_in: Any,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_user: Any,
) -> None:
    org = await make_organization("Golden Hiring")
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    services = DocumentServices(db=app_db, blobs=storage, scanner=FakeScanner(), ai=ai)

    # 1. A job, with its description read and applied.
    job = ok(await recruiter.post("/api/v1/jobs", json={"title": "Backend Engineer"}), 201)
    job_id = job["id"]
    jd = ok(await recruiter.post(f"/api/v1/jobs/{job_id}/jd", data={"text": JD}), 202)
    await process_document(services, org, UUID(jd["id"]))
    ok(
        await recruiter.post(
            f"/api/v1/jobs/{job_id}/jd/apply",
            json={
                "document_id": jd["id"],
                "title": "Backend Engineer",
                "skills": [{"name": "Python"}, {"name": "SQL"}],
                "responsibilities": ["Build and run Python services"],
            },
        )
    )

    opened = ok(await recruiter.post(f"/api/v1/jobs/{job_id}/status", json={"status": "open"}))
    assert opened["status"] == "open"

    # 2. Resumes uploaded and parsed into candidates of the job.
    for name in PEOPLE:
        uploaded = ok(
            await recruiter.post(
                f"/api/v1/jobs/{job_id}/resumes",
                files={"file": (f"{name}.txt", resume_text(name).encode(), "text/plain")},
            ),
            202,
        )
        await process_document(services, org, UUID(uploaded["id"]))
    applications = ok(await recruiter.get(f"/api/v1/jobs/{job_id}/applications"))["items"]
    assert len(applications) == len(PEOPLE)

    # 3. Screening ranks them, with evidence; the best is shortlisted.
    queued = ok(await recruiter.post(f"/api/v1/jobs/{job_id}/screen", json={}), 202)
    assert queued["queued"] == len(PEOPLE)
    for application in applications:
        await handle_screening_event(
            app_db, ai, org, {"action": "screen", "application_id": application["id"]}
        )
    results = ok(await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results"))["items"]
    top = results[0]
    assert top["candidate"]["name"] == "Asha Rao", [r["candidate"]["name"] for r in results]
    assert top["score"] > results[-1]["score"] and top["skill_match"]
    detail = ok(await recruiter.get(f"/api/v1/applications/{top['application_id']}/screening"))
    # The ranking is explained (PRD section 16): each category's share, each skill's evidence.
    assert detail["result"]["categories"]["must_have"]["contribution"] > 0
    assert {s["name"] for s in detail["result"]["criteria"]["skills"]} == {"Python", "SQL"}
    shortlisted = ok(
        await recruiter.post(
            f"/api/v1/candidates/{top['candidate']['id']}/shortlist", json={"job_id": job_id}
        )
    )
    assert shortlisted["stage"] == "shortlisted"

    # 4. A template: a library question, coding, strict proctoring and the third eye.
    question = ok(
        await recruiter.post(
            "/api/v1/questions",
            json={
                "text": "How would you make a slow PostgreSQL query faster?",
                "skill_name": "SQL",
                "difficulty": "medium",
                "type": "conceptual",
                "expected_concepts": ["indexes", "query plan"],
            },
        ),
        201,
    )
    template = ok(
        await recruiter.post(
            "/api/v1/interview-templates",
            json={
                "name": "Backend screen",
                "skills": [{"name": "Python", "weight": 60}, {"name": "SQL", "weight": 40}],
                "question_count": 4,
                "duration_minutes": 30,
                "proctoring_level": "strict",
                "third_eye": "required",
                "coding": {"enabled": True, "languages": ["python"], "minutes": 10},
                "questions": [{"question_id": question["id"], "version": 1}],
            },
        ),
        201,
    )

    # 5. The interview is assigned and the invitation sent.
    opens = datetime.now(UTC) - timedelta(minutes=5)
    interview = ok(
        await recruiter.post(
            "/api/v1/interviews",
            json={
                "application_id": top["application_id"],
                "template_id": template["id"],
                "starts_at": opens.isoformat(),
                "expires_at": (opens + timedelta(days=2)).isoformat(),
            },
        ),
        201,
    )
    interview_id = interview["id"]
    if interview["status"] != "invited":
        ok(await recruiter.post(f"/api/v1/interviews/{interview_id}/invitation"))
    email = PEOPLE["Asha Rao"][0]

    # 6. The candidate opens the invitation's link, which works once, and chooses a password
    # (ADR-0123); then they sign in like the desktop with it and their email address.
    link = found_token(await outbox_payloads(admin_engine, org), email, "account_link")
    password = f"{uuid4()} chosen by the candidate"
    async with AsyncClient(
        transport=ASGITransport(app=api, raise_app_exceptions=False), base_url=BASE
    ) as browser:
        ok(
            await browser.post(
                "/api/v1/portal/auth/password/set",
                json={"token": link.rsplit("/", 1)[1], "password": password},
                headers={"origin": "https://candidate.hirevion.localhost"},
            ),
            204,
        )
    async with (
        AsyncClient(
            transport=ASGITransport(app=api, raise_app_exceptions=False), base_url=BASE
        ) as http,
        httpx.AsyncClient() as uploader,
    ):
        desktop = DesktopClient(http, base_url=BASE)

        async def emailed_code(_: str) -> str:
            payloads = await outbox_payloads(admin_engine, org)
            return found_token(payloads, email, "code")

        await desktop.login(email, password, code=emailed_code)

        # Breaks, asked for by the candidate and granted by the recruiter.
        asked = await desktop.request_accommodation(interview_id, ["breaks"], "Back pain")
        ok(
            await recruiter.post(
                f"/api/v1/interviews/{interview_id}/accommodations/{asked['id']}/decision",
                json={"approved": ["breaks"]},
            )
        )

        # The phone becomes the third eye: paired from the desktop's QR code, then streaming.
        token_for_session = await desktop.session_token(interview_id)
        issued = await desktop.call(
            "POST",
            "/third-eye/pairings",
            json={"interview_id": interview_id},
            token=token_for_session,
        )
        assert issued.status_code == 201, issued.text
        pairing = issued.json()
        redeemed = await http.post(
            "/api/v1/third-eye/redeem",
            json={"token": pairing["qr_url"].split("#t=", 1)[1], "device": {"user_agent": PHONE}},
        )
        assert redeemed.status_code == 200, redeemed.text
        published = await http.post(
            "/api/v1/livekit/webhook",
            content=json.dumps(
                {
                    "kind": "third_eye_published",
                    "interview_id": interview_id,
                    "organization_id": str(org),
                    "at": datetime.now(UTC).isoformat(),
                    "identity": f"third-eye-{pairing['pairing_id']}",
                    "track_sid": "TR_phone",
                    "width": 1280,
                }
            ),
            headers={"Authorization": "fake-signature"},
        )
        assert published.status_code == 204, published.text

        # 7. The interview: answers, the coding question, proctoring events and recordings.
        sent = []

        async def after_start(client: DesktopClient, started: str) -> None:
            sent.append(await send_telemetry(client, started, uploader=uploader))

        knowledge = {"Python": ["dictionaries", "generators"], "SQL": ["indexes", "query plan"]}
        report = await simulate(
            desktop,
            interview_id,
            persona("strong", knowledge),
            interviewer_for(SimpleNamespace(organization_id=org, interview_id=UUID(interview_id))),
            after_start=after_start,
        )
    assert report.finished, report.status
    assert sent and sent[0].events > 0 and sent[0].segments > 0

    # 8. The evaluation, then the reports as web views.
    await evaluate_interview(app_db, ai.llm, org, UUID(interview_id))
    interview_report = ok(
        await recruiter.get(f"/api/v1/interviews/{interview_id}/reports/interview")
    )
    assert len(interview_report["sections"]) == 13
    proctoring = ok(await recruiter.get(f"/api/v1/interviews/{interview_id}/reports/proctoring"))
    assert len(proctoring["sections"]) == 14
    coding = ok(await recruiter.get(f"/api/v1/interviews/{interview_id}/reports/coding"))
    assert coding

    # 9. The recruiter's decision.
    ok(
        await recruiter.post(
            f"/api/v1/applications/{top['application_id']}/hiring-status",
            json={"status": "selected", "reason": "Strong on every skill."},
        )
    )

    # 10. The audit trail is complete and intact, and analytics count the interview.
    verified = ok(await admin.get("/api/v1/audit-logs/verify"))
    assert verified["ok"] is True, verified
    actions: set[str] = set()
    params: dict[str, Any] = {"limit": 100}
    while True:
        page = ok(await admin.get("/api/v1/audit-logs", params=params))
        actions |= {row["action"] for row in page["items"]}
        if not page.get("next_cursor"):
            break
        params["cursor"] = page["next_cursor"]
    assert {
        "job.created",
        "job.jd_uploaded",
        "job.jd_applied",
        "resume.uploaded",
        "screening.requested",
        "application.shortlisted",
        "hiring.decided",
        "interview.created",
        "interview.invited",
        "report.viewed",
    } <= actions, actions
    analytics = ok(await admin.get("/api/v1/analytics"))
    assert analytics

    # 11. Data rights: the candidate asks for their data and the organisation answers.
    # The candidate's own report, approved by the recruiter, as a PDF on the portal.
    ok(await recruiter.post(f"/api/v1/interviews/{interview_id}/candidate-report/approve"))
    # The portal's cookies are Secure: the candidate's browser is on https.
    async with AsyncClient(
        transport=ASGITransport(app=api, raise_app_exceptions=False),
        base_url=BASE.replace("http://", "https://"),
    ) as portal:
        portal_headers = {"origin": "https://candidate.hirevion.localhost"}
        ok(
            await portal.post(
                "/api/v1/portal/auth/login",
                json={"email": email, "password": password},
                headers=portal_headers,
            ),
            204,
        )
        csrf = next((c.value for c in portal.cookies.jar if c.name.endswith("csrf")), "")
        pdf = await portal.get(f"/api/v1/portal/report/{interview_id}/pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-"), pdf.text[:300]
        asked_data = ok(
            await portal.post(
                "/api/v1/portal/requests",
                json={"kind": "data_access", "message": "Please send me my data."},
                headers={**portal_headers, "x-csrf-token": csrf, "idempotency-key": str(uuid4())},
            ),
            201,
        )
    requests = ok(await admin.get("/api/v1/candidate-requests"))["items"]
    assert any(r["id"] == asked_data["id"] for r in requests)
    retention = ok(await admin.get("/api/v1/organization/retention"))
    assert retention
    assert re.fullmatch(r"[0-9a-f-]{36}", interview_id)
