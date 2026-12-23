"""Vendor adapters against local mocks shaped like each vendor's documented API (D6-3; ADR-0065):
the requests they send (paths, paging, auth, write-back) and how they read the answers. Live
certification needs each vendor's sandbox credentials."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs
from uuid import UUID

import httpx
import pytest

from hirevion_core.integrations.adapters import build_adapter, validate
from hirevion_core.integrations.model import AdapterError, ExternalJob, OutboundResult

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


# Greenhouse Harvest v3
#
# https://harvestdocs.greenhouse.io/docs/authentication (OAuth client credentials),
# /docs/pagination (the `Link` header; a cursor is the only parameter), /reference/get_v3-jobs,
# get_v3-offices, get_v3-applications, get_v3-ai-opt-out-statuses, get_v3-candidates (at most 50
# ids) and post_v3-notes. Harvest v1 and v2 were removed on 31 August 2026.

GH_SECRETS = {"client_id": "gh-id", "client_secret": "gh-secret"}
GH_JOBS = [
    {"id": 1, "name": "Backend Engineer", "status": "open", "office_ids": [7, 8]},
    {"id": 2, "name": "Old", "status": "closed", "office_ids": []},
    {"id": 3, "name": "Not yet", "status": "draft", "office_ids": None},
    {"id": 4, "name": "A template", "status": "open", "is_template": True},
    {"id": 5, "name": "Replacing the CFO", "status": "open", "confidential": True},
]


def _person(cid: int, first: str) -> dict[str, Any]:
    return {
        "id": cid,
        "first_name": first,
        "last_name": "Rao",
        "email_addresses": [{"value": f"{first.lower()}@example.test", "type": "personal"}],
        "phone_numbers": [{"value": "+91 98765 43210", "type": "mobile"}],
    }


def greenhouse(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if request.url.host == "auth.greenhouse.io":
        assert request.method == "POST" and path == "/token"
        if request.headers["authorization"] != "Basic " + b64(b"gh-id:gh-secret"):
            return httpx.Response(401, json={"error": "invalid_client"})
        return httpx.Response(
            200, json={"token_type": "Bearer", "access_token": "gh-token", "expires_in": 3600}
        )
    assert request.url.host == "harvest.greenhouse.io"
    if request.headers.get("authorization") != "Bearer gh-token":
        return httpx.Response(401)
    if path == "/v3/jobs":
        if "cursor" in q:
            assert q == {"cursor": "abc=="}
            return httpx.Response(200, json=[{"id": 900, "name": "Last", "status": "open"}])
        more = '<https://harvest.greenhouse.io/v3/jobs?cursor=abc%3D%3D>; rel="next"'
        return httpx.Response(200, json=GH_JOBS, headers={"link": more})
    if path == "/v3/offices":
        assert q["ids"] == "7"
        return httpx.Response(200, json=[{"id": 7, "name": "Pune"}])
    if path == "/v3/applications":
        assert (q["job_ids"], q["status"], q["prospect"]) == ("1", "in_process", "false")
        rows = [
            {"id": 11, "candidate_id": 21, "job_id": 1, "status": "in_process"},
            {"id": 12, "candidate_id": 22, "job_id": 1, "status": "in_process"},
            {"id": 13, "candidate_id": 23, "job_id": 1, "status": "in_process"},
        ]
        return httpx.Response(200, json=rows)
    if path == "/v3/ai_opt_out_statuses":
        assert (q["job_ids"], q["opted_out"]) == ("1", "true")
        return httpx.Response(200, json=[{"job_id": 1, "candidate_ids": [22], "opted_out": True}])
    if path == "/v3/candidates":
        assert q["private"] == "false"
        known = {21: _person(21, "Asha"), 22: _person(22, "Optedout")}  # 23 is private
        return httpx.Response(200, json=[known[i] for i in ids(q) if i in known])
    if path == "/v3/notes" and request.method == "POST":
        return httpx.Response(201, json={"id": 5})
    return httpx.Response(404)


def b64(value: bytes) -> str:
    return base64.b64encode(value).decode()


def ids(q: dict[str, str]) -> list[int]:
    return [int(i) for i in q["ids"].split(",")]


async def test_greenhouse_signs_in_once_and_follows_the_next_page_link() -> None:
    mock = Mock(greenhouse)
    gh = await adapter("greenhouse", mock, {}, GH_SECRETS)
    jobs = await gh.jobs()
    assert jobs[0] == ExternalJob(external_id="1", title="Backend Engineer", location="Pune")
    assert [(j.title, j.state) for j in jobs] == [
        ("Backend Engineer", "open"),
        ("Old", "closed"),
        ("Last", "open"),
    ]  # no draft, no template, and no job only its hiring team may see
    tokens = [r for r in mock.requests if r.url.host == "auth.greenhouse.io"]
    assert [parse_qs(r.content.decode()) for r in tokens] == [
        {"grant_type": ["client_credentials"]}
    ]


async def test_greenhouse_leaves_out_people_who_opted_out_of_ai_review_and_private_ones() -> None:
    mock = Mock(greenhouse)
    gh = await adapter("greenhouse", mock, {}, GH_SECRETS)
    [candidate] = await gh.candidates(ExternalJob(external_id="1", title="x"))
    assert (candidate.external_id, candidate.application_external_id) == ("21", "11")
    assert candidate.name == "Asha Rao" and candidate.email == "asha@example.test"
    assert candidate.phone == "+91 98765 43210"
    [people] = [r for r in mock.requests if r.url.path == "/v3/candidates"]
    assert ids(params(people)) == [21, 23]  # the one who opted out is never asked for


async def test_greenhouse_does_not_import_when_the_opt_outs_cannot_be_read() -> None:
    def refuses(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v3/ai_opt_out_statuses":
            return httpx.Response(403)
        return greenhouse(request)

    gh = await adapter("greenhouse", Mock(refuses), {}, GH_SECRETS)
    with pytest.raises(AdapterError, match="ai_opt_out_statuses") as raised:
        await gh.candidates(ExternalJob(external_id="1", title="x"))
    assert raised.value.reason == "permission"


async def test_greenhouse_asks_for_at_most_fifty_people_at_a_time() -> None:
    asked: list[int] = []

    def many(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v3/applications":
            return httpx.Response(200, json=[{"id": i, "candidate_id": i} for i in range(1, 121)])
        if request.url.path == "/v3/ai_opt_out_statuses":
            return httpx.Response(200, json=[])
        if request.url.path == "/v3/candidates":
            wanted = ids(params(request))
            asked.append(len(wanted))
            return httpx.Response(200, json=[_person(i, f"P{i}") for i in wanted])
        return greenhouse(request)

    gh = await adapter("greenhouse", Mock(many), {}, GH_SECRETS)
    assert len(await gh.candidates(ExternalJob(external_id="1", title="x"))) == 120
    assert asked == [50, 50, 20]


async def test_greenhouse_renews_a_token_that_ran_out() -> None:
    given = iter(["old", "gh-token"])

    def expires(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.greenhouse.io":
            return httpx.Response(200, json={"access_token": next(given)})
        return greenhouse(request)

    gh = await adapter("greenhouse", Mock(expires), {}, GH_SECRETS)
    assert len(await gh.jobs()) == 3


async def test_greenhouse_writes_a_note_as_its_user_and_only_then() -> None:
    mock = Mock(greenhouse)
    silent = await adapter("greenhouse", mock, {}, GH_SECRETS)
    assert await silent.push_result(RESULT) is False and mock.requests == []
    gh = await adapter("greenhouse", mock, {"on_behalf_of": "4080"}, GH_SECRETS)
    result = replace(RESULT, application_external_id="11", candidate_external_id="21")
    assert await gh.push_result(result) is True
    token, sent = mock.requests
    assert parse_qs(token.content.decode())["sub"] == ["4080"]
    assert (sent.method, sent.url.path) == ("POST", "/v3/notes")
    body = json.loads(sent.content)
    assert (body["candidate_id"], body["application_id"], body["user_id"]) == (21, 11, 4080)
    assert (body["visibility"], body["note_type"]) == ("admin_only", "NOTE")
    assert "Overall score: 7.5 / 10" in body["body"] and "Python: 8.0 / 10" in body["body"]


async def test_greenhouse_reads_a_removed_v1_address_as_v3_and_asks_for_the_new_sign_in() -> None:
    checked = validate("greenhouse", {"base_url": "https://harvest.greenhouse.io/v1/"})
    assert checked["base_url"] == "https://harvest.greenhouse.io/v3"
    with pytest.raises(AdapterError, match="client_id"):
        await adapter("greenhouse", Mock(greenhouse), {}, {"api_key": "a-v1-key"})


def test_greenhouse_settings_are_checked_when_saved() -> None:
    with pytest.raises(AdapterError, match="numeric"):
        validate("greenhouse", {"on_behalf_of": "hr@example.test"})
    with pytest.raises(AdapterError):
        validate("greenhouse", {"base_url": "not a url"})


async def test_a_rate_limited_call_is_retried_after_its_wait() -> None:
    answers = iter(
        [
            httpx.Response(429, headers={"retry-after": "0"}),
            httpx.Response(200, json={"data": [], "hasNext": False}),
        ]
    )
    ats = await adapter("lever", Mock(lambda request: next(answers)), {}, {"api_key": "k"})
    assert await ats.jobs() == []


# Lever Data API v1


def lever(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if path == "/v1/postings":
        assert q["state"] == "published" and q["limit"] == "100"
        if "offset" not in q:
            data = [
                {
                    "id": "p1",
                    "text": "Data Engineer",
                    "categories": {"location": "Remote"},
                    "content": {"descriptionPlain": "Pipelines"},
                }
            ]
            return httpx.Response(200, json={"data": data, "hasNext": True, "next": "abc"})
        assert q["offset"] == "abc"
        data = [{"id": "p2", "text": "Analyst", "categories": {}}]
        return httpx.Response(200, json={"data": data, "hasNext": False})
    if path == "/v1/opportunities":
        assert q["posting_id"] == "p1" and q["archived"] == "false"
        ravi = {
            "id": "o1",
            "contact": "c1",
            "name": "Ravi Kumar",
            "emails": ["ravi@example.test"],
            "phones": [{"value": "+1 555"}],
        }
        nameless = {"id": "o2", "contact": "c2", "name": "", "emails": []}
        return httpx.Response(200, json={"data": [ravi, nameless], "hasNext": False})
    if path == "/v1/opportunities/app-1/notes":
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
    expected = "Basic " + base64.b64encode(b"lever-key:").decode()
    assert mock.requests[0].headers["authorization"] == expected


async def test_lever_reads_the_person_once_across_postings_and_skips_archived() -> None:
    lv = await adapter("lever", Mock(lever), {}, {"api_key": "k"})
    [candidate] = await lv.candidates(ExternalJob(external_id="p1", title="x"))
    assert (candidate.external_id, candidate.application_external_id) == ("c1", "o1")
    assert candidate.email == "ravi@example.test" and candidate.phone == "+1 555"


async def test_lever_writes_a_note_on_the_opportunity_performed_as_its_user() -> None:
    mock = Mock(lever)
    silent = await adapter("lever", mock, {}, {"api_key": "k"})
    assert await silent.push_result(RESULT) is False
    lv = await adapter("lever", mock, {"perform_as": "u-7"}, {"api_key": "k"})
    assert await lv.push_result(RESULT) is True
    sent = mock.requests[-1]
    assert sent.url.path == "/v1/opportunities/app-1/notes"
    assert params(sent) == {"perform_as": "u-7"}
    assert "Hiring status: shortlisted" in json.loads(sent.content)["value"]
