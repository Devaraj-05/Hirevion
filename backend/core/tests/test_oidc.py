"""The OpenID Connect client for single sign-on (D4-2, ADR-0087), against an in-process provider:
discovery, the code exchange with PKCE, and every check an ID token must pass."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.oidc import (
    Expected,
    OidcClient,
    OidcError,
    Tokens,
    entra_issuer,
    pkce_pair,
    with_userinfo,
)


def _client(idp: FakeIdp, **options: Any) -> OidcClient:
    return OidcClient(allow_private=False, transport=idp.transport(), **options)


def _expected(idp: FakeIdp, **changes: Any) -> Expected:
    return Expected(**{"client_id": idp.client_id, "nonce": "nonce-1", **changes})


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


async def test_a_valid_token_passes() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    assert provider.token_endpoint == f"{idp.issuer}/protocol/openid-connect/token"
    claims = await client.verify_id_token(
        provider, idp.token(idp.claims(nonce="nonce-1")), _expected(idp)
    )
    assert claims["sub"] == "subject-1"
    assert claims["email"] == "ada@acme-sso.example.test"


async def test_discovery_must_name_the_same_issuer() -> None:
    idp = FakeIdp(discovery_issuer="https://elsewhere.example.test/realms/acme")
    with pytest.raises(OidcError, match="issuer"):
        await _client(idp).provider(idp.issuer)


async def test_plain_http_is_refused_unless_private_addresses_are_allowed() -> None:
    idp = FakeIdp(issuer="http://idp.example.test/realms/acme")
    with pytest.raises(OidcError):
        await _client(idp).provider(idp.issuer)
    provider = await OidcClient(allow_private=True, transport=idp.transport()).provider(idp.issuer)
    assert provider.issuer == idp.issuer


async def test_every_endpoint_must_be_https() -> None:
    idp = FakeIdp(endpoint_overrides={"token_endpoint": "http://idp.example.test/token"})
    with pytest.raises(OidcError):
        await _client(idp).provider(idp.issuer)


async def test_discovery_is_cached() -> None:
    calls = 0
    idp = FakeIdp()

    def counting(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return idp.handle(request)

    client = OidcClient(allow_private=False, transport=httpx.MockTransport(counting))
    await client.provider(idp.issuer)
    await client.provider(idp.issuer)
    assert calls == 1


def _refusals(idp: FakeIdp) -> dict[str, dict[str, Any]]:
    now = int(time.time())
    return {
        "another issuer": {"iss": "https://elsewhere.example.test/realms/acme"},
        "another audience": {"aud": "someone-else"},
        "expired": {"iat": now - 900, "exp": now - 600},
        "issued in the future": {"iat": now + 600, "exp": now + 900},
        "another nonce": {"nonce": "nonce-2"},
        "no nonce": {"nonce": None},
        "no subject": {"sub": None},
        "an empty subject": {"sub": ""},
        "no expiry": {"exp": None},
        "two audiences, no azp": {"aud": [idp.client_id, "other"]},
        "azp for another client": {"aud": [idp.client_id, "other"], "azp": "other"},
    }


@pytest.mark.parametrize(
    "case",
    [
        "another issuer",
        "another audience",
        "expired",
        "issued in the future",
        "another nonce",
        "no nonce",
        "no subject",
        "an empty subject",
        "no expiry",
        "two audiences, no azp",
        "azp for another client",
    ],
)
async def test_tokens_that_fail_a_check_are_refused(case: str) -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    claims = idp.claims(**{"nonce": "nonce-1", **_refusals(idp)[case]})
    with pytest.raises(OidcError):
        await client.verify_id_token(provider, idp.token(claims), _expected(idp))


async def test_two_audiences_with_our_azp_pass() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    token = idp.token(idp.claims(nonce="nonce-1", aud=[idp.client_id, "api"], azp=idp.client_id))
    assert (await client.verify_id_token(provider, token, _expected(idp)))["sub"] == "subject-1"


def _unsigned(header: dict[str, Any], claims: dict[str, Any], signature: bytes = b"") -> str:
    head = _b64(json.dumps(header).encode())
    body = _b64(json.dumps(claims).encode())
    return f"{head}.{body}.{_b64(signature)}"


async def test_alg_none_is_refused() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    token = _unsigned({"alg": "none", "kid": idp.kid}, idp.claims(nonce="nonce-1"))
    with pytest.raises(OidcError):
        await client.verify_id_token(provider, token, _expected(idp))


async def test_hs256_signed_with_the_public_key_is_refused() -> None:
    """The key-confusion attack: an HMAC token whose secret is the provider's public key."""
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    pem = idp.key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    header = {"alg": "HS256", "kid": idp.kid, "typ": "JWT"}
    claims = idp.claims(nonce="nonce-1")
    signing_input = (
        f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}".encode()
    )
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    token = f"{signing_input.decode()}.{_b64(signature)}"
    with pytest.raises(OidcError):
        await client.verify_id_token(provider, token, _expected(idp))


