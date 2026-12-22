"""The custom REST adapter against a local mock ATS (D6-2; ADR-0064): what it sends (paths,
auth, body mapping) and how it reads answers (pointers, missing fields, errors, limits)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpcore
import httpx
import pytest

from hirevion_core.integrations.adapters import build_adapter, validate
from hirevion_core.integrations.adapters.custom_rest import pointer
from hirevion_core.integrations.adapters.http import MAX_BYTES
from hirevion_core.integrations.model import AdapterError, ExternalJob, OutboundResult
from hirevion_core.integrations.net import (
    PublicOnlyBackend,
    _public,
    check_reachable_publicly,
    check_shape,
    public_transport,
)

CONFIG: dict[str, Any] = {
    "base_url": "https://ats.example.test/api",
    "auth": {"scheme": "header", "header": "X-Api-Key"},
    "jobs": {
        "path": "/jobs",
        "items": "/data",
        "fields": {
            "external_id": "/id",
            "title": "/name",
            "location": "/office/name",
            "state": "/status",
        },
        "closed_values": ["closed"],
    },
    "candidates": {
        "path": "/jobs/{job_id}/applications",
        "items": "/data",
        "fields": {
            "application_external_id": "/id",
            "external_id": "/candidate/id",
            "name": "/candidate/name",
            "email": "/candidate/email",
        },
    },
    "results": {
        "method": "PUT",
        "path": "/applications/{application_id}/assessment",
        "fields": {"score": "overall_score", "status": "hiring_status", "skills": "skills"},
    },
}


class MockAts:
    """A local stand-in for an ATS: records requests and answers from fixtures."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answers: dict[tuple[str, str], httpx.Response] = {
            ("GET", "/api/jobs"): httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 7,
                            "name": "Backend Engineer",
                            "office": {"name": "Pune"},
                            "status": "open",
                        },
                        {"id": 8, "name": "Old role", "status": "closed"},
                        {"id": None, "name": "No id"},
                    ]
                },
            ),
            ("GET", "/api/jobs/7/applications"): httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "a-1",
                            "candidate": {
                                "id": "c-1",
                                "name": "Asha Rao",
                                "email": "asha@example.test",
                            },
                        },
                        {"id": "a-2", "candidate": {"id": "c-2"}},
                    ]
                },
            ),
            ("PUT", "/api/applications/a-1/assessment"): httpx.Response(204),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers.get((request.method, request.url.path), httpx.Response(404))


async def adapter_for(ats: MockAts, config: dict[str, Any] = CONFIG) -> Any:
    return await build_adapter(
        "custom_rest",
        config,
        {"token": "s3cret"},
        allow_private=False,
        transport=httpx.MockTransport(ats),
    )


async def test_jobs_are_read_through_the_mapping_with_the_auth_header() -> None:
    ats = MockAts()
    adapter = await adapter_for(ats)
    jobs = await adapter.jobs()
    assert jobs == [
        ExternalJob(external_id="7", title="Backend Engineer", location="Pune", state="open"),
        ExternalJob(external_id="8", title="Old role", state="closed"),
    ]
    assert ats.requests[0].headers["x-api-key"] == "s3cret"
    assert ats.requests[0].url == "https://ats.example.test/api/jobs"


async def test_candidates_skip_records_missing_required_fields() -> None:
    adapter = await adapter_for(MockAts())
    found = await adapter.candidates(ExternalJob(external_id="7", title="x"))
    assert [(c.external_id, c.application_external_id, c.email) for c in found] == [
        ("c-1", "a-1", "asha@example.test")
    ]


async def test_a_result_is_sent_with_the_configured_method_path_and_names() -> None:
    ats = MockAts()
    adapter = await adapter_for(ats)
    written = await adapter.push_result(
        OutboundResult(
            application_external_id="a-1",
            candidate_external_id="c-1",
            interview_id=UUID(int=1),
            evaluation_id=UUID(int=2),
            overall_score=7.5,
            communication_score=None,
            hiring_status="shortlisted",
            completed_at=datetime(2026, 12, 1, tzinfo=UTC),
            skills={"Python": 8.0},
        )
    )
    assert written is True
    sent = ats.requests[-1]
    assert sent.method == "PUT" and sent.url.path == "/api/applications/a-1/assessment"
    assert json.loads(sent.content) == {
        "score": 7.5,
        "status": "shortlisted",
        "skills": {"Python": 8.0},
    }


async def test_a_withheld_score_goes_with_its_reason_when_every_field_is_sent() -> None:
    """Without a field mapping every neutral field is sent: null isn't left to be read as 0."""
    ats = MockAts()
    config = {**CONFIG, "results": {k: v for k, v in CONFIG["results"].items() if k != "fields"}}
    adapter = await adapter_for(ats, config)
    await adapter.push_result(
        OutboundResult(
            application_external_id="a-1",
            candidate_external_id="c-1",
            interview_id=UUID(int=1),
            evaluation_id=UUID(int=2),
            overall_score=None,
            communication_score=None,
            hiring_status="under_review",
            completed_at=None,
            withheld_reason="low_coverage",
        )
    )
    sent = json.loads(ats.requests[-1].content)
    assert sent["overall_score"] is None and sent["withheld_reason"] == "low_coverage"


