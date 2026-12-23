"""The connection test for every ATS (audit Q103; ADR-0129): each provider's cheapest reads, one
part at a time, each with a plain outcome. The stand-ins answer as the providers document:

- Greenhouse: https://harvestdocs.greenhouse.io/docs/authentication (401 an invalid token, 403 the
  authorizing user lacks the permission).
- Lever: https://hire.lever.co/developer/documentation (401 no valid API key, 403 the account's
  settings don't authorize the operation, 404 unknown action).
- Oracle: https://docs.oracle.com/en/cloud/saas/human-resources/farws/Status_Codes.html (401
  missing or invalid credentials, 403 no role or privilege for the resource, 404 no such resource).
- Workday: https://community.workday.com/sites/default/files/file-hosting/restapi/ (401 missing or
  invalid credentials, 403 insufficient permissions, 404 resource not found).
- SAP SuccessFactors: HTTP Basic until 12 November 2027
  (https://userapps.support.sap.com/sap/support/knowledge/en/3796078).
- iCIMS: https://developer-community.icims.com/applications/applicant-tracking/search-api.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from hirevion_core.integrations.adapters import PROVIDERS, build_adapter
from hirevion_core.integrations.check import CheckedPart, check_connection

HIDDEN = "a-very-secret-value"
HCM = "/hcmRestApi/resources/11.13.18.05"
WD = "/ccx/api/recruiting/v4/acme"


@dataclass
class Case:
    config: dict[str, Any]
    secrets: dict[str, str]
    answers: dict[str, Any]
    """Path -> the JSON it answers when all is well."""
    parts: dict[str, str]
    """Part -> the path that decides it, in the order they are tried."""
    calls: list[httpx.Request] = field(default_factory=list)


def cases() -> dict[str, Case]:
    basic = {"username": "api@acme", "password": HIDDEN}
    return {
        "greenhouse": Case(
            {},
            {"client_id": "id", "client_secret": HIDDEN},
            {
                "/token": {"access_token": "t"},
                "/v3/jobs": [{"id": 1, "name": "Role", "status": "open"}],
                "/v3/applications": [{"id": 11, "candidate_id": 21}],
                "/v3/ai_opt_out_statuses": [],
                "/v3/candidates": [{"id": 21, "first_name": "Asha"}],
            },
            {
                "sign_in": "/token",
                "jobs": "/v3/jobs",
                "applications": "/v3/applications",
                "opt_outs": "/v3/ai_opt_out_statuses",
                "candidates": "/v3/candidates",
            },
        ),
        "lever": Case(
            {},
            {"api_key": HIDDEN},
            {
                "/v1/postings": {"data": [{"id": "p", "text": "Role"}], "hasNext": False},
                "/v1/opportunities": {"data": [{"id": "o", "name": "Asha"}], "hasNext": False},
            },
            {"jobs": "/v1/postings", "applications": "/v1/opportunities"},
        ),
        "successfactors": Case(
            {"base_url": "https://api4.sf.test/odata/v2"},
            basic,
            {
                "/odata/v2/JobRequisition": {"d": {"results": [{"jobReqId": "5"}]}},
                "/odata/v2/JobApplication": {"d": {"results": [{"applicationId": "9"}]}},
            },
            {"jobs": "/odata/v2/JobRequisition", "applications": "/odata/v2/JobApplication"},
        ),
        "oracle_recruiting": Case(
            {"base_url": f"https://fa.oracle.test{HCM}"},
            basic,
            {
                f"{HCM}/recruitingJobRequisitions": {"items": [{"RequisitionId": 3}]},
                f"{HCM}/recruitingJobApplications": {"items": [{"JobApplicationId": 7}]},
                f"{HCM}/recruitingCandidates": {"items": [{"CandidateNumber": "2"}]},
            },
            {
                "jobs": f"{HCM}/recruitingJobRequisitions",
                "applications": f"{HCM}/recruitingJobApplications",
                "candidates": f"{HCM}/recruitingCandidates",
            },
        ),
        "workday": Case(
            {
                "base_url": "https://wd5.workday.test",
                "tenant": "acme",
                "candidates_query": "SELECT a FROM b WHERE c = '{job_id}'",
            },
            {"client_id": "id", "client_secret": HIDDEN, "refresh_token": HIDDEN},
            {
                "/ccx/oauth2/acme/token": {"access_token": "t"},
                f"{WD}/jobPostings": {"total": 1, "data": [{"id": "P-1", "title": "Role"}]},
                "/ccx/api/wql/v1/acme/data": {
                    "total": 1,
                    "data": [{"application_id": "A", "candidate": {"id": "C"}, "name": "Asha"}],
                },
            },
            {
                "sign_in": "/ccx/oauth2/acme/token",
                "jobs": f"{WD}/jobPostings",
                "applications": "/ccx/api/wql/v1/acme/data",
            },
        ),
        "icims": Case(
            {"customer_id": "1234"},
            basic,
            {
                "/customers/1234/search/jobs": {"searchResults": [{"id": 11}]},
                "/customers/1234/jobs/11": {"jobtitle": "Role"},
                "/customers/1234/search/applicantworkflows": {"searchResults": [{"id": 5}]},
                "/customers/1234/applicantworkflows/5": {"associatedprofile": {"id": 70}},
                "/customers/1234/people/70": {"firstname": "Asha"},
            },
            {
                "jobs": "/customers/1234/search/jobs",
                "applications": "/customers/1234/search/applicantworkflows",
                "candidates": "/customers/1234/people/70",
            },
        ),
        "custom_rest": Case(
            {
                "base_url": "https://ats.example.test/api",
                "jobs": {
                    "path": "/jobs",
                    "items": "/data",
                    "fields": {"external_id": "/id", "title": "/title"},
                },
                "candidates": {
                    "path": "/jobs/{job_id}/apps",
                    "items": "/data",
                    "fields": {
                        "application_external_id": "/id",
                        "external_id": "/person",
                        "name": "/name",
                    },
                },
            },
            {"token": HIDDEN},
            {
                "/api/jobs": {"data": [{"id": "J1", "title": "Role"}]},
                "/api/jobs/J1/apps": {"data": [{"id": "A", "person": "P", "name": "Asha"}]},
            },
            {"jobs": "/api/jobs", "applications": "/api/jobs/J1/apps"},
        ),
    }


ALL = sorted(cases())
Answer = Callable[[httpx.Request], httpx.Response | None]


async def check(
    provider: str, other: Answer = lambda _: None, case: Case | None = None, **limits: float
) -> list[CheckedPart]:
    """Checks a provider whose stand-in answers well, except where `other` answers instead."""
    case = case or cases()[provider]

    def answer(request: httpx.Request) -> httpx.Response:
        case.calls.append(request)
        special = other(request)
        if special is not None:
            return special
        found = case.answers.get(request.url.path)
        return httpx.Response(404) if found is None else httpx.Response(200, json=found)

    adapter = await build_adapter(
        provider,
        case.config,
        case.secrets,
        allow_private=False,
        transport=httpx.MockTransport(answer),
        patient=False,
    )
    try:
        parts = await check_connection(adapter, **limits)
    finally:
        await adapter.aclose()
    assert HIDDEN not in repr(parts)
    return parts


def outcomes(parts: list[CheckedPart]) -> dict[str, str]:
    return {part.part: part.outcome for part in parts}


def at(path: str, status: int, **more: Any) -> Answer:
    return lambda r: httpx.Response(status, **more) if r.url.path == path else None


def test_every_provider_has_a_connection_test() -> None:
    assert sorted(PROVIDERS) == ALL


@pytest.mark.parametrize("provider", ALL)
async def test_a_good_connection_works_in_every_part_and_changes_nothing(provider: str) -> None:
    case = cases()[provider]
    parts = await check(provider, case=case)
    assert outcomes(parts) == {part: "ok" for part in case.parts}
    assert all(part.detail is None for part in parts)
    reads = {"/token", "/ccx/oauth2/acme/token"}
    for request in case.calls:
        assert (
            request.method == "GET" or request.url.path in reads or "/search/" in str(request.url)
        )
    assert len(case.calls) <= 6  # cheap: a handful of small reads


@pytest.mark.parametrize("provider", ALL)
async def test_a_refused_key_is_said_first_and_ends_the_test(provider: str) -> None:
    first, path = next(iter(cases()[provider].parts.items()))
    parts = await check(provider, at(path, 401))
    assert outcomes(parts) == {first: "credentials"}
    assert "401" in str(parts[0].detail)


@pytest.mark.parametrize("provider", ["greenhouse", "workday"])
@pytest.mark.parametrize("status", [400, 401, 403])
async def test_a_token_endpoint_refuses_a_client_in_its_own_way(provider: str, status: int) -> None:
    """RFC 6749 section 5.2: `invalid_client` and `invalid_grant` may be a 400. Greenhouse's real
    endpoint answers one to a client it doesn't know (tried on 23 December 2026)."""
    path = cases()[provider].parts["sign_in"]
    parts = await check(provider, at(path, status, json={"error": "invalid_client"}))
    assert outcomes(parts) == {"sign_in": "credentials"}


