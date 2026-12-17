"""SAML 2.0 single sign-on over HTTP (D4-3 SP-19, ADR-0100): the provider's cross-site POST to
the ACS, the same-site finish that checks the browser, our metadata, and an admin's SAML
connection."""

import base64
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from lxml import etree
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
from hirevion_core.identity.fake_saml_idp import MD, FakeSamlIdp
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
IDP_ORIGIN = "https://idp.example.test"
PASSWORD = "correct horse battery staple"  # noqa: S105 (a test input)
IDENTITY = IdentitySettings(
    hibp_enabled=False,
    web_origin=ORIGIN,
    sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()),
)
ACS = f"{ORIGIN}/api/v1/auth/sso/saml/acs"


@pytest.fixture
def idp() -> FakeSamlIdp:
    return FakeSamlIdp()


@pytest.fixture
def app(app_db: Database, valkey: Redis) -> FastAPI:
    app = create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
    )
    app.state.oidc = OidcClient(allow_private=False, transport=FakeIdp().transport())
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


async def organisation_with_saml(
    app_db: Database, make_organization: MakeOrganization, make_user, idp: FakeSamlIdp
) -> tuple[UUID, str]:
    acme = await make_organization("Acme")
    actor = Actor(
        await make_user(acme, roles=["org_admin"]), acme, frozenset(permissions_for(["org_admin"]))
    )
    domain = f"saml-{uuid7().hex[-10:]}.example.test"
    async with app_db.tenant(acme) as session:
        admin_role = (await session.scalars(select(Role.id).where(Role.key == "org_admin"))).one()
        await save_connection(
            session,
            actor,
            ConnectionInput(
                provider="saml",
                name="Acme SAML",
                client_id=None,
                client_secret=None,
                metadata_xml=idp.metadata(),
                role_claim="groups",
                role_mapping={"hv-admins": admin_role},
            ),
            settings=IDENTITY,
            oidc=OidcClient(allow_private=False, transport=FakeIdp().transport()),
        )
        claimed = await claim_domain(session, actor, domain)

        async def resolver(name: str) -> list[str]:
            return [claimed.txt_value]

        await verify_domain(session, actor, claimed.id, resolver=resolver)
    return acme, domain


async def post_to_acs(client: AsyncClient, form: dict[str, str]) -> Response:
    """What the provider's page does: a cross-site form POST, which brings no Lax cookie."""
    return await client.post(
        "/api/v1/auth/sso/saml/acs",
        data=form,
        headers={"Origin": IDP_ORIGIN},
    )


async def test_signing_in_through_a_saml_provider(
    app_db: Database,
    browser,
    make_organization: MakeOrganization,
    make_user,
    idp: FakeSamlIdp,
) -> None:
    _, domain = await organisation_with_saml(app_db, make_organization, make_user, idp)
    client = browser()
    started = await client.post(
        "/api/v1/auth/sso/start", json={"email": f"ada@{domain}", "next": "/jobs"}
    )
    assert started.status_code == 200, started.text
    request = idp.read(started.json()["redirect_url"])
    assert request.acs_url == ACS
    answer = idp.post(
        request,
        audience=IDENTITY.saml_entity_id,
        name_id=f"ada@{domain}",
        attributes={"groups": ["hv-admins"], "displayName": ["Ada Lovelace"]},
    )

    acs = await post_to_acs(client, {"SAMLResponse": answer, "RelayState": request.relay_state})
    assert acs.status_code == 303, acs.text
    finish_url = acs.headers["location"]
    assert finish_url.startswith("/api/v1/auth/sso/saml/finish?")
    assert SESSION_COOKIE not in acs.headers.get("set-cookie", "")

    finished = await client.get(finish_url)
    assert (finished.status_code, finished.headers["location"]) == (303, "/jobs")
    assert SESSION_COOKIE in client.cookies and SSO_COOKIE not in client.cookies
    session = await client.get("/api/v1/auth/session")
    assert session.status_code == 200
    assert session.json()["sign_in"] == {
        "password": False,
        "sso": True,
        "passkey": False,
        "sso_only": False,
    }


