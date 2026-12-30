"""Bootstrapping identity: the first super admin, and the development seed (SP-02 spec)."""

import base64
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core import api_keys
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.bootstrap import (
    SEED_SSO_DOMAIN,
    AccountExists,
    ProductionRefused,
    create_super_admin,
    seed_emails,
    seed_identity,
    seed_mfa_emails,
    seed_scim_token,
    seed_sso,
    seed_totp_code,
)
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.fake_saml_idp import FakeSamlIdp
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.passwords import PasswordPolicy
from hirevion_core.identity.service import AuthService, LoginOk, MfaChallenge
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import get_connection, list_domains, open_client_secret
from hirevion_core.identity.tokens import lookup_token
from hirevion_core.ids import uuid7
from hirevion_core.models import Role, User, UserRole

pytestmark = pytest.mark.db

SETTINGS = IdentitySettings(
    web_origin="https://app.hirevion.localhost",
    mfa_key=SecretStr(base64.b64encode(b"seed test key, 32 bytes long....").decode()),
    sso_key=SecretStr(base64.b64encode(b"sso seed key, 32 bytes long.....").decode()),
)
SEED_PASSWORD = "seed-password-for-local-dev"  # noqa: S105 (a test input)


class NoBreaches:
    async def is_breached(self, password: str) -> bool:
        return False


async def test_a_super_admin_is_invited_with_a_set_password_link(app_db: Database) -> None:
    address = f"super-{uuid7().hex[-8:]}@hirevion.example.test"
    link = await create_super_admin(app_db, email=address, name="Sam Platform", settings=SETTINGS)
    assert link.startswith("https://app.hirevion.localhost/set-password/")

    found = await lookup_token(
        app_db, link.rsplit("/", 1)[1], "set_password", now=datetime.now(UTC)
    )
    assert found is not None and found.organization_id == PLATFORM_ORGANIZATION_ID
    async with app_db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        user = await session.get_one(User, found.user_id)
        keys = (
            await session.scalars(
                select(Role.key)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
            )
        ).all()
    assert (user.status, user.password_hash, list(keys)) == ("invited", None, ["super_admin"])


async def test_an_existing_email_is_refused(app_db: Database) -> None:
    address = f"super-{uuid7().hex[-8:]}@hirevion.example.test"
    await create_super_admin(app_db, email=address, name="Sam", settings=SETTINGS)
    with pytest.raises(AccountExists):
        await create_super_admin(app_db, email=address.upper(), name="Sam", settings=SETTINGS)


async def test_seeding_is_idempotent_and_every_seeded_user_can_sign_in(
    app_db: Database, admin_engine: AsyncEngine, valkey: Redis
) -> None:
    admin = Database(admin_engine)
    first = await seed_identity(
        admin, app_db, password=SEED_PASSWORD, environment="development", settings=SETTINGS
    )
    again = await seed_identity(
        admin, app_db, password=SEED_PASSWORD, environment="development", settings=SETTINGS
    )
    assert again.organization_id == first.organization_id
    assert again.created == []

    async with admin_engine.connect() as conn:
        name = await conn.scalar(
            text("SELECT name FROM organizations WHERE id = :id"), {"id": first.organization_id}
        )
    assert name == "Acme Talent (dev)"

    auth = AuthService(app_db, valkey, policy=PasswordPolicy(NoBreaches()), settings=SETTINGS)
    for address in seed_emails():
        result = await auth.login(address, SEED_PASSWORD, ip=None, user_agent=None)
        if address.startswith(("org-admin@", "super@")):
            # Seeded admins have two-step sign-in, with codes derived from the seed password.
            assert isinstance(result, MfaChallenge) and not result.enrolment, address
            result = await auth.login_mfa(
                result.token,
                code=seed_totp_code(SEED_PASSWORD, address, datetime.now(UTC)),
                recovery_code=None,
                ip=None,
                user_agent=None,
            )
        assert isinstance(result, LoginOk), address


async def test_a_second_organisation_for_whoever_tests_the_wall_between_two(
    app_db: Database, admin_engine: AsyncEngine, valkey: Redis
) -> None:
    admin = Database(admin_engine)
    first = await seed_identity(
        admin, app_db, password=SEED_PASSWORD, environment="development", settings=SETTINGS
    )
    second = await seed_identity(
        admin,
        app_db,
        password=SEED_PASSWORD,
        environment="development",
        settings=SETTINGS,
        second=True,
    )
    assert second.organization_id != first.organization_id
    addresses = seed_emails(second=True)
    assert len(addresses) == 4 and not set(addresses) & set(seed_emails())

    auth = AuthService(app_db, valkey, policy=PasswordPolicy(NoBreaches()), settings=SETTINGS)
    for address in addresses:
        result = await auth.login(address, SEED_PASSWORD, ip=None, user_agent=None)
        if address.startswith("org-admin@"):
            assert address in seed_mfa_emails()
            assert isinstance(result, MfaChallenge) and not result.enrolment, address
        else:
            assert isinstance(result, LoginOk), address
    async with admin_engine.connect() as conn:
        members = await conn.scalar(
            text("SELECT count(*) FROM team_members WHERE organization_id = :org"),
            {"org": second.organization_id},
        )
    assert members == 1


