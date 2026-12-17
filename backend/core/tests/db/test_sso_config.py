"""An organisation's single sign-on set-up (D4-2, ADR-0087): the connection, its sealed secret,
the role mapping's escalation guard, and domains verified by DNS."""

import base64
import os
import uuid
from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, Refused, Unavailable
from hirevion_core.db.session import Database
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.oidc import OidcClient, entra_issuer
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import (
    ConnectionInput,
    claim_domain,
    delete_connection,
    get_connection,
    open_client_secret,
    save_connection,
    verify_domain,
)
from hirevion_core.models import Role

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))


def admin(organization_id: UUID, user_id: UUID, roles: tuple[str, ...] = ("org_admin",)) -> Actor:
    return Actor(user_id, organization_id, frozenset(permissions_for(roles)))


def oidc_input(idp: FakeIdp, **changes: object) -> ConnectionInput:
    values: dict[str, object] = {
        "provider": "oidc",
        "name": "Acme sign-in",
        "client_id": idp.client_id,
        "client_secret": idp.client_secret,
        "issuer": idp.issuer,
        **changes,
    }
    return ConnectionInput(**values)  # type: ignore[arg-type]


async def role_id(db: Database, organization_id: UUID, key: str) -> UUID:
    async with db.tenant(organization_id) as session:
        return (await session.scalars(select(Role.id).where(Role.key == key))).one()


async def actions(engine: AsyncEngine, organization_id: UUID) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT action FROM audit_logs WHERE organization_id = :org ORDER BY seq"),
            {"org": organization_id},
        )
        return [row.action for row in rows]


