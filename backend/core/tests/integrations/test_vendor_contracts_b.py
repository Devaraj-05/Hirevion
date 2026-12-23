"""SAP SuccessFactors and Oracle Recruiting against local mocks shaped like their documented
APIs (D6-3b; ADR-0065). Live certification needs each vendor's sandbox credentials."""

from __future__ import annotations

import base64
import json
from dataclasses import replace
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from hirevion_core.integrations.adapters import build_adapter, validate
from hirevion_core.integrations.model import AdapterError, ExternalJob

from .test_vendor_contracts import RESULT, Mock

SF = "https://api4.successfactors.test/odata/v2"
ORACLE = "https://fa.oracle.test/hcmRestApi/resources/11.13.18.05"


def params(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}


async def adapter(provider: str, mock: Mock, config: dict[str, Any]) -> Any:
    secrets = {"username": "api@acme", "password": "pw"}
    return await build_adapter(
        provider, config, secrets, allow_private=False, transport=httpx.MockTransport(mock)
    )


# SAP SuccessFactors OData v2


def successfactors(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if path == "/odata/v2/JobRequisition":
        assert q["$format"] == "json" and q["$expand"] == "jobReqLocale"
        assert "$top" not in q  # server-driven paging: $top would cap the whole answer
        if "$skiptoken" not in q:
            locale = {"results": [{"externalTitle": "Backend Engineer", "jobTitle": "BE II"}]}
            first = {
                "jobReqId": "501",
                "location": "Bengaluru",
                "closedDateTime": None,
                "jobReqLocale": locale,
            }
            closed = {
                "jobReqId": "502",
                "location": "Pune",
                "closedDateTime": "/Date(1700000000000)/",
                "jobReqLocale": {"results": [{"jobTitle": "Old role"}]},
            }
            return httpx.Response(
                200,
                json={
                    "d": {
                        "results": [first, closed],
                        "__next": "https://API4.successfactors.test:443/odata/v2/JobRequisition?$skiptoken=2"
                        "&$format=json&$expand=jobReqLocale",
                    }
                },
            )
        return httpx.Response(200, json={"d": {"results": []}})
    if path == "/odata/v2/JobApplication":
        assert q["$filter"] == "jobReqId eq 501 and (status ne 'Rejected')"
        rows = [
            {
                "applicationId": "9001",
                "candidateId": "77",
                "firstName": "Meera",
                "lastName": "Iyer",
                "contactEmail": "meera@example.test",
                "cellPhone": "+91 90000 00000",
            },
            {"applicationId": "9002", "candidateId": None, "firstName": "No", "lastName": "Id"},
        ]
        return httpx.Response(200, json={"d": {"results": rows}})
    if path == "/odata/v2/JobApplicationComments":
        return httpx.Response(201, json={"d": {"commentId": "1"}})
    return httpx.Response(404)


SF_CONFIG = {"base_url": SF, "application_filter": "status ne 'Rejected'", "write_back": True}


async def test_successfactors_follows_next_links_and_reads_locales() -> None:
    mock = Mock(successfactors)
    sf = await adapter("successfactors", mock, SF_CONFIG)
    jobs = await sf.jobs()
    assert [(j.external_id, j.title, j.location, j.state) for j in jobs] == [
        ("501", "Backend Engineer", "Bengaluru", "open"),
        ("502", "Old role", "Pune", "closed"),
    ]
    assert len(mock.requests) == 2
    expected = "Basic " + base64.b64encode(b"api@acme:pw").decode()
    assert mock.requests[0].headers["authorization"] == expected


async def test_successfactors_reads_applications_with_the_organisations_status_rule() -> None:
    sf = await adapter("successfactors", Mock(successfactors), SF_CONFIG)
    [candidate] = await sf.candidates(ExternalJob(external_id="501", title="x"))
    assert (candidate.external_id, candidate.application_external_id) == ("77", "9001")
    assert candidate.name == "Meera Iyer" and candidate.email == "meera@example.test"
    assert await sf.candidates(ExternalJob(external_id="5' or 1 eq 1", title="x")) == []


async def test_successfactors_writes_a_comment_when_asked_to() -> None:
    mock = Mock(successfactors)
    off = await adapter("successfactors", mock, {"base_url": SF})
    assert await off.push_result(RESULT) is False
    on = await adapter("successfactors", mock, SF_CONFIG)
    assert await on.push_result(replace(RESULT, application_external_id="9001")) is True
    sent = mock.requests[-1]
    assert sent.url.path == "/odata/v2/JobApplicationComments"
    body = json.loads(sent.content)
    assert body["applicationId"] == 9001 and "Overall score" in body["content"]


async def test_successfactors_refuses_a_next_link_elsewhere() -> None:
    def elsewhere(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"d": {"results": [], "__next": "https://evil.test/odata/v2/x"}}
        )

    sf = await adapter("successfactors", Mock(elsewhere), {"base_url": SF})
    with pytest.raises(AdapterError, match="somewhere else"):
        await sf.jobs()


def test_successfactors_filters_are_plain_clauses() -> None:
    with pytest.raises(AdapterError):
        validate("successfactors", {"base_url": SF, "application_filter": "x eq 1; drop"})


