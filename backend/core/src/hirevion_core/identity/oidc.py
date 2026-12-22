"""OpenID Connect for single sign-on (D4-2 SP-19, ADR-0087): the authorization code flow with
PKCE, built on `pyjwt` and `httpx` rather than a client library.

- **Discovery** must name the issuer it was asked about, exactly, and every endpoint it announces
  must be https (plain http only with `allow_private`, for the local Keycloak).
- **Fetches** go through the integrations' SSRF guard (ADR-0064): public addresses only, checked
  again at connect time, no redirects, answers capped at 1 MiB.
- **ID tokens** pass OIDC Core 3.1.3.7: an asymmetric algorithm (never `none` or HMAC, so the
  provider's public key can't be used as an HMAC secret), a key from the provider's key set by
  `kid` (fetched again once for an unknown `kid`, at most once a minute), `iss`, `aud`, `azp`
  when there are several audiences, `exp` and `iat` with a minute's leeway, and the `nonce`. An
  Entra connection also needs its tenant's `tid`; a step-up needs a fresh `auth_time`.
- **What providers differ in** comes from discovery: how the client proves itself at the token
  endpoint, whether the answer names its issuer (RFC 9207), whether there is a scope named after
  the role claim (Okta's `groups`), and where the claims are that the ID token leaves out
  (UserInfo, OIDC Core 5.4: Okta keeps them there).

`OidcError` messages are safe to log and to store: they never hold a token, a code or a secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus, urlencode

import httpx
import jwt

from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.net import (
    check_reachable_publicly,
    check_shape,
    public_transport,
)

# Asymmetric only: an HMAC algorithm would let the public key act as the shared secret.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512")
SCOPES = ("openid", "email", "profile")
LEEWAY_SECONDS = 60
MAX_BYTES = 1024 * 1024
DISCOVERY_TTL_SECONDS = 3600
KEYS_TTL_SECONDS = 3600
# An unknown `kid` fetches the key set again, but no more often than this.
KEYS_MISS_INTERVAL_SECONDS = 60
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_ERROR_CODE = re.compile(r"^[a-z_]{1,40}$")


class OidcError(Exception):
    """The provider, or what it sent, was refused. The message is safe to log."""


@dataclass(frozen=True, slots=True)
class Provider:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str | None = None
    # `client_secret_post` when the provider takes it, else `client_secret_basic`.
    auth_method: str = "client_secret_post"
    scopes: frozenset[str] = frozenset()
    # The provider names itself in every answer (`iss`, RFC 9207), so one without it is refused.
    names_itself: bool = False


@dataclass(frozen=True, slots=True)
class Tokens:
    """What a code was traded for."""

    id_token: str
    access_token: str | None


@dataclass(frozen=True, slots=True)
class Expected:
    """What this sign-in's ID token must say."""

    client_id: str
    nonce: str
    # Entra: the organisation's tenant (`tid`).
    tenant_id: str | None = None
    # A step-up: the sign-in at the provider must be this recent (epoch seconds).
    auth_after: int | None = None


@dataclass
class _Keys:
    keys: list[tuple[str | None, str | None, jwt.PyJWK]]
    fetched_at: float
    missed_at: float | None = None


def entra_issuer(tenant_id: str) -> str:
    """The issuer of one Entra tenant. `common`, `organizations` and `consumers` are refused:
    a connection trusts one tenant, never any tenant."""
    try:
        tenant = str(uuid.UUID(tenant_id.strip()))
    except (ValueError, AttributeError) as error:
        raise OidcError("The Entra tenant must be its directory (tenant) ID, a GUID") from error
    return f"https://login.microsoftonline.com/{tenant}/v2.0"


