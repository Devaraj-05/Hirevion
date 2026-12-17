"""A SAML 2.0 connection (D4-3, ADR-0100): saved from the provider's metadata or its fields, its
certificates checked, the sign-in URL https, and a switch of provider unlinking the old one's
accounts."""

import base64
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Invalid
from hirevion_core.db.session import Database
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.fake_saml_idp import FakeSamlIdp, key_and_certificate
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.saml import normalise_certificate
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import (
    ConnectionInput,
    connection_view,
    get_connection,
    save_connection,
)
from hirevion_core.models import SsoIdentity

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))
LOCAL = IdentitySettings(
    sso_key=SETTINGS.sso_key, sso_allow_private=True, web_origin="https://app.example.test"
)
OIDC = OidcClient(allow_private=False, transport=FakeIdp().transport())


def admin(organization_id: UUID, user_id: UUID) -> Actor:
    return Actor(user_id, organization_id, frozenset(permissions_for(["org_admin"])))


def saml_input(**changes: object) -> ConnectionInput:
    values: dict[str, object] = {
        "provider": "saml",
        "name": "Acme SAML",
        "client_id": None,
        "client_secret": None,
        **changes,
    }
    return ConnectionInput(**values)  # type: ignore[arg-type]


async def test_a_saml_connection_is_saved_from_the_providers_metadata(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp()
    async with app_db.tenant(acme) as session:
        view = await save_connection(
            session,
            actor,
            saml_input(metadata_xml=idp.metadata(), email_attribute="mail", role_claim="groups"),
            settings=SETTINGS,
            oidc=OIDC,
        )
    assert (view.protocol, view.provider, view.issuer) == ("saml", "saml", idp.entity_id)
    assert view.sso_url == idp.sso_url and view.client_id is None
    assert view.email_attribute == "mail" and view.role_claim == "groups"
    [certificate] = view.certificates
    assert len(certificate.fingerprint) == 64 and certificate.not_after > datetime.now(UTC)
    async with app_db.tenant(acme) as session:
        row = await get_connection(session)
        assert row is not None and row.client_secret is None
        assert row.certificates == [normalise_certificate(idp.certificate)]


async def test_a_saml_connection_can_be_given_field_by_field(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp()
    _key, next_certificate = key_and_certificate("next")
    async with app_db.tenant(acme) as session:
        view = await save_connection(
            session,
            actor,
            saml_input(
                issuer=idp.entity_id,
                sso_url=idp.sso_url,
                certificates=[idp.certificate, next_certificate],
            ),
            settings=SETTINGS,
            oidc=OIDC,
        )
    assert len(view.certificates) == 2


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"sso_url": "http://idp.example.test/sso"}, "invalid-sso-url"),
        ({"sso_url": "javascript:alert(1)"}, "invalid-sso-url"),
        ({"certificates": ["not a certificate"]}, "invalid-certificate"),
        ({"certificates": []}, "invalid-certificate"),
        ({"issuer": ""}, "invalid-issuer"),
        ({"metadata_xml": "<broken"}, "invalid-metadata"),
    ],
)
async def test_an_unusable_saml_connection_is_refused(
    app_db: Database,
    make_organization: MakeOrganization,
    make_user,
    changes: dict[str, object],
    code: str,
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp()
    fields: dict[str, object] = {
        "issuer": idp.entity_id,
        "sso_url": idp.sso_url,
        "certificates": [idp.certificate],
        **changes,
    }
    if "metadata_xml" in changes:
        fields = {"metadata_xml": changes["metadata_xml"]}
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid) as refusal:
            await save_connection(
                session, actor, saml_input(**fields), settings=SETTINGS, oidc=OIDC
            )
    assert refusal.value.code == code


async def test_an_expired_certificate_is_refused(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp()
    _key, old = key_and_certificate(
        "old", valid_from=datetime.now(UTC) - timedelta(days=400), days=30
    )
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid) as refusal:
            await save_connection(
                session,
                actor,
                saml_input(issuer=idp.entity_id, sso_url=idp.sso_url, certificates=[old]),
                settings=SETTINGS,
                oidc=OIDC,
            )
    assert refusal.value.code == "invalid-certificate" and "expired" in refusal.value.title


async def test_the_local_keycloak_may_be_plain_http(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp(sso_url="http://localhost:8180/realms/dev/protocol/saml")
    async with app_db.tenant(acme) as session:
        view = await save_connection(
            session, actor, saml_input(metadata_xml=idp.metadata()), settings=LOCAL, oidc=OIDC
        )
    assert view.sso_url.startswith("http://")


async def test_a_new_provider_unlinks_the_old_ones_accounts(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    user = await make_user(acme, roles=["org_admin"])
    actor = admin(acme, user)
    oidc_idp = FakeIdp()
    oidc = OidcClient(allow_private=False, transport=oidc_idp.transport())
    async with app_db.tenant(acme) as session:
        first = await save_connection(
            session,
            actor,
            ConnectionInput(
                provider="oidc",
                name="Acme sign-in",
                client_id=oidc_idp.client_id,
                client_secret=oidc_idp.client_secret,
                issuer=oidc_idp.issuer,
            ),
            settings=SETTINGS,
            oidc=oidc,
        )
        session.add(
            SsoIdentity(
                organization_id=acme, connection_id=first.id, user_id=user, subject="oidc-sub"
            )
        )
    idp = FakeSamlIdp()
    async with app_db.tenant(acme) as session:
        switched = await save_connection(
            session, actor, saml_input(metadata_xml=idp.metadata()), settings=SETTINGS, oidc=oidc
        )
        linked = await session.scalar(select(func.count()).select_from(SsoIdentity))
        row = await get_connection(session)
        assert row is not None
        assert (row.client_id, row.client_secret) == (None, None)
    assert switched.id == first.id and switched.protocol == "saml" and linked == 0

    # Back to OIDC needs a client secret again, as there is none stored.
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid) as refusal:
            await save_connection(
                session,
                actor,
                ConnectionInput(
                    provider="oidc",
                    name="Acme sign-in",
                    client_id=oidc_idp.client_id,
                    client_secret=None,
                    issuer=oidc_idp.issuer,
                ),
                settings=SETTINGS,
                oidc=oidc,
            )
    assert refusal.value.code == "invalid-client-secret"


async def test_the_view_never_shows_a_certificate_whole(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeSamlIdp()
    async with app_db.tenant(acme) as session:
        await save_connection(
            session, actor, saml_input(metadata_xml=idp.metadata()), settings=SETTINGS, oidc=OIDC
        )
        row = await get_connection(session)
        assert row is not None
        view = connection_view(row)
    assert "BEGIN CERTIFICATE" not in repr(view)