async def test_the_connection_is_saved_with_its_secret_sealed(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeIdp()
    oidc = OidcClient(allow_private=False, transport=idp.transport())
    recruiter = await role_id(app_db, acme, "recruiter")

    async with app_db.tenant(acme) as session:
        view = await save_connection(
            session,
            actor,
            oidc_input(idp, role_claim="groups", role_mapping={"hirevion-recruiters": recruiter}),
            settings=SETTINGS,
            oidc=oidc,
        )
    assert (view.issuer, view.role_mapping) == (idp.issuer, {"hirevion-recruiters": recruiter})

    async with app_db.tenant(acme) as session:
        row = await get_connection(session)
        assert row is not None
        assert idp.client_secret.encode() not in row.client_secret
        assert open_client_secret(SETTINGS, row.id, row.client_secret) == idp.client_secret
        # A later save without a secret keeps the stored one.
        await save_connection(
            session,
            actor,
            oidc_input(idp, client_secret=None, enabled=False),
            settings=SETTINGS,
            oidc=oidc,
        )
    async with app_db.tenant(acme) as session:
        row = await get_connection(session)
        assert row is not None and row.enabled is False
        assert open_client_secret(SETTINGS, row.id, row.client_secret) == idp.client_secret

    assert (await actions(admin_engine, acme)).count("sso.connection.saved") == 2


async def test_without_the_key_nothing_is_saved(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeIdp()
    async with app_db.tenant(acme) as session:
        with pytest.raises(Unavailable) as refused:
            await save_connection(
                session,
                actor,
                oidc_input(idp),
                settings=IdentitySettings(),
                oidc=OidcClient(allow_private=False, transport=idp.transport()),
            )
    assert refused.value.code == "sso-key-missing"
    async with app_db.tenant(acme) as session:
        assert await get_connection(session) is None  # nothing was saved


async def test_a_mapping_cant_grant_more_than_the_admin_holds(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    idp = FakeIdp()
    oidc = OidcClient(allow_private=False, transport=idp.transport())
    org_admin = await role_id(app_db, acme, "org_admin")
    # An actor with the security permission but not every admin permission.
    narrow = Actor(
        await make_user(acme),
        acme,
        frozenset([*permissions_for(["recruiter"]), "admin.security.manage"]),
    )
    async with app_db.tenant(acme) as session:
        with pytest.raises(Refused):
            await save_connection(
                session,
                narrow,
                oidc_input(idp, role_claim="groups", role_mapping={"admins": org_admin}),
                settings=SETTINGS,
                oidc=oidc,
            )
        with pytest.raises(Refused):
            await save_connection(
                session,
                narrow,
                oidc_input(idp, default_role_id=org_admin),
                settings=SETTINGS,
                oidc=oidc,
            )


async def test_roles_must_be_this_organisations(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    globex = await make_organization("Globex")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    idp = FakeIdp()
    theirs = await role_id(app_db, globex, "recruiter")
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid):
            await save_connection(
                session,
                actor,
                oidc_input(idp, role_claim="groups", role_mapping={"x": theirs}),
                settings=SETTINGS,
                oidc=OidcClient(allow_private=False, transport=idp.transport()),
            )
        with pytest.raises(Invalid):
            await save_connection(
                session,
                actor,
                oidc_input(idp, role_mapping={"x": await role_id(app_db, acme, "recruiter")}),
                settings=SETTINGS,
                oidc=OidcClient(allow_private=False, transport=idp.transport()),
            )


async def test_entra_is_pinned_to_one_tenant_and_the_provider_is_read(
    app_db: Database, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    actor = admin(acme, await make_user(acme, roles=["org_admin"]))
    tenant = str(uuid.uuid4())
    idp = FakeIdp(issuer=entra_issuer(tenant))
    oidc = OidcClient(allow_private=False, transport=idp.transport())
    entra = {"provider": "entra", "issuer": None}
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid):
            await save_connection(
                session,
                actor,
                oidc_input(idp, **entra, tenant_id="common"),
                settings=SETTINGS,
                oidc=oidc,
            )
        view = await save_connection(
            session,
            actor,
            oidc_input(idp, **entra, tenant_id=tenant.upper()),
            settings=SETTINGS,
            oidc=oidc,
        )
    assert (view.issuer, view.tenant_id) == (idp.issuer, tenant)

    lying = FakeIdp(discovery_issuer="https://elsewhere.example.test")
    async with app_db.tenant(acme) as session:
        with pytest.raises(Invalid) as refused:
            await save_connection(
                session,
                actor,
                oidc_input(lying),
                settings=SETTINGS,
                oidc=OidcClient(allow_private=False, transport=lying.transport()),
            )
    assert refused.value.code == "sso-provider-unusable"


def txt(records: dict[str, list[str]]) -> Callable[[str], Awaitable[list[str]]]:
    async def resolve(name: str) -> list[str]:
        return records.get(name, [])

    return resolve


async def sso_for(db: Database, domain: str) -> list[tuple[UUID, UUID]]:
    """Home-realm discovery as the app sees it: no tenant, only the definer function."""
    async with db.unscoped() as session:
        rows = await session.execute(
            text("SELECT * FROM auth_sso_for_domain(:domain)"), {"domain": domain}
        )
        return [(row.organization_id, row.connection_id) for row in rows]


async def test_a_domain_is_verified_by_its_txt_record_and_by_one_organisation(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    globex = await make_organization("Globex")
    acme_admin = admin(acme, await make_user(acme, roles=["org_admin"]))
    globex_admin = admin(globex, await make_user(globex, roles=["org_admin"]))
    domain = f"sso-{uuid.uuid4().hex[:8]}.example.test"

    async with app_db.tenant(acme) as session:
        claimed = await claim_domain(session, acme_admin, f"  {domain.upper()}. ")
        with pytest.raises(Conflict):
            await claim_domain(session, acme_admin, domain)
        with pytest.raises(Invalid):
            await claim_domain(session, acme_admin, "not a domain")
    assert claimed.domain == domain
    assert claimed.txt_name == f"_hirevion.{domain}"
    assert claimed.txt_value.startswith("hirevion-verification=")

    async with app_db.tenant(globex) as session:
        theirs = await claim_domain(session, globex_admin, domain)

    async with app_db.tenant(acme) as session:
        with pytest.raises(Conflict) as missing:
            await verify_domain(
                session, acme_admin, claimed.id, resolver=txt({claimed.txt_name: ["other"]})
            )
        assert missing.value.code == "domain-unverified"
        verified = await verify_domain(
            session,
            acme_admin,
            claimed.id,
            resolver=txt({claimed.txt_name: ["v=spf1 -all", f" {claimed.txt_value} "]}),
        )
    assert verified.verified_at is not None

    async with app_db.tenant(globex) as session:
        with pytest.raises(Conflict) as taken:
            await verify_domain(
                session,
                globex_admin,
                theirs.id,
                resolver=txt({theirs.txt_name: [theirs.txt_value]}),
            )
    assert taken.value.code == "domain-taken"
    assert "sso.domain.verified" in await actions(admin_engine, acme)

    # Discovery finds the organisation only once it has an enabled connection too.
    assert await sso_for(app_db, domain) == []
    idp = FakeIdp()
    oidc = OidcClient(allow_private=False, transport=idp.transport())
    async with app_db.tenant(acme) as session:
        connection = await save_connection(
            session, acme_admin, oidc_input(idp), settings=SETTINGS, oidc=oidc
        )
    assert await sso_for(app_db, domain.upper()) == [(acme, connection.id)]
    async with app_db.tenant(acme) as session:
        await save_connection(
            session,
            acme_admin,
            oidc_input(idp, enabled=False, client_secret=None),
            settings=SETTINGS,
            oidc=oidc,
        )
    assert await sso_for(app_db, domain) == []

    async with app_db.tenant(acme) as session:
        await delete_connection(session, acme_admin)
        assert await get_connection(session) is None
    assert "sso.connection.deleted" in await actions(admin_engine, acme)