async def test_a_token_signed_by_another_key_is_refused() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    impostor = FakeIdp(key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
    token = impostor.token(idp.claims(nonce="nonce-1"), kid=idp.kid)
    with pytest.raises(OidcError):
        await client.verify_id_token(provider, token, _expected(idp))


async def test_an_unknown_kid_fetches_the_keys_again_once() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    await client.verify_id_token(provider, idp.token(idp.claims(nonce="nonce-1")), _expected(idp))
    assert idp.jwks_fetches == 1

    idp.rotate("key-2")
    await client.verify_id_token(provider, idp.token(idp.claims(nonce="nonce-1")), _expected(idp))
    assert idp.jwks_fetches == 2

    # Another unknown key straight after: refused without asking the provider again.
    with pytest.raises(OidcError):
        await client.verify_id_token(
            provider, idp.token(idp.claims(nonce="nonce-1"), kid="key-3"), _expected(idp)
        )
    assert idp.jwks_fetches == 2


async def test_a_malformed_token_is_refused() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    for token in ("", "not-a-jwt", "a.b.c", "a.b"):
        with pytest.raises(OidcError):
            await client.verify_id_token(provider, token, _expected(idp))


def test_entra_issuer_is_pinned_to_one_tenant() -> None:
    tenant = str(uuid.uuid4())
    assert entra_issuer(tenant) == f"https://login.microsoftonline.com/{tenant}/v2.0"
    for shared in ("common", "organizations", "consumers", "", "x/../y"):
        with pytest.raises(OidcError):
            entra_issuer(shared)


async def test_entra_tokens_must_come_from_the_tenant() -> None:
    tenant = str(uuid.uuid4())
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    expected = _expected(idp, tenant_id=tenant)
    good = idp.token(idp.claims(nonce="nonce-1", tid=tenant))
    assert (await client.verify_id_token(provider, good, expected))["tid"] == tenant
    for tid in (str(uuid.uuid4()), None):
        with pytest.raises(OidcError):
            await client.verify_id_token(
                provider, idp.token(idp.claims(nonce="nonce-1", tid=tid)), expected
            )


async def test_a_step_up_needs_a_fresh_sign_in() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    now = int(time.time())
    expected = _expected(idp, auth_after=now)
    fresh = idp.token(idp.claims(nonce="nonce-1", auth_time=now))
    assert (await client.verify_id_token(provider, fresh, expected))["auth_time"] == now
    for auth_time in (now - 600, None):
        with pytest.raises(OidcError):
            await client.verify_id_token(
                provider, idp.token(idp.claims(nonce="nonce-1", auth_time=auth_time)), expected
            )


def test_pkce_pair_uses_s256() -> None:
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128
    assert challenge == _b64(hashlib.sha256(verifier.encode()).digest())
    assert pkce_pair()[0] != verifier


async def test_the_authorization_url_and_the_code_exchange() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    verifier, challenge = pkce_pair()
    url = client.authorization_url(
        provider,
        client_id=idp.client_id,
        redirect_uri="https://app.hirevion.localhost/api/v1/auth/sso/callback",
        state="state-1",
        nonce="nonce-1",
        code_challenge=challenge,
        login_hint="ada@acme-sso.example.test",
        prompt="login",
        max_age=0,
    )
    query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
    assert query["response_type"] == "code"
    assert query["scope"].split() == ["openid", "email", "profile"]
    assert query["code_challenge_method"] == "S256"
    assert (query["prompt"], query["max_age"]) == ("login", "0")
    assert query["login_hint"] == "ada@acme-sso.example.test"

    code, state = idp.authorize(url, idp.claims())
    assert state == "state-1"
    tokens = await client.exchange_code(
        provider,
        client_id=idp.client_id,
        client_secret=idp.client_secret,
        code=code,
        redirect_uri=query["redirect_uri"],
        code_verifier=verifier,
    )
    claims = await client.verify_id_token(provider, tokens.id_token, _expected(idp))
    assert claims["nonce"] == "nonce-1"
    assert idp.token_requests[-1]["code_verifier"] == verifier


async def test_the_exchange_refuses_a_wrong_verifier_or_secret() -> None:
    idp = FakeIdp()
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    redirect = "https://app.hirevion.localhost/api/v1/auth/sso/callback"
    for secret, verifier_ok in (("fake-client-secret", False), ("wrong", True)):
        verifier, challenge = pkce_pair()
        url = client.authorization_url(
            provider,
            client_id=idp.client_id,
            redirect_uri=redirect,
            state="s",
            nonce="n",
            code_challenge=challenge,
        )
        code, _ = idp.authorize(url, idp.claims())
        with pytest.raises(OidcError):
            await client.exchange_code(
                provider,
                client_id=idp.client_id,
                client_secret=secret,
                code=code,
                redirect_uri=redirect,
                code_verifier=verifier if verifier_ok else pkce_pair()[0],
            )


async def _exchange(idp: FakeIdp, client: OidcClient, **claims: Any) -> Tokens:
    """A whole authorization at `idp`: the tokens its code buys."""
    provider = await client.provider(idp.issuer)
    redirect = "https://app.hirevion.localhost/api/v1/auth/sso/callback"
    verifier, challenge = pkce_pair()
    url = client.authorization_url(
        provider,
        client_id=idp.client_id,
        redirect_uri=redirect,
        state="s",
        nonce="n",
        code_challenge=challenge,
    )
    code, _ = idp.authorize(url, idp.claims(**claims))
    return await client.exchange_code(
        provider,
        client_id=idp.client_id,
        client_secret=idp.client_secret,
        code=code,
        redirect_uri=redirect,
        code_verifier=verifier,
    )


@pytest.mark.parametrize(
    ("methods", "basic"),
    [
        (["client_secret_basic", "client_secret_post"], False),
        (["client_secret_post"], False),
        (["client_secret_basic"], True),
        # Left out, the list means Basic alone (OIDC Discovery 3).
        (None, True),
    ],
)
async def test_the_client_proves_itself_the_way_the_provider_takes(
    methods: list[str] | None, basic: bool
) -> None:
    idp = FakeIdp(
        # Both are form-encoded inside Basic (RFC 6749 2.3.1), so these characters survive.
        client_id="hirevion:web",
        client_secret="s3cret+/=:% ok",
        announces={"token_endpoint_auth_methods_supported": methods},
    )
    assert (await _exchange(idp, _client(idp))).id_token
    assert ("client_secret" in idp.token_requests[-1]) is not basic


async def test_a_provider_that_takes_no_client_secret_is_refused_at_set_up() -> None:
    idp = FakeIdp(announces={"token_endpoint_auth_methods_supported": ["private_key_jwt"]})
    with pytest.raises(OidcError, match="client secret"):
        await _client(idp).provider(idp.issuer)


async def test_a_scope_named_after_the_role_claim_is_asked_for() -> None:
    """Okta gives the groups only to a request with its `groups` scope; a provider without that
    scope could refuse the whole request for it."""

    async def scopes(idp: FakeIdp, claim: str | None) -> list[str]:
        client = _client(idp)
        url = client.authorization_url(
            await client.provider(idp.issuer),
            client_id=idp.client_id,
            redirect_uri="https://app.hirevion.localhost/api/v1/auth/sso/callback",
            state="s",
            nonce="n",
            code_challenge="c",
            role_claim=claim,
        )
        return parse_qs(urlsplit(url).query)["scope"][0].split()

    okta = FakeIdp(announces={"scopes_supported": ["openid", "email", "profile", "groups"]})
    assert await scopes(okta, "groups") == ["openid", "email", "profile", "groups"]
    assert await scopes(okta, None) == ["openid", "email", "profile"]
    assert await scopes(okta, "email") == ["openid", "email", "profile"]
    assert await scopes(FakeIdp(), "groups") == ["openid", "email", "profile"]


async def test_userinfo_must_be_about_the_same_person() -> None:
    idp = FakeIdp(userinfo={"groups": ["hv-admins"]})
    client = _client(idp)
    provider = await client.provider(idp.issuer)
    access = (await _exchange(idp, client)).access_token
    assert access is not None
    found = await client.userinfo(provider, access, subject="subject-1")
    assert found == {"sub": "subject-1", "groups": ["hv-admins"]}
    with pytest.raises(OidcError, match="someone else"):
        await client.userinfo(provider, access, subject="subject-2")
    with pytest.raises(OidcError):
        await client.userinfo(provider, "another-token", subject="subject-1")


def test_userinfo_completes_the_id_token_and_never_overrides_it() -> None:
    token = {"sub": "s", "name": "Ada"}
    merged = with_userinfo(
        token, {"sub": "s", "name": "Eve", "email": "a@x", "email_verified": True}
    )
    assert merged == {"sub": "s", "name": "Ada", "email": "a@x", "email_verified": True}
    # "Verified" said of one address says nothing about another.
    other = with_userinfo(
        {"sub": "s", "email": "a@x"}, {"sub": "s", "email": "b@x", "email_verified": True}
    )
    assert other["email"] == "a@x" and other["email_verified"] is None
