"""No organisation can reach another's records, on any route (product audit Q151; ASVS 8.2, OWASP
API1 and API3).

Two organisations hold one of everything. Someone with every permission in the second one then
asks for the first one's records by their real ids: in the path of each guarded route, and in each
id a body or a filter takes. Every answer must be the one a made-up id gets, so it doesn't even
tell that the record exists; it may not hold a word of the other organisation; and nothing of the
other organisation may have changed. The same goes for candidates, API keys and interview tokens.

The routes, their bodies and their ids come from the API itself. A new route is swept as soon as
it exists; one with an id this file can't name makes the first test fail.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.authz import UNGUARDED, ApiRoute, api_routes
from hirevion_api.settings import ApiSettings
from hirevion_core import models as m
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.base import Base
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.interview_session.media import FakeMedia
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.seed import seed_interview

PREFIX = "/api/v1"
ORIGIN = "https://app.hirevion.localhost"
PORTAL = "https://candidate.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN, candidate_origin=PORTAL)
SETTINGS = ApiSettings(
    allowed_origins=ORIGIN, portal_origins=PORTAL, run_workers=False, ip_rate_limit=1_000_000
)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
EVERYTHING = ("org_admin", "recruiter", "hiring_manager", "interviewer")
WORD = "Zanzibar"
"""In every text of the first organisation, and nowhere else."""

APP = create_app(SETTINGS)
SPEC = APP.openapi()
ROUTES = api_routes(APP)


def name_of(route: ApiRoute) -> str:
    return f"{route.method} {route.path.removeprefix(PREFIX)}"


def params_of(path: str) -> list[str]:
    return re.findall(r"\{([^}:]+)", path)


# A super admin runs the platform, so their routes reach every organisation by design.
SWEPT = [
    route
    for route in ROUTES
    if route.requirement is not None
    and set(route.requirement.permissions) & set(permissions_for(EVERYTHING))
]

# --- which record an id names ------------------------------------------------------------------

# By the name of the path's part; where one name stands for several things, by what comes before it.
IN_PATH: dict[str, str | list[tuple[str, str]]] = {
    "passkey_id": "passkey",
    "department_id": "department",
    "team_id": "team",
    "user_id": "user",
    "role_id": "role",
    "job_id": "job",
    "document_id": "document",
    "application_id": "application",
    "candidate_id": "candidate",
    "template_id": [("/message-templates/", "message_template"), ("", "template")],
    "batch_id": "batch",
    "question_id": [
        ("/candidate-questions/", "candidate_question"),
        ("/interviews/", "asked_question"),
        ("", "question"),
    ],
    "interview_id": "interview",
    "hold_id": "hold",
    "rule_id": "app_rule",
    "domain_id": "domain",
    "key_id": "api_key",
    "integration_id": "integration",
    "webhook_id": "webhook",
    "delivery_id": "delivery",
    "notification_id": "notification",
    "request_id": [("/help-requests/", "help_request"), ("", "candidate_request")],
    "photo_id": "photo",
    "report_id": "problem_report",
    "accommodation_id": "accommodation",
    "sheet_id": "score_sheet",
    "event_id": "proctor_event",
    "page_id": "booking_page",
    "time_id": "booking_time",
    "export_id": "export",
    "kit_id": "coding_kit",
}
# Parts of a path that aren't ids.
WORDS_IN_PATH = {"key": "s-0123456789abcdef"}

# By the name in a body or a filter.
IN_BODY: dict[str, str | list[tuple[str, str]]] = {
    "department_id": "department",
    "department": "department",
    "team_id": "team",
    "team_ids": "team",
    "team": "team",
    "role_id": "role",
    "role_ids": "role",
    "default_role_id": "role",
    "hiring_manager_id": "user",
    "recruiter_id": "user",
    "recruiter": "user",
    "owner_id": "user",
    "user_id": "user",
    "reviewer_id": "user",
    "reviewer_ids": "user",
    "interview_template_id": "template",
    "template_id": [
        ("/messages", "message_template"),
        ("/applications", "message_template"),
        ("", "template"),
    ],
    "document_id": "document",
    "parent_id": "document",
    "job_id": "job",
    "job": "job",
    "round_id": "round",
    "round": "round",
    "id": "round",  # `rounds[].id`
    "application_id": "application",
    "application_ids": "application",
    "application": "application",
    "show": "application",
    "candidate_id": "candidate",
    "subject_id": "candidate",
    "interview_id": "interview",
    "question_id": "question",
    "library_question_id": "question",
    "booking_page_id": "booking_page",
    "event_id": "proctor_event",
}


def kind_of(
    name: str,
    path: str,
    names: dict[str, str | list[tuple[str, str]]],
    *,
    before: str | None = None,
) -> str | None:
    found = names.get(name)
    if isinstance(found, list):
        where = path if before is None else before
        found = next((kind for start, kind in found if start in where), None)
    return found


def record_in_path(path: str, name: str) -> str | None:
    return kind_of(name, path, IN_PATH, before=path[: path.index("{" + name)])


# --- a request the API takes, from its own description ------------------------------------------

# What a pattern or a rule outside the schema wants, by the property's name.
VALUES: dict[str, Any] = {
    "email": "sweep@example.test",
    "timezone": "Asia/Kolkata",
    "locale": "en-IN",
    "url": "https://hooks.example.test/hirevion",
    "domain": "sweep.example.test",
    "idempotency_key": "sweep-key",
}


class Requests:
    """Bodies with only what a route insists on, and one id more when that is what is tried."""

    def __init__(self) -> None:
        self.made = 0

    def schema(self, node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            node = SPEC["components"]["schemas"][node["$ref"].rsplit("/", 1)[-1]]
        return node

    def alternatives(self, node: dict[str, Any]) -> list[dict[str, Any]]:
        node = self.schema(node)
        out: list[dict[str, Any]] = []
        for key in ("anyOf", "oneOf"):
            out += [self.schema(one) for one in node.get(key, [])]
        if "allOf" in node:
            out.append(self.schema(node["allOf"][0]))
        return [one for one in out if one.get("type") != "null"] or [node]

    def ids(self, node: dict[str, Any], at: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
        """Where a body takes an id: `("rounds", "[]", "owner_id")`."""
        for one in self.alternatives(node):
            if one.get("format") == "uuid":
                yield at
            for name, value in one.get("properties", {}).items():
                yield from self.ids(value, (*at, name))
            if isinstance(one.get("items"), dict):
                yield from self.ids(one["items"], (*at, "[]"))

    def value(
        self,
        node: dict[str, Any],
        name: str,
        identify: Callable[[str], UUID],
        ask: tuple[str, ...] = (),
    ) -> Any:
        one = self.alternatives(node)[0]
        if ask:  # the alternative that leads to the id asked for
            one = next(o for o in self.alternatives(node) if ask in set(self.ids(o)))
        if "const" in one:
            return one["const"]
        if "enum" in one:
            return one["enum"][0]
        kind = one.get("type")
        if one.get("format") == "uuid":
            return str(identify(name))
        if kind == "object" or "properties" in one:
            wanted = {*one.get("required", []), *ask[:1]}
            return {
                key: self.value(value, key, identify, ask[1:] if ask[:1] == (key,) else ())
                for key, value in one.get("properties", {}).items()
                if key in wanted
            }
        if kind == "array":
            count = max(int(one.get("minItems", 0)), 1 if ask else 0)
            return [self.value(one["items"], name, identify, ask[1:]) for _ in range(count)]
        if kind == "boolean":
            return True
        if kind in ("integer", "number"):
            low = one.get("minimum", one.get("exclusiveMinimum", 0))
            return max(low, 1) if one.get("maximum", 1) >= 1 else low
        if one.get("format") == "date-time":
            return (datetime.now(UTC) + timedelta(days=3)).isoformat()
        if one.get("format") == "date":
            return (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
        if name in VALUES:
            return VALUES[name]
        self.made += 1
        said = f"Sweep {self.made} " + "x" * int(one.get("minLength", 0))
        return said[: int(one.get("maxLength", len(said)))]


# What the rules of a route itself want, on top of its schema.
_FROM, _TO = (
    (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds") for days in (2, 4)
)
BODIES: dict[str, dict[str, Any]] = {
    "POST /interviews": {"starts_at": _FROM, "expires_at": _TO},
    "POST /interviews/bulk": {"starts_at": _FROM, "expires_at": _TO},
    "POST /interviews/{interview_id}/question-plan/questions": {
        "skill": "Python",
        "text": "How do you test a Python service?",
    },
    "PUT /interviews/{interview_id}/questions/{question_id}/human-scores": {
        "dimensions": {"correctness": 5}
    },
}
# An id that stands for something else in the body: with it, these stay out.
INSTEAD_OF = {
    "booking_page_id": ("starts_at", "expires_at"),
    "library_question_id": ("skill", "text"),
}

UPLOAD = {"file": ("resume.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")}


def operation(route: ApiRoute) -> dict[str, Any]:
    found: dict[str, Any] = SPEC["paths"][route.path][route.method.lower()]
    return found


def body_schema(route: ApiRoute) -> tuple[str, dict[str, Any]] | None:
    content = operation(route).get("requestBody", {}).get("content", {})
    for kind, described in content.items():
        return kind, described.get("schema", {})
    return None


def filters_with_ids(route: ApiRoute) -> list[str]:
    make = Requests()
    return [
        given["name"]
        for given in operation(route).get("parameters", [])
        if given["in"] == "query" and any(True for _ in make.ids(given["schema"]))
    ]


# --- two organisations with one of everything ---------------------------------------------------


@dataclass
class World:
    """One organisation, someone who may do everything in it, and one record of each kind."""

    organization_id: UUID
    user_id: UUID
    ids: dict[str, UUID]
    web: AsyncClient
    email: str = ""

    def identify(self, path: str) -> Callable[[str], UUID]:
        def found(name: str) -> UUID:
            kind = kind_of(name, path, IN_BODY)
            assert kind, f"{path}: which record is `{name}`? Add it to IN_BODY"
            return self.ids[kind]

        return found


@dataclass
class Files:
    """Storage in memory."""

    kept: dict[str, bytes] = field(default_factory=dict)

    async def put(self, path: Any, data: bytes, content_type: str) -> None:
        self.kept[str(path)] = data

    async def get(self, path: Any) -> bytes:
        return self.kept[str(path)]

    async def delete(self, path: Any) -> None:
        self.kept.pop(str(path), None)


MakeWorld = Callable[[str, str], Awaitable[World]]


@pytest.fixture
def swept_app(app_db: Database, valkey: Redis) -> FastAPI:
    app = create_app(
        SETTINGS,
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),  # type: ignore[call-arg]
        media=FakeMedia(),
        storage=Files(),  # type: ignore[arg-type]
    )
    key = base64.b64encode(b"sweep test key, 32 bytes long...").decode()
    app.state.integrations = IntegrationSettings.model_validate({"integrations_key": key})
    return app


@pytest.fixture
def api(swept_app: FastAPI) -> FastAPI:
    """What `signed_in` signs in to."""
    return swept_app


@pytest.fixture
def make_world(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_user: Any,
    make_reviewed_interview: Any,
    signed_in: Any,
) -> MakeWorld:
    async def make(name: str, word: str) -> World:
        org = await make_organization(name)
        user = await make_user(org, roles=list(EVERYTHING))
        scene, telemetry, _ = await make_reviewed_interview(org)
        hiring = scene.hiring
        ids: dict[str, UUID] = {
            "user": user,
            "job": hiring.job_id,
            "candidate": hiring.candidate_id,
            "application": hiring.application_id,
            "template": hiring.template_id,
            "interview": scene.interview_id,
            "asked_question": scene.questions["postgres"],
            "proctor_event": telemetry.events["GAZE_DEVIATION"],
        }
        now = datetime.now(UTC)

        async with app_db.tenant(org) as session:

            async def add(kind: str, row: Any) -> UUID:
                session.add(row)
                await session.flush()
                ids[kind] = row.id
                found: UUID = row.id
                return found

            await add("department", m.Department(organization_id=org, name=f"{word} research"))
            await add(
                "team",
                m.Team(organization_id=org, name=f"{word} team", department_id=ids["department"]),
            )
            await add("role", m.Role(organization_id=org, name=f"{word} role", system=False))
            await add(
                "passkey",
                m.Passkey(
                    organization_id=org,
                    user_id=user,
                    credential_id=uuid7().bytes + uuid7().bytes,
                    public_key=b"key",
                    name=f"{word} laptop",
                    device_type="single_device",
                ),
            )
            await add(
                "document",
                m.Document(
                    organization_id=org,
                    kind="resume",
                    job_id=ids["job"],
                    candidate_id=ids["candidate"],
                    filename=f"{word}.pdf",
                    content_type="application/pdf",
                    size=10,
                    sha256="0" * 64,
                    blob_path=f"jobs/{ids['job']}/resumes/one.pdf",
                    status="failed",
                    error_code="unreadable",
                ),
            )
            await add(
                "message_template",
                m.MessageTemplate(
                    organization_id=org,
                    purpose="general",
                    name=f"{word} news",
                    subject=f"{word}",
                    body=f"{word} says hello",
                    updated_by=user,
                ),
            )
            session.add(
                m.MessageTemplateVersion(
                    organization_id=org,
                    template_id=ids["message_template"],
                    version=1,
                    name=f"{word} news",
                    subject=f"{word}",
                    body=f"{word} says hello",
                    created_by=user,
                )
            )
            await add(
                "batch",
                m.MessageBatch(
                    organization_id=org,
                    job_id=ids["job"],
                    purpose="general",
                    subject=f"{word}",
                    body=f"{word} says hello",
                    send_at=now + timedelta(days=1),
                    created_by=user,
                ),
            )
            session.add(
                m.CandidateMessage(
                    organization_id=org,
                    batch_id=ids["batch"],
                    candidate_id=ids["candidate"],
                    application_id=ids["application"],
                    status="scheduled",
                    send_at=now + timedelta(days=1),
                    subject=f"{word}",
                    body=f"{word} says hello",
                )
            )
            await add(
                "question",
                m.Question(
                    organization_id=org, category="technical", status="draft", created_by=user
                ),
            )
            session.add(
                m.QuestionVersion(
                    organization_id=org,
                    question_id=ids["question"],
                    version=1,
                    text=f"What is a {word} index?",
                    skill_name=word,
                    difficulty="medium",
                    type="technical",
                )
            )
            await add(
                "hold",
                m.LegalHold(
                    organization_id=org,
                    subject_type="interview",
                    subject_id=ids["interview"],
                    reason=f"{word} dispute",
                    placed_by=user,
                ),
            )
            await add(
                "app_rule",
                m.AppRule(
                    organization_id=org,
                    action="allow",
                    match="name",
                    value=f"{word}.exe",
                    label=word,
                ),
            )
            await add(
                "domain",
                m.VerifiedDomain(
                    organization_id=org,
                    domain=f"{word.lower()}-{uuid7().hex[-8:]}.example.test",
                    verification_token=f"{word}-token",
                ),
            )
            await add(
                "api_key",
                m.ApiKey(
                    organization_id=org,
                    name=f"{word} key",
                    public_id=uuid7().hex[-12:],
                    secret_hash=b"0" * 32,
                    scopes=["jobs.read"],
                ),
            )
            await add(
                "integration",
                m.Integration(
                    organization_id=org, provider="greenhouse", name=f"{word} jobs", enabled=False
                ),
            )
            session.add(
                m.IntegrationRun(
                    organization_id=org, integration_id=ids["integration"], status="succeeded"
                )
            )
            await add(
                "webhook",
                m.WebhookEndpoint(
                    organization_id=org,
                    name=f"{word} hook",
                    url=f"https://{word.lower()}.example.test/hook",
                    events=["application.created"],
                    enabled=False,
                ),
            )
            await add(
                "delivery",
                m.WebhookDelivery(
                    organization_id=org,
                    endpoint_id=ids["webhook"],
                    event_id=uuid7(),
                    event="application.created",
                    payload={"word": word},
                    status="failed",
                    attempts=1,
                ),
            )
            await add(
                "notification",
                m.Notification(
                    organization_id=org,
                    user_id=user,
                    kind="resumes_screened",
                    group_key=f"{word}",
                    job_id=ids["job"],
                ),
            )
            await add(
                "help_request",
                m.HelpRequest(
                    organization_id=org,
                    interview_id=ids["interview"],
                    reason="sound",
                    interview_status="in_progress",
                    paused=False,
                ),
            )
            await add(
                "problem_report",
                m.ProblemReport(
                    organization_id=org,
                    interview_id=ids["interview"],
                    number=1,
                    interview_status="in_progress",
                    client="app",
                    app_version="1.0.0",
                    os="Windows 11",
                    note=word,
                    log=word,
                    shortened=False,
                    agreed_to="1",
                ),
            )
            check = m.IdentityCheck(
                organization_id=org, interview_id=ids["interview"], mode="photo"
            )
            session.add(check)
            await session.flush()
            await add(
                "photo",
                m.IdentityPhoto(
                    organization_id=org,
                    check_id=check.id,
                    interview_id=ids["interview"],
                    kind="face",
                    blob_path=f"{org}/interviews/{ids['interview']}/identity/face.bin",
                    bytes=10,
                    width=640,
                    height=480,
                ),
            )
            await add(
                "candidate_question",
                m.CandidateQuestion(
                    organization_id=org,
                    interview_id=ids["interview"],
                    text=f"Is there a {word} office?",
                    asked_at=now,
                ),
            )
            await add(
                "accommodation",
                m.Accommodation(
                    organization_id=org,
                    interview_id=ids["interview"],
                    kinds=["extra_time"],
                    note=f"{word}",
                ),
            )
            await add(
                "score_sheet",
                m.HumanScoreSheet(
                    organization_id=org, interview_id=ids["interview"], reviewer_id=user
                ),
            )
            await add(
                "booking_page",
                m.BookingPage(
                    organization_id=org,
                    job_id=ids["job"],
                    created_by=user,
                    timezone="Asia/Kolkata",
                    slot_minutes=45,
                    per_time=1,
                    notice_minutes=60,
                    change_minutes=60,
                ),
            )
            await add(
                "booking_time",
                m.BookingSlot(
                    organization_id=org,
                    page_id=ids["booking_page"],
                    starts_at=now + timedelta(days=5),
                    ends_at=now + timedelta(days=5, minutes=45),
                ),
            )
            account = m.CandidateAccount(
                organization_id=org,
                candidate_id=ids["candidate"],
                email=f"{word.lower()}-{uuid7().hex[-8:]}@example.test",
                name=f"{word} person",
            )
            session.add(account)
            await session.flush()
            await add(
                "candidate_request",
                m.CandidateRequest(
                    organization_id=org,
                    account_id=account.id,
                    candidate_id=ids["candidate"],
                    interview_id=ids["interview"],
                    kind="support",
                    message=f"{word}",
                ),
            )
            await add(
                "export",
                m.ReportExport(
                    organization_id=org,
                    kind="interview",
                    interview_id=ids["interview"],
                    requested_by=user,
                    status="ready",
                    blob_path=f"interviews/{ids['interview']}/reports/{word}.pdf",
                    bytes=10,
                    sha256="0" * 64,
                    document_sha256="0" * 64,
                    renderer="test",
                ),
            )
            await add(
                "coding_kit",
                m.CodingKit(
                    organization_id=org,
                    text_sha256=uuid7().hex + uuid7().hex,
                    text=f"Reverse a {word}",
                    question={"text": f"Reverse a {word}"},
                    status="needs_person",
                ),
            )
            await add(
                "round",
                m.JobRound(
                    organization_id=org,
                    job_id=ids["job"],
                    position=1,
                    name=f"{word} call",
                    kind="hr",
                    owner_id=user,
                ),
            )
        async with admin_engine.begin() as conn:
            for statement in (
                "UPDATE jobs SET title = title || ' ' || :word WHERE organization_id = :org",
                "UPDATE candidates SET name = name || ' ' || :word WHERE organization_id = :org",
                "UPDATE users SET name = name || ' ' || :word WHERE organization_id = :org",
                "UPDATE interview_templates SET name = name || ' ' || :word "
                "WHERE organization_id = :org",
                "UPDATE transcript_segments SET text = text || ' ' || :word "
                "WHERE organization_id = :org",
                "UPDATE candidate_notes SET body = body || ' ' || :word "
                "WHERE organization_id = :org",
            ):
                await conn.execute(text(statement), {"word": word, "org": org})
        return World(org, user, ids, await signed_in(org, user))

    return make


@pytest.fixture
async def state_of(admin_engine: AsyncEngine) -> Callable[[UUID], Awaitable[dict[str, str]]]:
    """A fingerprint of each table's rows of one organisation."""
    tables = [
        table.name for table in Base.metadata.sorted_tables if "organization_id" in table.columns
    ]
    query = text(
        " UNION ALL ".join(
            f"SELECT '{name}', md5(coalesce(string_agg(md5(t::text), '' ORDER BY md5(t::text)), "  # noqa: S608 (table names of our own models)
            f"'')) FROM {name} t WHERE organization_id = :org"
            for name in tables
        )
    )

    async def read(organization_id: UUID) -> dict[str, str]:
        async with admin_engine.connect() as conn:
            rows = await conn.execute(query, {"org": organization_id})
            return {row[0]: row[1] for row in rows}

    return read


