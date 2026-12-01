"""Workday and iCIMS against local mocks shaped like their documented APIs (D6-3c; ADR-0065).
Live certification needs each vendor's sandbox credentials."""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from hirevion_core.integrations.adapters import build_adapter, validate
from hirevion_core.integrations.model import AdapterError, ExternalJob

from .test_vendor_contracts import RESULT, Mock

WORKDAY = {"base_url": "https://wd5-impl.workday.test", "tenant": "acme_tenant"}
API = "/ccx/api/recruiting/v4/acme_tenant"


def params(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}


def workday(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, params(request)
    if path == "/ccx/oauth2/acme_tenant/token":
        form = parse_qs(request.content.decode())
        assert form == {"grant_type": ["refresh_token"], "refresh_token": ["rt-1"]}
        assert (
            request.headers["authorization"] == "Basic " + base64.b64encode(b"cid:csecret").decode()
        )
        return httpx.Response(200, json={"access_token": "at-1", "token_type": "Bearer"})
    assert request.headers["authorization"] == "Bearer at-1"
    if path == f"{API}/jobRequisitions":
        assert q["limit"] == "100"
        if q["offset"] == "0":
            open_one = {
                "id": "R-1",
                "descriptor": "R-1 Platform Engineer",
                "jobPostingTitle": "Platform Engineer",
                "primaryLocation": {"id": "L1", "descriptor": "Hyderabad"},
                "status": {"descriptor": "Open"},
            }
            return httpx.Response(200, json={"total": 2, "data": [open_one]})
        frozen = {
            "id": "R-2",
            "descriptor": "Old role",
            "status": {"descriptor": "Closed - Filled"},
        }
        return httpx.Response(200, json={"total": 2, "data": [frozen]})
    if path == f"{API}/jobApplications":
        assert q["jobRequisition"] == "R-1"
        row = {
            "id": "JA-9",
            "candidate": {
                "id": "C-5",
                "firstName": "Neha",
                "lastName": "Shah",
                "email": "neha@example.test",
            },
        }
        return httpx.Response(200, json={"total": 1, "data": [row]})
    return httpx.Response(404)


async def wd(mock: Mock) -> Any:
    secrets = {"client_id": "cid", "client_secret": "csecret", "refresh_token": "rt-1"}
    return await build_adapter(
        "workday", WORKDAY, secrets, allow_private=False, transport=httpx.MockTransport(mock)
    )


async def test_workday_signs_in_once_with_the_refresh_token_and_pages_by_offset() -> None:
    mock = Mock(workday)
    adapter = await wd(mock)
    jobs = await adapter.jobs()
    assert [(j.external_id, j.title, j.location, j.state) for j in jobs] == [
        ("R-1", "Platform Engineer", "Hyderabad", "open"),
        ("R-2", "Old role", None, "closed"),
    ]
    tokens = [r for r in mock.requests if r.url.path.endswith("/token")]
    assert len(tokens) == 1


async def test_workday_reads_a_requisitions_applications() -> None:
    adapter = await wd(Mock(workday))
    [candidate] = await adapter.candidates(ExternalJob(external_id="R-1", title="x"))
    assert (candidate.external_id, candidate.application_external_id, candidate.name) == (
        "C-5",
        "JA-9",
        "Neha Shah",
    )
    assert await adapter.push_result(RESULT) is False  # no write endpoint certified yet


def test_workday_names_are_checked() -> None:
    with pytest.raises(AdapterError):
        validate("workday", {**WORKDAY, "tenant": "acme/../x"})
    with pytest.raises(AdapterError):
        validate("workday", {**WORKDAY, "paths": {"requisitions": "a?b"}})
    renamed = validate("workday", {**WORKDAY, "paths": {"applications": "candidates"}})
    assert renamed["paths"]["applications"] == "candidates"


ICIMS = {"customer_id": "1234"}


def icims(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    prefix = "/customers/1234"
    if path == f"{prefix}/search/jobs":
        body = json.loads(request.content)
        last = next(f for f in body["filters"] if f["name"] == "job.id")["value"][0]
        ids = [{"id": 11}, {"id": 12}] if last == "0" else []
        return httpx.Response(200, json={"searchResults": ids})
    if path == f"{prefix}/jobs/11":
        assert params(request) == {"fields": "jobtitle,joblocation,folder"}
        return httpx.Response(
            200,
            json={
                "jobtitle": "QA Engineer",
                "joblocation": {"value": "Noida"},
                "folder": {"value": "Approved"},
            },
        )
    if path == f"{prefix}/jobs/12":
        return httpx.Response(
            200, json={"jobtitle": "Gone", "folder": {"value": "Closed (Filled)"}}
        )
    if path == f"{prefix}/search/applicantworkflows":
        body = json.loads(request.content)
        assert {"name": "applicantworkflow.job.id", "value": ["11"], "operator": "="} in body[
            "filters"
        ]
        return httpx.Response(200, json={"searchResults": [{"id": 501}, {"id": 502}]})
    if path == f"{prefix}/applicantworkflows/501":
        return httpx.Response(
            200, json={"associatedprofile": {"id": 7001}, "status": {"value": "New"}}
        )
    if path == f"{prefix}/applicantworkflows/502":
        return httpx.Response(
            200,
            json={
                "associatedprofile": {"id": 7002},
                "status": {"value": "Rejected - Not Qualified"},
            },
        )
    if path == f"{prefix}/people/7001":
        return httpx.Response(
            200,
            json={
                "firstname": "Arjun",
                "lastname": "Mehta",
                "email": "arjun@example.test",
                "phones": [{"phonenumber": "+91 98111 22233"}],
            },
        )
    return httpx.Response(404)


async def ic(mock: Mock) -> Any:
    return await build_adapter(
        "icims",
        ICIMS,
        {"username": "integration", "password": "pw"},
        allow_private=False,
        transport=httpx.MockTransport(mock),
    )


async def test_icims_searches_jobs_by_id_pages_and_reads_each() -> None:
    mock = Mock(icims)
    adapter = await ic(mock)
    jobs = await adapter.jobs()
    assert [(j.external_id, j.title, j.location, j.state) for j in jobs] == [
        ("11", "QA Engineer", "Noida", "open"),
        ("12", "Gone", None, "closed"),
    ]
    assert mock.requests[0].url.host == "api.icims.com"
    assert mock.requests[0].headers["authorization"].startswith("Basic ")


async def test_icims_reads_a_jobs_applicant_workflows_and_people() -> None:
    adapter = await ic(Mock(icims))
    [candidate] = await adapter.candidates(ExternalJob(external_id="11", title="x"))
    assert (candidate.external_id, candidate.application_external_id) == ("7001", "501")
    assert candidate.name == "Arjun Mehta" and candidate.phone == "+91 98111 22233"
    assert await adapter.push_result(RESULT) is False


def test_icims_customer_id_is_numeric() -> None:
    with pytest.raises(AdapterError):
        validate("icims", {"customer_id": "../admin"})


async def test_icims_settings_survive_being_checked_again() -> None:
    """The stored settings are checked again at every sync: nothing may change."""
    once = validate("icims", ICIMS)
    assert validate("icims", once) == once
    mock = Mock(icims)
    adapter = await build_adapter(
        "icims",
        once,
        {"username": "integration", "password": "pw"},
        allow_private=False,
        transport=httpx.MockTransport(mock),
    )
    assert [j.external_id for j in await adapter.jobs()] == ["11", "12"]
    assert mock.requests[0].url.path == "/customers/1234/search/jobs"


async def test_icims_stops_when_a_search_brings_nothing_new() -> None:
    def same(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"searchResults": [{"id": i} for i in range(1, 1001)]})

    adapter = await ic(Mock(same))
    ids = await adapter._search("jobs", [])
    assert len(ids) == 1000


async def test_workday_signs_in_again_when_its_token_expires() -> None:
    tokens = iter(["old", "new"])
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": next(tokens)})
        calls.append(request.headers["authorization"])
        if request.headers["authorization"] == "Bearer old":
            return httpx.Response(401)
        return httpx.Response(200, json={"total": 0, "data": []})

    adapter = await wd(Mock(answer))
    assert await adapter.jobs() == []
    assert calls == ["Bearer old", "Bearer new"]


def test_workday_paths_of_the_wrong_shape_are_refused() -> None:
    with pytest.raises(AdapterError):
        validate("workday", {**WORKDAY, "paths": ["x"]})
    with pytest.raises(AdapterError):
        validate("workday", {**WORKDAY, "paths": {"application_filter": "offset"}})