@pytest.mark.parametrize("answer", [httpx.Response(404), httpx.Response(200, json={})])
async def test_nothing_is_tried_after_a_sign_in_that_failed(answer: httpx.Response) -> None:
    parts = await check(
        "greenhouse",
        lambda r: (
            httpx.Response(answer.status_code, content=answer.content)
            if r.url.path == "/token"
            else None
        ),
    )
    assert [part.part for part in parts] == ["sign_in"]


@pytest.mark.parametrize(
    "provider", ["lever", "successfactors", "oracle_recruiting", "custom_rest"]
)
async def test_a_key_refused_everywhere_is_a_refused_key(provider: str) -> None:
    """Lever's real API answers 403, not 401, to a key that doesn't exist (tried on 23 December
    2026; its page says "403 Invalid authentication" for some calls)."""
    parts = await check(provider, lambda _: httpx.Response(403))
    [refused] = parts
    assert (refused.part, refused.outcome) == ("jobs", "credentials")
    assert "403" in str(refused.detail)


@pytest.mark.parametrize("provider", ALL)
async def test_a_missing_permission_names_the_part_and_the_rest_is_still_tried(
    provider: str,
) -> None:
    case = cases()[provider]
    refused = "applications"
    parts = await check(provider, at(case.parts[refused], 403))
    found = outcomes(parts)
    assert found[refused] == "permission" and found["jobs"] == "ok"
    if provider in ("greenhouse", "oracle_recruiting"):
        assert found["candidates"] == "ok"