# --- what an answer says ------------------------------------------------------------------------

_ID = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}", re.IGNORECASE)
_TIME = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+(?:Z|[+-]\d\d:\d\d)?")
_MADE = re.compile(r"Sweep \d+")


def said(answer: Response) -> tuple[int, str]:
    """An answer without what differs between any two: ids, times and made-up names."""
    body = answer.text if "json" in answer.headers.get("content-type", "") else ""
    for pattern, stands in ((_ID, "<id>"), (_TIME, "<time>"), (_MADE, "<name>")):
        body = pattern.sub(stands, body)
    return answer.status_code, body


def code_of(answer: Response) -> str:
    if not answer.content or "json" not in answer.headers.get("content-type", ""):
        return ""
    body = answer.json()
    return str(body.get("code", "")) if isinstance(body, dict) else ""


def short(answer: Response) -> str:
    return f"{answer.status_code} {code_of(answer) or answer.text[:120]}"


async def ask(
    web: AsyncClient,
    route: ApiRoute,
    in_path: Callable[[str], UUID],
    in_body: Callable[[str], UUID],
    make: Requests,
    *,
    body_id: tuple[str, ...] = (),
    filter_id: str | None = None,
) -> Response:
    """Calls a route with the ids that `in_path` and `in_body` give."""
    path = route.path
    for name in params_of(path):
        value = WORDS_IN_PATH.get(name) or str(in_path(name))
        path = re.sub(r"\{" + name + r"(?::[^}]+)?\}", value, path)
    query: dict[str, Any] = {}
    for given in operation(route).get("parameters", []):
        if given["in"] == "query" and (given.get("required") or given["name"] == filter_id):
            query[given["name"]] = make.value(
                given["schema"],
                given["name"],
                in_body,
                next(iter(make.ids(given["schema"])), ()) if given["name"] == filter_id else (),
            )
    if "application" in query and "comparison" in route.path:  # at least two, all different
        query["application"] = [*query["application"], str(uuid7()), str(uuid7())][:2]
    sent: dict[str, Any] = {"params": query} if query else {}
    described = body_schema(route)
    if described is not None:
        kind, schema = described
        body = make.value(schema, "", in_body, body_id)
        if isinstance(body, dict):
            body = {**body, **BODIES.get(name_of(route), {})}
            for given, others in INSTEAD_OF.items():
                if body.get(given):
                    body = {k: v for k, v in body.items() if k not in others}
        if kind == "application/json":
            sent["json"] = body
        else:
            sent["data"] = {k: v for k, v in (body or {}).items() if k not in ("file", "files")}
            field_name = "files" if "files" in str(schema) or "files" in (body or {}) else "file"
            sent["files"] = {field_name: UPLOAD["file"]}
    return await web.request(route.method, path, **sent)


