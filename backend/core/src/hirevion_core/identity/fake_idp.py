"""An in-process OpenID provider for tests (D4-2, ADR-0087); the running services never use it.

It serves discovery, its keys, the token endpoint and (when `userinfo` is set) UserInfo through an
`httpx.MockTransport`, and `authorize` stands in for a person signing in at the provider: it reads
the authorization URL the way a provider would and returns the code and state the browser would
bring back.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote_plus, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey


@dataclass
class _Grant:
    claims: dict[str, Any]
    challenge: str
    redirect_uri: str


@dataclass
class FakeIdp:
    issuer: str = "https://idp.example.test/realms/acme"
    client_id: str = "hirevion"
    client_secret: str = "fake-client-secret"  # noqa: S105 (a test provider's)
    # What discovery says the issuer is (a test makes it lie).
    discovery_issuer: str | None = None
    # Endpoints discovery announces in place of the usual ones (a test makes one plain http).
    endpoint_overrides: dict[str, str] = field(default_factory=dict)
    key: RSAPrivateKey = field(
        # A pretend provider's throwaway key, for tests and local runs.
        # nosemgrep: python.cryptography.security.insufficient-rsa-key-size.insufficient-rsa-key-size  # noqa: E501
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    kid: str = "key-1"
    # What discovery adds or leaves out (None), such as `scopes_supported`.
    announces: dict[str, Any] = field(default_factory=dict)
    # Claims the provider keeps for UserInfo instead of the ID token (as Okta does); None: no such
    # endpoint. The person's `sub` is added unless a test sets another.
    userinfo: dict[str, Any] | None = None
    userinfo_requests: list[str] = field(default_factory=list)
    jwks_fetches: int = 0
    token_requests: list[dict[str, str]] = field(default_factory=list)
    _grants: dict[str, _Grant] = field(default_factory=dict)
    _subject: str = ""

    # What the provider serves

    @property
    def endpoints(self) -> dict[str, str]:
        base = f"{self.issuer}/protocol/openid-connect"
        return {
            "authorization_endpoint": f"{base}/auth",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/certs",
            **({"userinfo_endpoint": f"{base}/userinfo"} if self.userinfo is not None else {}),
            **self.endpoint_overrides,
        }

    def discovery(self) -> dict[str, Any]:
        document = {
            "issuer": self.discovery_issuer or self.issuer,
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            **self.endpoints,
            **self.announces,
        }
        return {key: value for key, value in document.items() if value is not None}

    def jwks(self) -> dict[str, Any]:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**public, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def rotate(self, kid: str) -> None:
        """A new signing key under a new id; the old one is gone from the key set."""
        # A pretend provider's throwaway key, for tests and local runs.
        # nosemgrep: python.cryptography.security.insufficient-rsa-key-size.insufficient-rsa-key-size  # noqa: E501
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = kid

    # Tokens

    def claims(self, **overrides: Any) -> dict[str, Any]:
        now = int(time.time())
        return {
            "iss": self.issuer,
            "aud": self.client_id,
            "sub": "subject-1",
            "iat": now,
            "exp": now + 300,
            "auth_time": now,
            "email": "ada@acme-sso.example.test",
            "email_verified": True,
            "name": "Ada Lovelace",
            **overrides,
        }

    def token(self, claims: dict[str, Any], *, kid: str | None = None) -> str:
        return jwt.encode(
            {key: value for key, value in claims.items() if value is not None},
            self.key,
            algorithm="RS256",
            headers={"kid": kid or self.kid},
        )

    def authorize(self, url: str, claims: dict[str, Any]) -> tuple[str, str]:
        """Someone signs in at the provider: the code and state it sends the browser back with.
        The nonce from the URL goes into the token unless `claims` sets its own."""
        query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        if not url.startswith(self.endpoints["authorization_endpoint"] + "?"):
            raise AssertionError(f"not this provider's authorization endpoint: {url}")
        if query.get("client_id") != self.client_id or query.get("response_type") != "code":
            raise AssertionError(f"unexpected authorization request: {query}")
        if query.get("code_challenge_method") != "S256" or not query.get("code_challenge"):
            raise AssertionError("PKCE (S256) is required")
        code = secrets.token_urlsafe(16)
        self._grants[code] = _Grant(
            claims={"nonce": query.get("nonce"), **claims},
            challenge=query["code_challenge"],
            redirect_uri=query["redirect_uri"],
        )
        return code, query["state"]

    # The transport

    def _client(self, request: httpx.Request, form: dict[str, str]) -> tuple[str, str]:
        """Who the client says it is: in the body or as Basic authentication, never both."""
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return form.get("client_id", ""), form.get("client_secret", "")
        if "client_secret" in form:
            raise AssertionError("two ways of client authentication in one request")
        name, _, secret = base64.b64decode(value).decode().partition(":")
        return unquote_plus(name), unquote_plus(secret)

    def _token_response(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.token_requests.append(form)
        grant = self._grants.pop(form.get("code", ""), None)
        if self._client(request, form) != (self.client_id, self.client_secret):
            return httpx.Response(401, json={"error": "invalid_client"})
        if grant is None or form.get("grant_type") != "authorization_code":
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        if challenge != grant.challenge or form.get("redirect_uri") != grant.redirect_uri:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self._subject = str(grant.claims.get("sub"))
        return httpx.Response(
            200,
            json={
                "access_token": "fake-access-token",
                "token_type": "Bearer",
                "expires_in": 300,
                "id_token": self.token(grant.claims),
            },
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "GET" and url == f"{self.issuer}/.well-known/openid-configuration":
            return httpx.Response(200, json=self.discovery())
        if request.method == "GET" and url == self.endpoints["jwks_uri"]:
            self.jwks_fetches += 1
            return httpx.Response(200, json=self.jwks())
        if request.method == "POST" and url == self.endpoints["token_endpoint"]:
            return self._token_response(request)
        if request.method == "GET" and url == self.endpoints.get("userinfo_endpoint"):
            self.userinfo_requests.append(request.headers.get("authorization", ""))
            if self.userinfo_requests[-1] != "Bearer fake-access-token":
                return httpx.Response(401)
            return httpx.Response(200, json={"sub": self._subject, **(self.userinfo or {})})
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


__all__ = ["FakeIdp"]