# Oracle Recruiting Cloud (Fusion HCM REST)
#
# https://docs.oracle.com/en/cloud/saas/human-resources/farws/ (11.13.18.05):
# op-recruitingjobrequisitions-get.html, op-recruitingjobapplications-get.html (an application
# names its candidate by person id) and op-recruitingcandidates-get.html (`findByPersonId`).


def oracle(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    base = "/hcmRestApi/resources/11.13.18.05"
    if path == f"{base}/recruitingJobRequisitions":
        assert q["onlyData"] == "true" and q["limit"] == "100"
        if q["offset"] == "0":
            rows = [
                {"RequisitionId": 300, "Title": "Data Engineer", "PhaseName": "Open"},
                {"RequisitionId": 299, "Title": "Being written", "PhaseName": "Draft"},
            ]
            return httpx.Response(200, json={"items": rows, "hasMore": True, "count": 2})
        assert q["offset"] == "2"
        rows = [{"RequisitionId": 301, "Title": "Analyst", "PhaseName": "Filled"}]
        return httpx.Response(200, json={"items": rows, "hasMore": False})
    if path == f"{base}/recruitingJobApplications":
        assert q["q"] == "RequisitionId=300"
        rows = [
            {
                "JobApplicationId": 7001,
                "CandidatePersonId": 42,
                "CandidateName": "Kiran Das",
                "StateName": "New",
            },
            {"JobApplicationId": 7002, "CandidatePersonId": 43, "DisqualifiedFlag": True},
            {
                "JobApplicationId": 7003,
                "CandidatePersonId": 44,
                "StateName": "Withdrawn by Candidate",
            },
        ]
        return httpx.Response(200, json={"items": rows, "hasMore": False})
    if path == f"{base}/recruitingCandidates":
        assert q["finder"] == "findByPersonId;personId=42" and q["expand"] == "candidatePhones"
        row = {
            "CandidateNumber": "2647",
            "PersonId": 42,
            "FirstName": "Kiran",
            "LastName": "Das",
            "Email": "kiran@example.test",
            "candidatePhones": {"items": [{"PhoneNumber": "98450 00000"}], "hasMore": False},
        }
        return httpx.Response(200, json={"items": [row], "hasMore": False})
    return httpx.Response(404)


async def test_oracle_pages_with_offsets_and_reads_requisitions() -> None:
    mock = Mock(oracle)
    orc = await adapter("oracle_recruiting", mock, {"base_url": ORACLE})
    jobs = await orc.jobs()
    assert [(j.external_id, j.title, j.state) for j in jobs] == [
        ("300", "Data Engineer", "open"),
        ("301", "Analyst", "closed"),
    ]  # one still being written isn't a job yet
    assert mock.requests[0].headers["authorization"].startswith("Basic ")


async def test_oracle_reads_a_requisitions_applications_and_their_people() -> None:
    mock = Mock(oracle)
    orc = await adapter("oracle_recruiting", mock, {"base_url": ORACLE})
    [candidate] = await orc.candidates(ExternalJob(external_id="300", title="x"))
    assert (candidate.external_id, candidate.application_external_id, candidate.name) == (
        "42",
        "7001",
        "Kiran Das",
    )
    assert (candidate.email, candidate.phone) == ("kiran@example.test", "98450 00000")
    assert len(mock.requests) == 2  # disqualified and withdrawn people aren't looked up
    assert await orc.push_result(RESULT) is False  # no write endpoint certified yet


def test_oracle_names_can_be_renamed_but_not_injected() -> None:
    checked = validate("oracle_recruiting", {"base_url": ORACLE, "fields": {"email": "WorkEmail"}})
    assert checked["fields"] == {"email": "WorkEmail"}  # only what was renamed is kept
    with pytest.raises(AdapterError):
        validate("oracle_recruiting", {"base_url": ORACLE, "fields": {"email": "a;b"}})
    with pytest.raises(AdapterError):
        validate("oracle_recruiting", {"base_url": ORACLE, "fields": {"unknown": "x"}})


async def test_oracle_quotes_a_non_numeric_requisition_id() -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(params(request)["q"])
        return httpx.Response(200, json={"items": [], "hasMore": False})

    orc = await adapter("oracle_recruiting", Mock(answer), {"base_url": ORACLE})
    assert await orc.candidates(ExternalJob(external_id="REQ-1'42", title="x")) == []
    assert seen == ["RequisitionId='REQ-1''42'"]


async def test_successfactors_tolerates_a_malformed_locale_and_odd_digits() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        row = {"jobReqId": "9", "jobReqLocale": {"results": [None]}}
        return httpx.Response(200, json={"d": {"results": [row]}})

    sf = await adapter("successfactors", Mock(answer), {"base_url": SF})
    assert await sf.jobs() == []  # no title: skipped, not a crash
    assert await sf.candidates(ExternalJob(external_id="1\u00b2", title="x")) == []
    with pytest.raises(AdapterError):
        validate("successfactors", {"base_url": SF, "title_field": "a,b/c"})