# --- the sweeps ---------------------------------------------------------------------------------


def test_every_id_a_route_takes_is_known_here() -> None:
    make = Requests()
    unknown = [
        f"{name_of(route)}: {{{name}}}"
        for route in SWEPT
        for name in params_of(route.path)
        if name not in WORDS_IN_PATH and record_in_path(route.path, name) is None
    ]
    for route in SWEPT:
        described = body_schema(route)
        places = (
            {place[-1] if place[-1] != "[]" else place[-2] for place in make.ids(described[1])}
            if described
            else set()
        )
        unknown += [
            f"{name_of(route)}: `{name}`"
            for name in {*places, *filters_with_ids(route)}
            if kind_of(name, route.path, IN_BODY) is None
        ]
    assert unknown == [], "say in IN_PATH or IN_BODY which record these are"


@pytest.mark.db
async def test_no_route_takes_another_organisations_id_in_its_path(
    make_world: MakeWorld, state_of: Callable[[UUID], Awaitable[dict[str, str]]]
) -> None:
    theirs, ours = await make_world("Acme", WORD), await make_world("Globex", "Own")
    before = await state_of(theirs.organization_id)
    make, wrong = Requests(), []
    routes = [route for route in SWEPT if set(params_of(route.path)) - set(WORDS_IN_PATH)]
    for route in routes:
        own = ours.identify(route.path)

        def real(name: str, at: str = route.path) -> UUID:
            return theirs.ids[str(record_in_path(at, name))]

        made_up = await ask(ours.web, route, lambda _: uuid7(), own, make)
        answer = await ask(ours.web, route, real, own, make)
        name = name_of(route)
        if made_up.status_code == 422 and code_of(made_up) == "validation-failed":
            wrong.append(f"{name}: this test's body isn't taken: {made_up.text[:300]}")
        if made_up.status_code >= 500:
            wrong.append(f"{name}: a made-up id gives {short(made_up)}")
        if said(answer) != said(made_up):
            wrong.append(f"{name}: {short(answer)}, but a made-up id gets {short(made_up)}")
        if WORD in answer.text:
            wrong.append(f"{name}: tells {answer.text[:200]}")
        if route.method != "GET":
            after = await state_of(theirs.organization_id)
            if after != before:
                changed = sorted(table for table in after if after[table] != before[table])
                wrong.append(f"{name}: changed their {', '.join(changed)}")
                before = after
    assert wrong == [], "\n".join(["", *wrong])


