"""Single sign-on over HTTP (D4-2 SP-19, ADR-0087): discovery, the provider's redirect back, the
session it makes, step-up through the provider, and the admin's connection and domains."""

import base64
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.auth.sso_routes import SSO_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.access.actor import Actor
from hirevion_core.db.session import Database
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.passwords import hash_password
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import (
    ConnectionInput,
    claim_domain,
    save_connection,
    verify_domain,
)
from hirevion_core.ids import uuid7
from hirevion_core.models import Role

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
ORIGIN = "https://app.hirevion.localhost"
PASSWORD = "correct horse battery staple"  # noqa: S105 (a test input)
IDENTITY = IdentitySettings(
    hibp_enabled=False,
    web_origin=ORIGIN,
    sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()),
)


@pytest.fixture
def idp() -> FakeIdp:
    return FakeIdp()


@pytest.fixture
def app(app_db: Database, valkey: Redis, idp: FakeIdp) -> FastAPI:
    app = create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
    )
    app.state.oidc = OidcClient(allow_private=False, transport=idp.transport())
    return app


@pytest.fixture
async def browser(app: FastAPI) -> AsyncIterator[Callable[[], AsyncClient]]:
    clients: list[AsyncClient] = []

    def make() -> AsyncClient:
        client = AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        )
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


async def organisation_with_sso(
    app_db: Database, make_organization: MakeOrganization, make_user, idp: FakeIdp
) -> tuple[UUID, str]:
    """Acme, with a verified domain and a connection mapping `hv-admins` to its admin role."""
    acme = await make_organization("Acme")
    actor = Actor(
        await make_user(acme, roles=["org_admin"]), acme, frozenset(permissions_for(["org_admin"]))
    )
    domain = f"sso-{uuid7().hex[-10:]}.example.test"
    async with app_db.tenant(acme) as session:
        admin_role = (await session.scalars(select(Role.id).where(Role.key == "org_admin"))).one()
        await save_connection(
            session,
            actor,
            ConnectionInput(
                provider="oidc",
                name="Acme sign-in",
                client_id=idp.client_id,
                client_secret=idp.client_secret,
                issuer=idp.issuer,
                role_claim="groups",
                role_mapping={"hv-admins": admin_role},
            ),
            settings=IDENTITY,
            oidc=OidcClient(allow_private=False, transport=idp.transport()),
        )
        claimed = await claim_domain(session, actor, domain)

        async def resolver(name: str) -> list[str]:
            return [claimed.txt_value]

        await verify_domain(session, actor, claimed.id, resolver=resolver)
    return acme, domain


async def start(client: AsyncClient, email: str, **body: str) -> str:
    answer = await client.post("/api/v1/auth/sso/start", json={"email": email, **body})
    assert answer.status_code == 200, answer.text
    assert answer.headers["cache-control"] == "no-store"
    assert SSO_COOKIE in client.cookies
    return str(answer.json()["redirect_url"])


async def come_back(client: AsyncClient, idp: FakeIdp, url: str, **claims: object) -> Response:
    code, state = idp.authorize(url, idp.claims(**claims))
    return await client.get("/api/v1/auth/sso/callback", params={"code": code, "state": state})


async def test_signing_in_through_the_provider(
    app_db: Database, browser, make_organization: MakeOrganization, make_user, idp: FakeIdp
) -> None:
    _, domain = await organisation_with_sso(app_db, make_organization, make_user, idp)
    client = browser()
    email = f"grace@{domain}"

    url = await start(client, email, next="/jobs?tab=ranking")
    assert parse_qs(urlsplit(url).query)["redirect_uri"] == [f"{ORIGIN}/api/v1/auth/sso/callback"]
    back = await come_back(client, idp, url, email=email, sub="grace", groups=["hv-admins"])
    assert back.status_code == 303
    assert back.headers["location"] == "/jobs?tab=ranking"
    assert SESSION_COOKIE in client.cookies and SSO_COOKIE not in client.cookies

    session = await client.get("/api/v1/auth/session")
    assert session.status_code == 200
    body = session.json()
    assert body["user"]["email"] == email
    assert body["roles"] == ["org_admin"]
    assert body["sign_in"] == {"password": False, "sso": True, "passkey": False, "sso_only": False}


async def test_discovery_misses_and_refusals_redirect_to_sign_in(
    app_db: Database, browser, make_organization: MakeOrganization, make_user, idp: FakeIdp
) -> None:
    _, domain = await organisation_with_sso(app_db, make_organization, make_user, idp)
    client = browser()
    missing = await client.post(
        "/api/v1/auth/sso/start", json={"email": "someone@elsewhere.example.test"}
    )
    assert (missing.status_code, missing.json()["code"]) == (404, "sso-not-configured")

    url = await start(client, f"ada@{domain}", next="/interviews")
    # Brought back in another browser (no binding cookie): refused, nothing signed in.
    other = browser()
    code, state = idp.authorize(url, idp.claims(email=f"ada@{domain}"))
    refused = await other.get("/api/v1/auth/sso/callback", params={"code": code, "state": state})
    assert refused.status_code == 303
    assert refused.headers["location"] == "/login?sso=failed&next=%2Finterviews"
    assert SESSION_COOKIE not in other.cookies

    # Cancelled at the provider, then a stale link.
    url = await start(client, f"ada@{domain}")
    _, state = idp.authorize(url, idp.claims())
    cancelled = await client.get(
        "/api/v1/auth/sso/callback", params={"state": state, "error": "access_denied"}
    )
    assert cancelled.headers["location"] == "/login?sso=cancelled"
    stale = await client.get("/api/v1/auth/sso/callback", params={"state": state, "code": "x"})
    assert stale.headers["location"] == "/login?sso=expired"


