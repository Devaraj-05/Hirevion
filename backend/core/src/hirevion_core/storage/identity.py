"""Azure sign-in without a stored key (ADR-0171).

In the cloud a pod has a short-lived token that Kubernetes writes to a file, and Entra ID swaps
it for an access token of the pod's managed identity ("workload identity"). That is one HTTP
request, so it is written here instead of adding the azure-identity package. No key of the storage
account exists: shared keys are switched off (`infra/terraform/storage.tf`), and the URLs that
browsers get are signed with a "user delegation key" that this identity may ask for.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from azure.core.credentials import AccessToken
from azure.core.exceptions import ClientAuthenticationError
from azure.storage.blob import BlobServiceClient, UserDelegationKey

DEFAULT_AUTHORITY = "https://login.microsoftonline.com/"
# Asked for again this long before it runs out, so no request is sent with a dying token.
EARLY_SECONDS = 300
# A delegation key may live seven days; a day is plenty, and it is renewed long before.
KEY_LIFE = timedelta(days=1)
KEY_RENEW = timedelta(hours=12)
# No URL signed with it may outlive the key.
KEY_LEFT = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class Federation:
    """What the workload identity webhook puts into a pod's environment."""

    tenant: str
    client: str
    token_file: Path
    authority: str = DEFAULT_AUTHORITY

    @classmethod
    def from_environment(cls) -> Federation | None:
        tenant, client, file = (
            os.environ.get(name, "")
            for name in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_FEDERATED_TOKEN_FILE")
        )
        if not (tenant and client and file):
            return None
        authority = os.environ.get("AZURE_AUTHORITY_HOST") or DEFAULT_AUTHORITY
        return cls(tenant, client, Path(file), authority)


class WorkloadIdentity:
    """A credential for azure-core's synchronous clients; `AsyncWorkloadIdentity` for the others."""

    def __init__(
        self, federation: Federation, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._federation = federation
        self._transport = transport
        self._tokens: dict[str, AccessToken] = {}
        self._lock = threading.Lock()

    def get_token(self, *scopes: str, **_: Any) -> AccessToken:
        scope = " ".join(scopes)
        with self._lock:
            token = self._tokens.get(scope)
            if token is None or token.expires_on - time.time() < EARLY_SECONDS:
                token = self._tokens[scope] = self._exchange(scope)
            return token

    def _exchange(self, scope: str) -> AccessToken:
        who = self._federation
        url = f"{who.authority.rstrip('/')}/{who.tenant}/oauth2/v2.0/token"
        with httpx.Client(transport=self._transport, timeout=10) as client:
            answer = client.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": who.client,
                    "scope": scope,
                    "client_assertion_type": (
                        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                    ),
                    # Read each time: Kubernetes replaces the file every hour.
                    "client_assertion": who.token_file.read_text(encoding="utf-8").strip(),
                },
            )
        if answer.status_code != httpx.codes.OK:
            # The answer names the reason (a missing federated credential, say), and no token.
            reason = answer.text[:300]
            raise ClientAuthenticationError(f"Entra ID refused this identity: {reason}")
        body = answer.json()
        return AccessToken(str(body["access_token"]), int(time.time()) + int(body["expires_in"]))


class AsyncWorkloadIdentity:
    def __init__(self, inner: WorkloadIdentity) -> None:
        self._inner = inner

    async def get_token(self, *scopes: str, **options: Any) -> AccessToken:
        return await asyncio.to_thread(self._inner.get_token, *scopes, **options)

    async def close(self) -> None:
        return None

    async def __aenter__(self) -> AsyncWorkloadIdentity:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class DelegationKeys:
    """The key that signs URLs, kept until half its life is over.

    Signing is a plain function that the API calls while it answers a request, so the first key
    of a process is fetched there and then (one short request); every later one is fetched by a
    thread while the old one still works."""

    def __init__(self, account_url: str, credential: WorkloadIdentity) -> None:
        self._account_url = account_url
        self._credential = credential
        self._key: UserDelegationKey | None = None
        self._until = datetime.min.replace(tzinfo=UTC)
        self._lock = threading.Lock()
        self._renewing = False

    def current(self) -> UserDelegationKey:
        now = datetime.now(UTC)
        if self._key is None or self._until - now < KEY_LEFT:
            with self._lock:
                if self._key is None or self._until - now < KEY_LEFT:
                    self._fetch()
        elif self._until - now < KEY_LIFE - KEY_RENEW and not self._renewing:
            self._renewing = True
            threading.Thread(target=self._renew, name="storage-key", daemon=True).start()
        assert self._key is not None  # noqa: S101 (_fetch sets it or raises)
        return self._key

    def _renew(self) -> None:
        try:
            with self._lock:
                self._fetch()
        except Exception:  # noqa: S110 (the old key works on; the next call tries again)
            pass
        finally:
            self._renewing = False

    def _fetch(self) -> None:
        # Five minutes back, for a clock that is a little ahead of Azure's.
        start = datetime.now(UTC) - timedelta(minutes=5)
        until = start + KEY_LIFE
        with BlobServiceClient(self._account_url, credential=self._credential) as client:
            self._key = client.get_user_delegation_key(start, until)
        self._until = until