@pytest.mark.db
async def test_the_ids_of_the_sweep_are_real(make_world: MakeWorld) -> None:
    """Otherwise the sweep would prove nothing: whoever they belong to is let in with them."""
    ours = await make_world("Acme", WORD)
    make, missing = Requests(), []
    order = {"GET": 0, "PUT": 1, "PATCH": 2, "POST": 3, "DELETE": 4}
    last = ("/erase", "/data-export")
    routes = sorted(
        (route for route in SWEPT if set(params_of(route.path)) - set(WORDS_IN_PATH)),
        key=lambda route: (route.path.endswith(last), order[route.method]),
    )
    reached: set[str] = set()
    wanted: set[str] = set()
    for route in routes:
        kinds = {
            str(record_in_path(route.path, name))
            for name in params_of(route.path)
            if name not in WORDS_IN_PATH
        }
        wanted |= kinds
        answer = await ask(
            ours.web,
            route,
            lambda name, at=route.path: ours.ids[str(record_in_path(at, name))],  # type: ignore[misc]
            ours.identify(route.path),
            make,
        )
        if answer.status_code != 404 and code_of(answer) != "validation-failed":
            reached |= kinds
        elif route.method == "GET":
            missing.append(f"{name_of(route)}: {short(answer)}")
    assert wanted - reached == set(), missing