async def test_the_acs_parks_only_answers_to_a_sign_in_under_way(
    app_db: Database,
    browser,
    make_organization: MakeOrganization,
    make_user,
    idp: FakeSamlIdp,
) -> None:
    await organisation_with_saml(app_db, make_organization, make_user, idp)
    client = browser()
    unknown = await post_to_acs(client, {"SAMLResponse": "PHg+", "RelayState": "made-up"})
    assert (unknown.status_code, unknown.headers["location"]) == (303, "/login?sso=expired")
    empty = await post_to_acs(client, {})
    assert (empty.status_code, empty.headers["location"]) == (303, "/login?sso=expired")


async def test_finishing_in_another_browser_is_refused(
    app_db: Database,
    browser,
    make_organization: MakeOrganization,
    make_user,
    idp: FakeSamlIdp,
) -> None:
    _, domain = await organisation_with_saml(app_db, make_organization, make_user, idp)
    victim, attacker = browser(), browser()
    started = await attacker.post("/api/v1/auth/sso/start", json={"email": f"eve@{domain}"})
    request = idp.read(started.json()["redirect_url"])
    answer = idp.post(request, audience=IDENTITY.saml_entity_id, name_id=f"eve@{domain}")
    acs = await post_to_acs(victim, {"SAMLResponse": answer, "RelayState": request.relay_state})
    # The attacker's answer, finished in the victim's browser (login CSRF): no binding cookie.
    finished = await victim.get(acs.headers["location"])
    assert (finished.status_code, finished.headers["location"]) == (303, "/login?sso=failed")
    assert SESSION_COOKIE not in victim.cookies


async def test_our_metadata_is_public(browser) -> None:
    response = await browser().get("/api/v1/auth/sso/saml/metadata")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/samlmetadata+xml")
    root = etree.fromstring(response.content)
    assert root.get("entityID") == IDENTITY.saml_entity_id
    locations = [
        service.get("Location") for service in root.iter(f"{{{MD}}}AssertionConsumerService")
    ]
    assert locations == [ACS]


async def password_admin(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> AsyncClient:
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
    return client


async def test_the_admin_sets_up_a_saml_connection(
    browser,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user,
    idp: FakeSamlIdp,
) -> None:
    client = await password_admin(browser, admin_engine, make_organization, make_user)
    before = (await client.get("/api/v1/organization/sso")).json()
    assert before["saml"] == {
        "entity_id": IDENTITY.saml_entity_id,
        "acs_urls": [ACS],
        "metadata_url": f"{ORIGIN}/api/v1/auth/sso/saml/metadata",
    }
    saved = await client.put(
        "/api/v1/organization/sso/connection",
        json={
            "provider": "saml",
            "name": "Acme SAML",
            "metadata_xml": idp.metadata(),
            "email_attribute": "mail",
            "role_claim": "groups",
        },
        headers=csrf(client),
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert (body["protocol"], body["issuer"], body["sso_url"]) == (
        "saml",
        idp.entity_id,
        idp.sso_url,
    )
    assert body["client_id"] is None and body["email_attribute"] == "mail"
    assert len(body["certificates"]) == 1 and len(body["certificates"][0]["fingerprint"]) == 64
    assert "BEGIN CERTIFICATE" not in saved.text

    broken = await client.put(
        "/api/v1/organization/sso/connection",
        json={"provider": "saml", "name": "Acme SAML", "metadata_xml": "<nope"},
        headers=csrf(client),
    )
    assert (broken.status_code, broken.json()["code"]) == (422, "invalid-metadata")
    fields = await client.put(
        "/api/v1/organization/sso/connection",
        json={
            "provider": "saml",
            "name": "Acme SAML",
            "issuer": idp.entity_id,
            "sso_url": idp.sso_url,
            "certificates": [idp.certificate],
        },
        headers=csrf(client),
    )
    assert fields.status_code == 200, fields.text
    no_client = await client.put(
        "/api/v1/organization/sso/connection",
        json={"provider": "oidc", "name": "Acme sign-in", "issuer": "https://x.example.test"},
        headers=csrf(client),
    )
    assert no_client.status_code == 422