async def test_seeding_never_runs_in_production(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    with pytest.raises(ProductionRefused):
        await seed_identity(
            Database(admin_engine), app_db, password=SEED_PASSWORD, environment="production"
        )


async def test_seeding_adds_a_department_and_a_team_with_the_recruiter_once(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    admin = Database(admin_engine)
    seeded = await seed_identity(admin, app_db, password=SEED_PASSWORD, environment="development")
    await seed_identity(admin, app_db, password=SEED_PASSWORD, environment="development")

    async with admin_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT d.name AS department, t.name AS team, "
                    "array_agg(u.email ORDER BY u.email) AS members "
                    "FROM teams t JOIN departments d ON d.id = t.department_id "
                    "JOIN team_members m ON m.team_id = t.id JOIN users u ON u.id = m.user_id "
                    "WHERE t.organization_id = :org GROUP BY d.name, t.name"
                ),
                {"org": seeded.organization_id},
            )
        ).all()
    assert [(r.department, r.team, r.members) for r in rows] == [
        ("Engineering", "Platform hiring", ["recruiter@acme.example.test"])
    ]


async def test_the_local_sso_seed_connects_the_seeded_organisation_to_the_provider(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    admin = Database(admin_engine)
    seeded = await seed_identity(admin, app_db, password=SEED_PASSWORD, environment="development")
    idp = FakeIdp()
    oidc = OidcClient(allow_private=True, transport=idp.transport())
    arguments = {
        "environment": "development",
        "settings": SETTINGS,
        "oidc": oidc,
        "issuer": idp.issuer,
        "client_id": idp.client_id,
        "client_secret": idp.client_secret,
    }
    first = await seed_sso(admin, app_db, **arguments)  # type: ignore[arg-type]
    again = await seed_sso(admin, app_db, **arguments)  # type: ignore[arg-type]

    assert first == again
    async with app_db.tenant(seeded.organization_id) as session:
        connection = await get_connection(session)
        domains = await list_domains(session)
        roles = {key: id_ for key, id_ in (await session.execute(select(Role.key, Role.id))).all()}
    assert connection is not None and connection.id == first
    assert (connection.provider, connection.issuer, connection.client_id) == (
        "oidc",
        idp.issuer,
        idp.client_id,
    )
    assert open_client_secret(SETTINGS, connection.id, connection.client_secret) == (
        idp.client_secret
    )
    assert connection.role_claim == "groups"
    assert connection.role_mapping == {"hirevion-admins": str(roles["org_admin"])}
    assert connection.default_role_id == roles["recruiter"]
    assert [(d.domain, d.verified_at is not None) for d in domains] == [(SEED_SSO_DOMAIN, True)]


async def test_the_local_sso_seed_can_connect_saml_instead(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    admin = Database(admin_engine)
    seeded = await seed_identity(admin, app_db, password=SEED_PASSWORD, environment="development")
    idp = FakeSamlIdp(
        entity_id="http://127.0.0.1:8180/realms/hirevion-dev",
        sso_url="http://127.0.0.1:8180/realms/hirevion-dev/protocol/saml",
    )
    local = SETTINGS.model_copy(update={"sso_allow_private": True})
    connection_id = await seed_sso(
        admin,
        app_db,
        environment="development",
        settings=local,
        oidc=OidcClient(allow_private=True, transport=FakeIdp().transport()),
        metadata_xml=idp.metadata(),
    )
    async with app_db.tenant(seeded.organization_id) as session:
        connection = await get_connection(session)
        roles = {key: id_ for key, id_ in (await session.execute(select(Role.key, Role.id))).all()}
    assert connection is not None and connection.id == connection_id
    assert (connection.protocol, connection.issuer, connection.sso_url) == (
        "saml",
        idp.entity_id,
        idp.sso_url,
    )
    assert connection.role_mapping == {"hirevion-admins": str(roles["org_admin"])}
    assert connection.default_role_id == roles["recruiter"]


async def test_the_local_sso_seed_never_runs_in_production(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    idp = FakeIdp()
    with pytest.raises(ProductionRefused):
        await seed_sso(
            Database(admin_engine),
            app_db,
            environment="production",
            settings=SETTINGS,
            oidc=OidcClient(allow_private=True, transport=idp.transport()),
            issuer=idp.issuer,
            client_id=idp.client_id,
            client_secret=idp.client_secret,
        )


async def test_the_local_scim_token_is_issued_for_the_seeded_organisation(
    app_db: Database, admin_engine: AsyncEngine
) -> None:
    admin = Database(admin_engine)
    seeded = await seed_identity(admin, app_db, password=SEED_PASSWORD, environment="development")
    first = await seed_scim_token(admin, app_db, environment="development")
    second = await seed_scim_token(admin, app_db, environment="development")
    async with app_db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        assert await api_keys.authenticate(session, first) is None
        principal = await api_keys.authenticate(session, second)
    assert principal is not None
    assert (principal.organization_id, principal.scopes) == (
        seeded.organization_id,
        frozenset({"scim"}),
    )
    with pytest.raises(ProductionRefused):
        await seed_scim_token(admin, app_db, environment="production")