@pytest.mark.db
async def test_no_route_takes_another_organisations_id_in_a_body_or_a_filter(
    make_world: MakeWorld, state_of: Callable[[UUID], Awaitable[dict[str, str]]]
) -> None:
    theirs, ours = await make_world("Acme", WORD), await make_world("Globex", "Own")
    before = await state_of(theirs.organization_id)
    make, wrong = Requests(), []
    for route in SWEPT:
        described = body_schema(route)
        tries: list[dict[str, Any]] = [
            {"body_id": place}
            for place in dict.fromkeys(make.ids(described[1]) if described else [])
        ]
        tries += [{"filter_id": name} for name in filters_with_ids(route)]

        def mine(name: str, at: str = route.path) -> UUID:
            return ours.ids[str(record_in_path(at, name))]

        for one in tries:
            asked = one.get("filter_id") or next(p for p in reversed(one["body_id"]) if p != "[]")
            own = ours.identify(route.path)

            def with_id(value: UUID, asked: str = asked, own: Any = own) -> Callable[[str], UUID]:
                return lambda which: value if which == asked else own(which)

            real = theirs.identify(route.path)(asked)
            made_up = await ask(ours.web, route, mine, with_id(uuid7()), make, **one)
            answer = await ask(ours.web, route, mine, with_id(real), make, **one)
            name = f"{name_of(route)} with `{asked}`"
            if made_up.status_code == 422 and code_of(made_up) == "validation-failed":
                wrong.append(f"{name}: this test's body isn't taken: {made_up.text[:300]}")
            if made_up.status_code >= 500:
                wrong.append(f"{name}: a made-up id gives {short(made_up)}")
            if said(answer) != said(made_up):
                wrong.append(f"{name}: {short(answer)}, but a made-up id gets {short(made_up)}")
            if WORD in answer.text:
                wrong.append(f"{name}: tells {answer.text[:200]}")
        if tries and route.method != "GET":
            after = await state_of(theirs.organization_id)
            if after != before:
                changed = sorted(table for table in after if after[table] != before[table])
                wrong.append(f"{name_of(route)}: changed their {', '.join(changed)}")
                before = after
    assert wrong == [], "\n".join(["", *wrong])