def pkce_pair() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge (RFC 7636)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class OidcClient:
    """One per process: it caches each provider's discovery document and keys."""

    def __init__(
        self,
        *,
        allow_private: bool,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._allow_private = allow_private
        self._transport = transport
        self._clock = clock
        self._providers: dict[str, tuple[float, Provider]] = {}
        self._keys: dict[str, _Keys] = {}

    # HTTP

    def _checked(self, url: str, what: str) -> str:
        try:
            check_shape(url, allow_private=self._allow_private)
        except AdapterError as error:
            raise OidcError(
                f"The provider's {what} isn't an acceptable https:// address"
            ) from error
        return url

    async def _client(self, url: str) -> httpx.AsyncClient:
        transport = self._transport
        if transport is None and not self._allow_private:
            try:
                await check_reachable_publicly(url, allow_private=False)
            except AdapterError as error:
                raise OidcError("The provider's address isn't a public one") from error
            transport = public_transport()
        return httpx.AsyncClient(
            timeout=TIMEOUT, follow_redirects=False, transport=transport, trust_env=False
        )

    async def _call(
        self,
        method: str,
        url: str,
        what: str,
        form: Mapping[str, str] | None = None,
        authorization: str | None = None,
    ) -> tuple[int, Any]:
        headers = {"Accept": "application/json"}
        if authorization is not None:
            headers["Authorization"] = authorization
        async with await self._client(url) as client:
            try:
                async with client.stream(
                    method,
                    url,
                    data=dict(form) if form else None,
                    headers=headers,
                ) as response:
                    if response.is_redirect:
                        raise OidcError(f"The provider's {what} redirected; that isn't followed")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise OidcError(f"The provider's {what} answer is too large")
                    status = response.status_code
            except httpx.HTTPError as error:
                raise OidcError(f"The provider's {what} can't be reached") from error
        try:
            return status, json.loads(body) if body else None
        except ValueError as error:
            raise OidcError(f"The provider's {what} didn't answer with JSON") from error

    async def _get_object(
        self, url: str, what: str, authorization: str | None = None
    ) -> dict[str, Any]:
        status, document = await self._call("GET", url, what, authorization=authorization)
        if status != 200 or not isinstance(document, dict):
            raise OidcError(f"The provider's {what} answered {status}")
        return document

    # Discovery

    async def provider(self, issuer: str) -> Provider:
        """The provider's endpoints from its discovery document (cached for an hour)."""
        now = self._clock()
        cached = self._providers.get(issuer)
        if cached is not None and cached[0] > now:
            return cached[1]
        self._checked(issuer, "issuer")
        document = await self._get_object(
            f"{issuer.rstrip('/')}/.well-known/openid-configuration", "discovery document"
        )
        if document.get("issuer") != issuer:
            raise OidcError("The discovery document names another issuer")
        endpoints: dict[str, str] = {}
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            value = document.get(name)
            if not isinstance(value, str):
                raise OidcError(f"The discovery document has no {name}")
            endpoints[name] = self._checked(value, name.replace("_", " "))
        userinfo = document.get("userinfo_endpoint")
        provider = Provider(
            issuer=issuer,
            **endpoints,
            userinfo_endpoint=self._checked(userinfo, "userinfo endpoint")
            if isinstance(userinfo, str)
            else None,
            auth_method=_auth_method(document),
            scopes=frozenset(_strings(document.get("scopes_supported"))),
            names_itself=document.get("authorization_response_iss_parameter_supported") is True,
        )
        self._providers[issuer] = (now + DISCOVERY_TTL_SECONDS, provider)
        return provider

    # The flow

    def authorization_url(
        self,
        provider: Provider,
        *,
        client_id: str,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
        login_hint: str | None = None,
        prompt: str | None = None,
        max_age: int | None = None,
        role_claim: str | None = None,
    ) -> str:
        # Okta gives the groups only to a request with its `groups` scope; Entra and Keycloak
        # have no such scope and refuse one they don't know, so it is asked for when announced.
        extra = [role_claim] if role_claim in provider.scopes - set(SCOPES) else []
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join([*SCOPES, *(name for name in extra if name)]),
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if login_hint:
            params["login_hint"] = login_hint
        if prompt:
            params["prompt"] = prompt
        if max_age is not None:
            params["max_age"] = str(max_age)
        return f"{provider.authorization_endpoint}?{urlencode(params)}"

    async def exchange_code(
        self,
        provider: Provider,
        *,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> Tokens:
        """Trades the code for the ID token, with the PKCE verifier and the client's secret, in
        the body or as Basic authentication, whichever the provider takes."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        authorization = None
        if provider.auth_method == "client_secret_basic":
            # RFC 6749 2.3.1: both are form-encoded first.
            pair = f"{quote_plus(client_id)}:{quote_plus(client_secret)}".encode("ascii")
            authorization = f"Basic {base64.b64encode(pair).decode('ascii')}"
        else:
            form |= {"client_id": client_id, "client_secret": client_secret}
        status, answer = await self._call(
            "POST", provider.token_endpoint, "token endpoint", form, authorization
        )
        if status != 200 or not isinstance(answer, dict):
            error = answer.get("error") if isinstance(answer, dict) else None
            named = f" ({error})" if isinstance(error, str) and _ERROR_CODE.match(error) else ""
            raise OidcError(f"The provider refused the code: {status}{named}")
        token = answer.get("id_token")
        if not isinstance(token, str) or not token:
            raise OidcError("The provider sent no ID token")
        access = answer.get("access_token")
        return Tokens(token, access if isinstance(access, str) and access else None)

    async def userinfo(
        self, provider: Provider, access_token: str, *, subject: str
    ) -> dict[str, Any]:
        """What the provider's UserInfo endpoint says about the person the ID token named; an
        answer about anyone else is refused (OIDC Core 5.3.2)."""
        if provider.userinfo_endpoint is None:
            raise OidcError("The provider has no UserInfo endpoint")
        found = await self._get_object(
            provider.userinfo_endpoint, "UserInfo endpoint", f"Bearer {access_token}"
        )
        if found.get("sub") != subject:
            raise OidcError("The UserInfo answer is about someone else")
        return found

    # Keys and tokens

    async def _fetch_keys(
        self, provider: Provider
    ) -> list[tuple[str | None, str | None, jwt.PyJWK]]:
        document = await self._get_object(provider.jwks_uri, "key set")
        found: list[tuple[str | None, str | None, jwt.PyJWK]] = []
        for entry in document.get("keys") or []:
            if not isinstance(entry, dict) or entry.get("use", "sig") != "sig":
                continue
            try:
                key = jwt.PyJWK.from_dict(entry)
            except jwt.PyJWTError:
                continue  # a key type or curve we don't use
            kid = entry.get("kid")
            alg = entry.get("alg")
            found.append(
                (kid if isinstance(kid, str) else None, alg if isinstance(alg, str) else None, key)
            )
        return found

    async def _key(self, provider: Provider, kid: str | None, alg: str) -> jwt.PyJWK:
        now = self._clock()
        cached = self._keys.get(provider.jwks_uri)
        if cached is None or now - cached.fetched_at > KEYS_TTL_SECONDS:
            cached = _Keys(await self._fetch_keys(provider), now)
            self._keys[provider.jwks_uri] = cached
        key = _pick(cached.keys, kid, alg)
        if key is None and (
            cached.missed_at is None or now - cached.missed_at >= KEYS_MISS_INTERVAL_SECONDS
        ):
            cached = _Keys(await self._fetch_keys(provider), now, missed_at=now)
            self._keys[provider.jwks_uri] = cached
            key = _pick(cached.keys, kid, alg)
        if key is None:
            raise OidcError("The token's signing key isn't in the provider's key set")
        return key

    async def verify_id_token(
        self, provider: Provider, token: str, expected: Expected
    ) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise OidcError("The ID token isn't a signed token") from error
        alg = header.get("alg")
        if alg not in ALGORITHMS:
            raise OidcError("The ID token's algorithm isn't accepted")
        kid = header.get("kid")
        key = await self._key(provider, kid if isinstance(kid, str) else None, alg)
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key.key,
                algorithms=[alg],
                audience=expected.client_id,
                issuer=provider.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as error:
            raise OidcError(f"The ID token was refused: {type(error).__name__}") from error
        _check_claims(claims, expected)
        return claims


def _strings(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _auth_method(document: Mapping[str, Any]) -> str:
    """How we prove who we are at the token endpoint. Discovery leaves the list out when only
    Basic is taken (OIDC Discovery 3)."""
    methods = _strings(document.get("token_endpoint_auth_methods_supported")) or [
        "client_secret_basic"
    ]
    for method in ("client_secret_post", "client_secret_basic"):
        if method in methods:
            return method
    raise OidcError("The provider's token endpoint doesn't take a client secret")


def with_userinfo(claims: Mapping[str, Any], found: Mapping[str, Any]) -> dict[str, Any]:
    """The ID token's claims, completed by UserInfo's. The signed token wins, and "verified" only
    ever describes the email address it came with."""
    merged = {**found, **claims}
    if found.get("email") != merged.get("email"):
        merged["email_verified"] = claims.get("email_verified")
    return merged


def _pick(
    keys: list[tuple[str | None, str | None, jwt.PyJWK]], kid: str | None, alg: str
) -> jwt.PyJWK | None:
    usable = [(k, key) for k, key_alg, key in keys if key_alg in (None, alg)]
    if kid is not None:
        return next((key for k, key in usable if k == kid), None)
    # No `kid`: only a key set with a single usable key is unambiguous.
    return usable[0][1] if len(usable) == 1 else None


def _check_claims(claims: Mapping[str, Any], expected: Expected) -> None:
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise OidcError("The ID token's subject is missing or too long")
    audience = claims.get("aud")
    azp = claims.get("azp")
    if isinstance(audience, list) and len(audience) > 1 and azp is None:
        raise OidcError("The ID token has several audiences and no authorised party")
    if azp is not None and azp != expected.client_id:
        raise OidcError("The ID token was issued to another client")
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(
        nonce.encode("utf-8"), expected.nonce.encode("utf-8")
    ):
        raise OidcError("The ID token's nonce doesn't match this sign-in")
    if expected.tenant_id is not None and claims.get("tid") != expected.tenant_id:
        raise OidcError("The ID token comes from another Entra tenant")
    if expected.auth_after is not None:
        auth_time = claims.get("auth_time")
        if not isinstance(auth_time, int | float) or isinstance(auth_time, bool):
            raise OidcError("The provider didn't say when the person signed in (auth_time)")
        if auth_time < expected.auth_after - LEEWAY_SECONDS:
            raise OidcError("The provider didn't ask the person to sign in again")


__all__ = [
    "ALGORITHMS",
    "Expected",
    "OidcClient",
    "OidcError",
    "Provider",
    "Tokens",
    "entra_issuer",
    "pkce_pair",
    "with_userinfo",
]