@pytest.mark.parametrize("provider", ALL)
@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (httpx.Response(404), "not_found"),
        (httpx.Response(301, headers={"location": "https://elsewhere.test"}), "address"),
        (httpx.Response(200, text="<html>Sign in</html>"), "address"),
        (httpx.Response(503), "down"),
        (httpx.Response(429, headers={"retry-after": "30"}), "busy"),
        (httpx.Response(400), "unexpected"),
        (httpx.Response(200, json={"something": "else"}), "unexpected"),
    ],
)
async def test_each_kind_of_trouble_has_its_own_outcome(
    provider: str, answer: httpx.Response, outcome: str
) -> None:
    path = cases()[provider].parts["jobs"]
    parts = await asyncio.wait_for(
        check(
            provider,
            lambda r: (
                httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)
                if r.url.path == path
                else None
            ),
        ),
        5,  # a busy ATS isn't waited for
    )
    assert outcomes(parts)["jobs"] == outcome


async def test_an_ats_that_cannot_be_reached_or_never_answers_is_unreachable() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    [part] = await check("lever", broken)
    assert (part.part, part.outcome) == ("jobs", "unreachable")

    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        return httpx.Response(200)

    adapter = await build_adapter(
        "lever",
        {},
        {"api_key": HIDDEN},
        allow_private=False,
        transport=httpx.MockTransport(never),
        patient=False,
    )
    [late] = await check_connection(adapter, seconds=0.2)
    assert late.outcome == "unreachable"


async def test_a_connection_that_shows_no_jobs_says_so() -> None:
    parts = await check("lever", at("/v1/postings", 200, json={"data": [], "hasNext": False}))
    assert outcomes(parts) == {"jobs": "empty", "applications": "ok"}


async def test_a_custom_mapping_that_finds_nothing_in_the_answer_is_named() -> None:
    parts = await check("custom_rest", at("/api/jobs", 200, json={"data": [{"key": "J1"}]}))
    [jobs] = parts
    assert jobs.outcome == "unexpected" and "id and a title" in str(jobs.detail)


async def test_workday_says_when_its_applications_query_is_missing() -> None:
    case = cases()["workday"]
    del case.config["candidates_query"]
    assert outcomes(await check("workday", case=case)) == {
        "sign_in": "ok",
        "jobs": "ok",
        "applications": "not_set_up",
    }