@pytest.mark.db
async def test_no_list_or_total_holds_another_organisations_records(make_world: MakeWorld) -> None:
    """Every route without an id: lists, searches, totals, exports."""
    await make_world("Acme", WORD)
    ours = await make_world("Globex", "Own")
    make, wrong, seen = Requests(), [], 0
    for route in SWEPT:
        if route.method != "GET" or params_of(route.path):
            continue
        own = ours.identify(route.path)
        answer = await ask(ours.web, route, lambda _: uuid7(), own, make)
        if answer.status_code >= 500 or code_of(answer) == "validation-failed":
            wrong.append(f"{name_of(route)}: {short(answer)}")
        if WORD in answer.text:
            wrong.append(f"{name_of(route)}: tells {answer.text[:200]}")
        seen += "Own" in answer.text
    assert wrong == [], "\n".join(["", *wrong])
    assert seen >= 10, "most lists were empty: this proved nothing"


@pytest.mark.db
async def test_a_candidate_reaches_only_their_own_interview(
    swept_app: FastAPI,
    app_db: Database,
    admin_engine: AsyncEngine,
    client_for: Callable[[FastAPI], AsyncClient],
    make_organization: Any,
    make_user: Any,
    state_of: Callable[[UUID], Awaitable[dict[str, str]]],
) -> None:
    """The desktop's token and the portal's session, against another candidate's interview in the
    same organisation and in another one."""
    acme, globex = await make_organization("Acme"), await make_organization("Globex")

    async def interview_in(org: UUID) -> Any:
        recruiter = await make_user(org, roles=["recruiter"])
        return await seed_interview(
            admin_engine, app_db, org, recruiter, password=PASSWORD, settings=IDENTITY
        )

    mine, neighbour, other = (
        await interview_in(globex),
        await interview_in(globex),
        await interview_in(acme),
    )
    desktop = DesktopClient(client_for(swept_app), base_url="http://api.hirevion.localhost")
    await desktop.login(mine.email, PASSWORD)
    token = await desktop.session_token(str(mine.interview_id))
    portal = client_for(swept_app)
    portal.base_url = PORTAL  # type: ignore[assignment]
    portal.headers["Origin"] = PORTAL
    signed_in = await portal.post(
        f"{PREFIX}/portal/auth/login", json={"email": mine.email, "password": PASSWORD}
    )
    assert signed_in.status_code == 204, signed_in.text
    portal.headers["X-CSRF-Token"] = next(
        (value for name, value in portal.cookies.items() if "csrf" in name.lower()), ""
    )

    make, wrong = Requests(), []
    routes = [
        (route, UNGUARDED[f"{route.method} {route.path}"])
        for route in ROUTES
        if route.requirement is None and "interview_id" in params_of(route.path)
    ]
    assert len(routes) >= 25
    for victim in (neighbour, other):
        before = await state_of(victim.organization_id)
        for route, kind in routes:
            if kind not in ("interview", "candidate", "portal"):
                continue
            answers = []
            for interview_id in (victim.interview_id, uuid7()):
                path = route.path.removeprefix(PREFIX).replace("{interview_id}", str(interview_id))
                path = re.sub(r"\{[^}]+\}", str(uuid7()), path)
                described = body_schema(route)
                body = (
                    make.value(described[1], "", lambda _: uuid7())
                    if described and described[0] == "application/json"
                    else None
                )
                if kind == "portal":
                    answers.append(await portal.request(route.method, f"{PREFIX}{path}", json=body))
                else:
                    given = token if kind == "interview" else desktop.access
                    answers.append(await desktop.call(route.method, path, json=body, token=given))
            answer, made_up = answers
            name = name_of(route)
            if answer.status_code < 400 or said(answer) != said(made_up):
                wrong.append(f"{name}: {short(answer)}, but a made-up id gets {short(made_up)}")
            if code_of(made_up) == "validation-failed":
                wrong.append(f"{name}: this test's body isn't taken: {made_up.text[:300]}")
        after = await state_of(victim.organization_id)
        ours = victim.organization_id == globex  # my own sign-in is in the same organisation
        changed = {table for table in after if after[table] != before[table]}
        if changed - ({"candidate_web_sessions", "candidate_refresh_tokens"} if ours else set()):
            wrong.append(f"changed: {sorted(changed)}")
    assert wrong == [], "\n".join(["", *wrong])


