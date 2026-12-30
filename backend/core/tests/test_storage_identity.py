"""Storage without an account key: the pod's token is swapped for one of its managed identity, and
URLs are signed with a user delegation key (ADR-0171)."""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from azure.core.exceptions import ClientAuthenticationError
from azure.storage.blob import UserDelegationKey
from pydantic import ValidationError

from hirevion_core.storage import identity
from hirevion_core.storage.identity import (
    AsyncWorkloadIdentity,
    DelegationKeys,
    Federation,
    WorkloadIdentity,
)
from hirevion_core.storage.paths import job_blob
from hirevion_core.storage.service import StorageService, StorageSettings

ORG = UUID("01920000-0000-7000-8000-000000000001")
JOB = UUID("01920000-0000-7000-8000-0000000000bb")
SCOPE = "https://storage.azure.com/.default"


@pytest.fixture
def pod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    token = tmp_path / "token"
    token.write_text("from-kubernetes-1\n", encoding="utf-8")
    monkeypatch.setenv("AZURE_TENANT_ID", "the-tenant")
    monkeypatch.setenv("AZURE_CLIENT_ID", "the-client")
    monkeypatch.setenv("AZURE_FEDERATED_TOKEN_FILE", str(token))
    monkeypatch.delenv("AZURE_AUTHORITY_HOST", raising=False)
    return token


def signed_in(answers: list[httpx.Response], asked: list[httpx.Request]) -> WorkloadIdentity:
    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return answers.pop(0)

    federation = Federation.from_environment()
    assert federation is not None
    return WorkloadIdentity(federation, httpx.MockTransport(answer))


def token(value: str, seconds: int) -> httpx.Response:
    return httpx.Response(200, json={"access_token": value, "expires_in": seconds})


def test_the_pods_token_is_swapped_once_and_kept(pod: Path) -> None:
    asked: list[httpx.Request] = []
    who = signed_in([token("first", 3600)], asked)
    got = who.get_token(SCOPE)
    assert got.token == "first"  # noqa: S105
    assert got.expires_on == pytest.approx(time.time() + 3600, abs=5)
    assert who.get_token(SCOPE).token == "first"  # noqa: S105
    (request,) = asked
    assert str(request.url) == "https://login.microsoftonline.com/the-tenant/oauth2/v2.0/token"
    sent = parse_qs(request.content.decode())
    assert sent["client_id"] == ["the-client"]
    assert sent["scope"] == [SCOPE]
    assert sent["client_assertion"] == ["from-kubernetes-1"]


async def test_a_token_about_to_run_out_is_renewed_with_the_files_new_content(pod: Path) -> None:
    asked: list[httpx.Request] = []
    who = AsyncWorkloadIdentity(
        signed_in([token("first", identity.EARLY_SECONDS - 1), token("second", 3600)], asked)
    )
    assert (await who.get_token(SCOPE)).token == "first"  # noqa: S105
    pod.write_text("from-kubernetes-2", encoding="utf-8")
    assert (await who.get_token(SCOPE)).token == "second"  # noqa: S105
    assert parse_qs(asked[1].content.decode())["client_assertion"] == ["from-kubernetes-2"]


def test_a_refusal_is_an_authentication_error(pod: Path) -> None:
    refused = httpx.Response(400, json={"error": "invalid_client"})
    with pytest.raises(ClientAuthenticationError, match="invalid_client"):
        signed_in([refused], []).get_token(SCOPE)


def test_an_account_without_a_key_needs_an_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AZURE_FEDERATED_TOKEN_FILE", raising=False)
    monkeypatch.delenv("AZURE_STORAGE_KEY", raising=False)
    with pytest.raises(ValidationError, match="AZURE_STORAGE_KEY"):
        StorageSettings(azure_storage_account="hirevion")


def delegation_key() -> UserDelegationKey:
    key = UserDelegationKey()
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    key.signed_oid = "the-object"
    key.signed_tid = "the-tenant"
    key.signed_start = key.signed_expiry = now
    key.signed_service, key.signed_version = "b", "2025-01-05"
    key.value = "a2V5"
    return key


class FakeBlobs:
    fetched = 0

    def __init__(self, url: str, credential: Any) -> None:
        assert url == "https://hirevion.blob.core.windows.net"

    def __enter__(self) -> "FakeBlobs":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get_user_delegation_key(self, start: datetime, until: datetime) -> UserDelegationKey:
        assert until - start <= timedelta(days=7)
        FakeBlobs.fetched += 1
        return delegation_key()


def test_urls_are_signed_with_a_delegation_key(pod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(identity, "BlobServiceClient", FakeBlobs)
    monkeypatch.delenv("AZURE_STORAGE_KEY", raising=False)
    FakeBlobs.fetched = 0
    endpoint = "https://hirevion.blob.core.windows.net"
    service = StorageService(
        StorageSettings(
            azure_storage_account="hirevion",
            azure_storage_endpoint=endpoint,
            storage_public_endpoint=endpoint,
        )
    )
    for _ in range(3):
        url = service.upload_url(ORG, job_blob(ORG, JOB, "jd.pdf"))
    query = parse_qs(urlsplit(url).query)
    assert query["sp"] == ["cw"]
    assert query["skoid"] == ["the-object"]
    assert query["spr"] == ["https"]
    assert FakeBlobs.fetched == 1


def test_a_key_near_its_end_is_fetched_before_it_signs_again(
    pod: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(identity, "BlobServiceClient", FakeBlobs)
    FakeBlobs.fetched = 0
    keys = DelegationKeys("https://hirevion.blob.core.windows.net", signed_in([], []))
    keys.current()
    keys._until = datetime.now(UTC) + identity.KEY_LEFT - timedelta(minutes=1)
    keys.current()
    assert FakeBlobs.fetched == 2


def test_an_account_key_still_wins(pod: Path) -> None:
    settings = StorageSettings(azure_storage_account="hirevion", azure_storage_key="a2V5")  # type: ignore[arg-type]
    url = StorageService(settings).download_url(ORG, job_blob(ORG, JOB, "jd.pdf"))
    assert "skoid" not in url
