"""Vendor adapters against local mocks shaped like each vendor's documented API (D6-3; ADR-0065):
the requests they send (paths, paging, auth, write-back) and how they read the answers. Live
certification needs each vendor's sandbox credentials."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs
from uuid import UUID

import httpx

from hirevion_core.integrations.adapters import build_adapter
from hirevion_core.integrations.model import ExternalJob, OutboundResult

Handler = Callable[[httpx.Request], httpx.Response]
RESULT = OutboundResult(
    application_external_id="app-1",
    candidate_external_id="cand-1",
    interview_id=UUID(int=1),
    evaluation_id=UUID(int=2),
    overall_score=7.5,
    communication_score=8.0,
    hiring_status="shortlisted",
    completed_at=datetime(2026, 12, 1, tzinfo=UTC),
    skills={"Python": 8.0},
)


class Mock:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def params(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}


async def adapter(
    provider: str, mock: Mock, config: dict[str, Any], secrets: dict[str, str]
) -> Any:
    return await build_adapter(
        provider, config, secrets, allow_private=False, transport=httpx.MockTransport(mock)
    )


# Greenhouse Harvest v1


def greenhouse(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if path == "/v1/jobs":
        page = int(q["page"])
        if page == 1:
            jobs = [
                {"id": 100 + i, "name": f"Role {i}", "status": "open", "offices": []}
                for i in range(100)
            ]
            jobs[0] = {
                "id": 1,
                "name": "Backend Engineer",
                "status": "open",
                "offices": [{"name": "Pune"}],
                "notes": "Build APIs",
            }
            jobs[1] = {"id": 2, "name": "Old", "status": "closed", "offices": []}
            jobs[2] = {"id": 3, "name": "Not yet", "status": "draft", "offices": []}
            return httpx.Response(200, json=jobs)
        return httpx.Response(
            200, json=[{"id": 900, "name": "Last page role", "status": "open", "offices": []}]
        )
    if path == "/v1/applications":
        assert q["job_id"] == "1"
        return httpx.Response(200, json=[{"id": 11, "candidate_id": 21, "status": "active"}])
    if path == "/v1/candidates/21":
        return httpx.Response(
            200,
            json={
                "first_name": "Asha",
                "last_name": "Rao",
                "email_addresses": [{"value": "asha@example.test", "type": "personal"}],
                "phone_numbers": [{"value": "+91 98765 43210", "type": "mobile"}],
            },
        )
    if path == "/v1/candidates/cand-1/activity_feed/notes":
        return httpx.Response(201, json={"id": 5})
    return httpx.Response(404)


async def test_greenhouse_reads_jobs_across_pages_with_basic_auth() -> None:
    mock = Mock(greenhouse)
    gh = await adapter("greenhouse", mock, {}, {"api_key": "harvest-key"})
    jobs = await gh.jobs()
    assert jobs[0] == ExternalJob(
        external_id="1", title="Backend Engineer", location="Pune", description="Build APIs"
    )
    assert jobs[1].state == "closed" and "Not yet" not in {j.title for j in jobs}
    assert jobs[-1].title == "Last page role"
    first = mock.requests[0]
    assert first.url.host == "harvest.greenhouse.io" and params(first) == {
        "per_page": "100",
        "page": "1",
    }
    assert first.headers["authorization"] == "Basic " + base64.b64encode(b"harvest-key:").decode()


async def test_greenhouse_reads_each_applications_candidate() -> None:
    gh = await adapter("greenhouse", Mock(greenhouse), {}, {"api_key": "k"})
    [candidate] = await gh.candidates(ExternalJob(external_id="1", title="x"))
    assert (candidate.external_id, candidate.application_external_id, candidate.name) == (
        "21",
        "11",
        "Asha Rao",
    )
    assert candidate.email == "asha@example.test" and candidate.phone == "+91 98765 43210"


async def test_greenhouse_writes_a_note_on_behalf_of_its_user_and_only_then() -> None:
    mock = Mock(greenhouse)
    silent = await adapter("greenhouse", mock, {}, {"api_key": "k"})
    await silent.push_result(RESULT)
    assert mock.requests == []
    gh = await adapter("greenhouse", mock, {"on_behalf_of": "4080"}, {"api_key": "k"})
    await gh.push_result(RESULT)
    sent = mock.requests[-1]
    assert sent.method == "POST" and sent.headers["on-behalf-of"] == "4080"
    body = json.loads(sent.content)
    assert body["user_id"] == "4080" and body["visibility"] == "admin_only"
    assert "Overall score: 7.5 / 10" in body["body"] and "Python: 8.0 / 10" in body["body"]


# Lever Data API v1


def lever(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if path == "/v1/postings":
        assert q["state"] == "published" and q["limit"] == "100"
        if "offset" not in q:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "p1",
                            "text": "Data Engineer",
                            "categories": {"location": "Remote"},
                            "content": {"descriptionPlain": "Pipelines"},
                        }
                    ],
                    "hasNext": True,
                    "next": "abc",
                },
            )
        assert q["offset"] == "abc"
        return httpx.Response(
            200,
            json={"data": [{"id": "p2", "text": "Analyst", "categories": {}}], "hasNext": False},
        )
    if path == "/v1/opportunities":
        assert q["posting_id"] == "p1"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "o1",
                        "name": "Ravi Kumar",
                        "emails": ["ravi@example.test"],
                        "phones": [{"value": "+1 555"}],
                        "applications": ["a1"],
                    },
                    {"id": "o2", "name": "", "emails": []},
                ],
                "hasNext": False,
            },
        )
    if path == "/v1/opportunities/cand-1/notes":
        return httpx.Response(201, json={"data": {"id": "n1"}})
    return httpx.Response(404)


async def test_lever_follows_the_next_offset_and_maps_postings() -> None:
    mock = Mock(lever)
    lv = await adapter("lever", mock, {}, {"api_key": "lever-key"})
    jobs = await lv.jobs()
    assert [(j.external_id, j.title, j.location) for j in jobs] == [
        ("p1", "Data Engineer", "Remote"),
        ("p2", "Analyst", None),
    ]
    assert jobs[0].description == "Pipelines"
    assert mock.requests[0].url.host == "api.lever.co"
    assert (
        mock.requests[0].headers["authorization"]
        == "Basic " + base64.b64encode(b"lever-key:").decode()
    )


async def test_lever_reads_opportunities_as_candidates_with_their_application() -> None:
    lv = await adapter("lever", Mock(lever), {}, {"api_key": "k"})
    [candidate] = await lv.candidates(ExternalJob(external_id="p1", title="x"))
    assert (candidate.external_id, candidate.application_external_id) == ("o1", "a1")
    assert candidate.email == "ravi@example.test" and candidate.phone == "+1 555"


async def test_lever_writes_a_note_performed_as_its_user() -> None:
    mock = Mock(lever)
    lv = await adapter("lever", mock, {"perform_as": "u-7"}, {"api_key": "k"})
    await lv.push_result(RESULT)
    sent = mock.requests[-1]
    assert sent.url.path == "/v1/opportunities/cand-1/notes" and params(sent) == {
        "perform_as": "u-7"
    }
    assert "Hiring status: shortlisted" in json.loads(sent.content)["value"]