async def test_ids_are_escaped_into_paths() -> None:
    ats = MockAts()
    adapter = await adapter_for(ats)
    with pytest.raises(AdapterError):
        await adapter.candidates(ExternalJob(external_id="../../admin", title="x"))
    assert ats.requests[-1].url.raw_path.startswith(b"/api/jobs/..%2F..%2Fadmin/")


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "refused the credentials"), (500, "answered 500"), (302, "redirected")],
)
async def test_errors_name_the_call_never_the_body(status: int, message: str) -> None:
    ats = MockAts()
    ats.answers[("GET", "/api/jobs")] = httpx.Response(
        status, text="token=s3cret leaked", headers={"location": "http://169.254.169.254/"}
    )
    adapter = await adapter_for(ats)
    with pytest.raises(AdapterError, match=message) as caught:
        await adapter.jobs()
    assert "s3cret" not in str(caught.value)


async def test_an_oversized_or_non_json_answer_is_refused() -> None:
    ats = MockAts()
    ats.answers[("GET", "/api/jobs")] = httpx.Response(200, content=b"x" * (MAX_BYTES + 1))
    with pytest.raises(AdapterError, match="over 5 MiB"):
        await (await adapter_for(ats)).jobs()
    ats.answers[("GET", "/api/jobs")] = httpx.Response(200, content=b"<html>")
    with pytest.raises(AdapterError, match="isn't JSON"):
        await (await adapter_for(ats)).jobs()


def test_the_mapping_is_validated() -> None:
    assert validate("custom_rest", CONFIG)["auth"]["scheme"] == "header"
    broken = {**CONFIG, "jobs": {**CONFIG["jobs"], "fields": {"title": "/name"}}}
    with pytest.raises(AdapterError, match="missing"):
        validate("custom_rest", broken)
    with pytest.raises(AdapterError, match="Unknown provider"):
        validate("nobody", CONFIG)
    with pytest.raises(AdapterError):
        validate("custom_rest", {**CONFIG, "results": {"path": "/x", "fields": {"a": "password"}}})


def test_json_pointers() -> None:
    document = {"a": [{"b/c": 1}], "~k": 2}
    assert pointer(document, "/a/0/b~1c") == 1 and pointer(document, "/~0k") == 2
    assert pointer(document, "/a/9") is None and pointer(document, "") == document


async def test_addresses_inside_the_network_are_refused() -> None:
    with pytest.raises(AdapterError, match="https"):
        check_shape("http://ats.example.test", allow_private=False)
    with pytest.raises(AdapterError, match="credentials"):
        check_shape("https://user:pw@ats.example.test", allow_private=False)
    # Found by fuzzing (ADR-0066): these raised ValueError (a 500) or passed with hidden characters.
    for url in (
        "https://[ats.example.test",
        "https://ats.example.test:abc",
        "https://ats.example.test:99999",
        "https://ats.example.test:0",
        "https://ats.example.test/\n",
        "ht\ttps://ats.example.test",
        "https://ats.example.test/a b",
    ):
        with pytest.raises(AdapterError):
            check_shape(url, allow_private=False)
    for url in (
        "https://127.0.0.1",
        "https://169.254.169.254",
        "https://10.0.0.5",
        "https://[::1]",
    ):
        with pytest.raises(AdapterError, match="public"):
            await check_reachable_publicly(url, allow_private=False)
    await check_reachable_publicly("https://127.0.0.1", allow_private=True)


async def test_each_connection_is_checked_when_it_is_made() -> None:
    """A name that answers publicly first and privately later (DNS rebinding) still can't
    connect inside: the backend checks the address it connects to."""
    backend = PublicOnlyBackend()
    for host in ("127.0.0.1", "169.254.169.254", "localhost"):
        with pytest.raises(httpcore.ConnectError, match="public"):
            await backend.connect_tcp(host, 443)
    assert isinstance(public_transport(), httpx.AsyncHTTPTransport)


@pytest.mark.parametrize(
    ("address", "public"),
    [("8.8.8.8", True), ("100.64.0.1", False), ("::ffff:127.0.0.1", False), ("fd00::1", False)],
)
def test_only_global_addresses_are_public(address: str, public: bool) -> None:
    assert _public(address) is public


@pytest.mark.parametrize(
    "broken",
    [
        {"auth": "bearer"},
        {"results": ["x"]},
        {"jobs": {**CONFIG["jobs"], "closed_values": "closed"}},
        {"jobs": {**CONFIG["jobs"], "fields": ["id"]}},
        {"base_url": "ftp://ats.example.test"},
    ],
)
def test_mappings_of_the_wrong_shape_are_refused(broken: dict[str, Any]) -> None:
    with pytest.raises(AdapterError):
        validate("custom_rest", {**CONFIG, **broken})