# Fields that only the server decides. No body lists them (the first test below); a request that
# sends them anyway changes nothing (the second one).
SERVER_OWNED = {
    "organization_id",
    "org_id",
    "tenant_id",
    "created_by",
    "updated_by",
    "decided_by",
    "approved_by",
    "changed_by",
    "created_at",
    "updated_at",
    "system",
    "is_admin",
    "access_scope",
    "permissions",
    "password_hash",
    "blob_path",
    "secret_hash",
    "sealed_secrets",
}
# Said on purpose, by someone who may: route → fields.
STATED: dict[str, set[str]] = {
    "POST /users": {"access_scope"},
    "PATCH /users/{user_id}": {"access_scope"},
    "POST /roles": {"permissions"},
    "PATCH /roles/{role_id}": {"permissions"},
    "PUT /organization/sso/connection": {"tenant_id"},  # Microsoft's name for a directory
}


def test_no_body_takes_a_field_that_only_the_server_decides() -> None:
    make, found = Requests(), []

    def names(node: dict[str, Any], seen: frozenset[int] = frozenset()) -> Iterator[str]:
        for one in make.alternatives(node):
            if id(one) in seen:
                continue
            for name, value in one.get("properties", {}).items():
                yield name
                yield from names(value, seen | {id(one)})
            if isinstance(one.get("items"), dict):
                yield from names(one["items"], seen | {id(one)})

    for route in SWEPT:
        described = body_schema(route)
        if described is None:
            continue
        extra = set(names(described[1])) & SERVER_OWNED - STATED.get(name_of(route), set())
        found += [f"{name_of(route)}: `{name}`" for name in sorted(extra)]
    assert found == [], "a body may not take these; or say in STATED why this one does"