async def test_step_up_through_the_provider(
    app_db: Database, browser, make_organization: MakeOrganization, make_user, idp: FakeIdp
) -> None:
    _, domain = await organisation_with_sso(app_db, make_organization, make_user, idp)
    client = browser()
    email = f"grace@{domain}"
    url = await start(client, email)
    await come_back(client, idp, url, email=email, sub="grace", groups=["hv-admins"])

    change = {"mfa": "everyone"}
    refused = await client.put("/api/v1/organization/security", json=change, headers=csrf(client))
    assert refused.json()["code"] == "step-up-required"

    answer = await client.post(
        "/api/v1/auth/sso/step-up", json={"next": "/recruiters"}, headers=csrf(client)
    )
    assert answer.status_code == 200, answer.text
    url = answer.json()["redirect_url"]
    assert parse_qs(urlsplit(url).query)["prompt"] == ["login"]
    back = await come_back(client, idp, url, sub="grace")
    assert back.headers["location"] == "/recruiters"

    allowed = await client.put("/api/v1/organization/security", json=change, headers=csrf(client))
    assert allowed.status_code == 200, allowed.text


async def test_step_up_needs_a_linked_account(
    browser, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    email = f"user-{uuid7().hex[-8:]}@acme.example.test"
    await make_user(acme, email=email, password_hash=hash_password(PASSWORD), roles=["recruiter"])
    client = browser()
    signed_in = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert signed_in.status_code == 204
    answer = await client.post("/api/v1/auth/sso/step-up", json={}, headers=csrf(client))
    assert (answer.status_code, answer.json()["code"]) == (409, "sso-not-linked")
    assert (await client.get("/api/v1/auth/session")).json()["sign_in"] == {
        "password": True,
        "sso": False,
        "passkey": False,
        "sso_only": False,
    }


async def password_admin(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> tuple[AsyncClient, UUID]:
    """An organisation admin signed in with a password, stepped up (two-step sign-in is off)."""
    acme = await make_organization("Acme")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO organization_settings (organization_id, security) "
                'VALUES (:org, \'{"mfa": "optional"}\'::jsonb)'
            ),
            {"org": acme},
        )
    email = f"admin-{uuid7().hex[-8:]}@acme.example.test"
    await make_user(acme, email=email, password_hash=hash_password(PASSWORD), roles=["org_admin"])
    client = browser()
    assert (
        await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    ).status_code == 204
    stepped = await client.post(
        "/api/v1/auth/step-up", json={"password": PASSWORD}, headers=csrf(client)
    )
    assert stepped.status_code == 204
    return client, acme


async def test_the_admin_sets_up_the_connection_and_a_domain(
    app: FastAPI,
    browser,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user,
    idp: FakeIdp,
) -> None:
    client, _ = await password_admin(browser, admin_engine, make_organization, make_user)
    empty = (await client.get("/api/v1/organization/sso")).json()
    assert empty["connection"] is None and empty["domains"] == []
    assert empty["callback_url"] == f"{ORIGIN}/api/v1/auth/sso/callback"

    connection = {
        "provider": "oidc",
        "name": "Acme sign-in",
        "issuer": idp.issuer,
        "client_id": idp.client_id,
        "client_secret": idp.client_secret,
    }
    saved = await client.put(
        "/api/v1/organization/sso/connection", json=connection, headers=csrf(client)
    )
    assert saved.status_code == 200, saved.text
    assert idp.client_secret not in saved.text
    assert saved.json()["issuer"] == idp.issuer

    unusable = await client.put(
        "/api/v1/organization/sso/connection",
        json={**connection, "issuer": "http://idp.example.test/realms/acme"},
        headers=csrf(client),
    )
    assert (unusable.status_code, unusable.json()["code"]) == (422, "sso-provider-unusable")

    domain = f"sso-{uuid7().hex[-10:]}.example.test"
    claimed = await client.post(
        "/api/v1/organization/sso/domains", json={"domain": domain}, headers=csrf(client)
    )
    assert claimed.status_code == 201
    record = claimed.json()
    assert record["txt_name"] == f"_hirevion.{domain}"

    async def nothing(name: str) -> list[str]:
        return []

    async def published(name: str) -> list[str]:
        return [record["txt_value"]] if name == record["txt_name"] else []

    app.state.txt_resolver = nothing
    verify = f"/api/v1/organization/sso/domains/{record['id']}/verify"
    pending = await client.post(verify, headers=csrf(client))
    assert (pending.status_code, pending.json()["code"]) == (409, "domain-unverified")
    app.state.txt_resolver = published
    verified = await client.post(verify, headers=csrf(client))
    assert verified.status_code == 200 and verified.json()["verified_at"] is not None

    listed = (await client.get("/api/v1/organization/sso")).json()
    assert listed["connection"]["client_id"] == idp.client_id
    assert [d["domain"] for d in listed["domains"]] == [domain]

    removed = await client.delete(
        f"/api/v1/organization/sso/domains/{record['id']}", headers=csrf(client)
    )
    assert removed.status_code == 204
    deleted = await client.delete("/api/v1/organization/sso/connection", headers=csrf(client))
    assert deleted.status_code == 204
    assert (await client.get("/api/v1/organization/sso")).json()["connection"] is None