@pytest.mark.db
async def test_fields_nobody_may_set_change_nothing(
    make_world: MakeWorld,
    state_of: Callable[[UUID], Awaitable[dict[str, str]]],
    admin_engine: AsyncEngine,
) -> None:
    """Every change, sent with the other organisation as its owner and an id of its own choice."""
    theirs, ours = await make_world("Acme", WORD), await make_world("Globex", "Own")
    before = await state_of(theirs.organization_id)
    chosen = uuid7()
    smuggled = {
        **dict.fromkeys(SERVER_OWNED & {"organization_id", "org_id", "tenant_id"}),
        "id": str(chosen),
        "created_by": str(theirs.user_id),
        "updated_by": str(theirs.user_id),
        "access_scope": "organization",
        "system": True,
        "is_admin": True,
    }
    for name in ("organization_id", "org_id", "tenant_id"):
        smuggled[name] = str(theirs.organization_id)
    make, wrong, accepted = Requests(), [], 0
    for route in SWEPT:
        described = body_schema(route)
        if described is None or described[0] != "application/json" or route.method == "DELETE":
            continue
        name = name_of(route)
        BODIES[name] = {**BODIES.get(name, {}), **smuggled}
        try:
            answer = await ask(
                ours.web,
                route,
                lambda which, at=route.path: ours.ids[str(record_in_path(at, which))],  # type: ignore[misc]
                ours.identify(route.path),
                make,
            )
        finally:
            BODIES[name] = {k: v for k, v in BODIES[name].items() if k not in smuggled}
        accepted += answer.status_code < 300
        if answer.status_code >= 500:
            wrong.append(f"{name}: {short(answer)}")
        after = await state_of(theirs.organization_id)
        if after != before:
            changed = sorted(table for table in after if after[table] != before[table])
            wrong.append(f"{name}: changed their {', '.join(changed)}")
            before = after
    async with admin_engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            if "id" in table.columns and "organization_id" in table.columns:
                rows = await conn.scalar(
                    text(f"SELECT count(*) FROM {table.name} WHERE id = :id"),  # noqa: S608
                    {"id": chosen},
                )
                if rows:
                    wrong.append(f"{table.name}: took the id it was sent")
    assert wrong == [], "\n".join(["", *wrong])
    assert accepted >= 20, "almost nothing was accepted: this proved nothing"
