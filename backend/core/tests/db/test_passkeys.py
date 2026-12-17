"""Passkeys and the SSO-only mode (D4-5 SP-19, ADR-0102): registration, sign-in without a
username, step-up, what is refused, and who the SSO-only mode covers."""

import base64
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict
from hirevion_core.db.session import Database
from hirevion_core.identity import passkeys
from hirevion_core.identity.fake_authenticator import FakeAuthenticator
from hirevion_core.identity.fake_saml_idp import FakeSamlIdp
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.passkeys import PasskeyRefused, PasskeyService
from hirevion_core.identity.passwords import PasswordPolicy, hash_password
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.security import get_security, set_security
from hirevion_core.identity.service import AuthService, LoginOk, MfaChallenge, SsoRequired
from hirevion_core.identity.sessions import SessionContext, create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import ConnectionInput, save_connection
from hirevion_core.models import OutboxEvent, Passkey, WebSession

pytestmark = pytest.mark.db

ORIGIN = "https://app.example.test"
SETTINGS = IdentitySettings(
    web_origin=ORIGIN,
    hibp_enabled=False,
    sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()),
)
PASSPHRASE = "a long synthetic passphrase 42"  # noqa: S105 (a test input)


class NoBreaches:
    async def is_breached(self, password: str) -> bool:
        return False


@dataclass(frozen=True)
class Person:
    organization_id: UUID
    user_id: UUID
    email: str
    context: SessionContext


@pytest.fixture
def service(app_db: Database, valkey: Redis) -> PasskeyService:
    return PasskeyService(app_db, valkey, SETTINGS, origins=[ORIGIN])


@pytest.fixture
def auth(app_db: Database, valkey: Redis) -> AuthService:
    return AuthService(app_db, valkey, policy=PasswordPolicy(NoBreaches()), settings=SETTINGS)


@pytest.fixture
def person(app_db: Database, make_organization, make_user) -> Callable[..., Awaitable[Person]]:
    async def make(organization_id: UUID | None = None, *, role: str = "recruiter") -> Person:
        org = organization_id or await make_organization("Acme")
        email = f"{role}-{os.urandom(4).hex()}@{org.hex[-8:]}.example.com"
        user_id = await make_user(
            org, email=email, roles=[role], password_hash=hash_password(PASSPHRASE)
        )
        async with app_db.tenant(org) as session:
            _, _, row = await create_session(
                session,
                user_id=user_id,
                organization_id=org,
                ip=None,
                user_agent=None,
                settings=SETTINGS,
                now=datetime.now(UTC),
            )
            context = SessionContext(row.id, user_id, org, row.csrf_hash)
        return Person(org, user_id, email, context)

    return make


async def register(service: PasskeyService, who: Person, key: FakeAuthenticator) -> Any:
    ceremony = await service.registration_options(who.context)
    return await service.register(
        who.context,
        ceremony.id,
        key.create(ceremony.options),
        "  My   laptop ",
        ip="203.0.113.9",
        user_agent="Test",
    )


async def sign_in(service: PasskeyService, key: FakeAuthenticator, **changes: Any) -> Any:
    ceremony = await service.login_options()
    return await service.login(
        ceremony.id, key.get(ceremony.options, **changes), ip="203.0.113.9", user_agent="Test"
    )


async def test_a_passkey_registers_signs_in_and_steps_up(
    service: PasskeyService, person, app_db: Database
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN, backed_up=True)
    ceremony = await service.registration_options(who.context)
    options = ceremony.options
    assert options["rp"] == {"id": "app.example.test", "name": "Hirevion"}
    assert options["user"]["name"] == who.email
    assert options["authenticatorSelection"]["residentKey"] == "required"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    assert options["attestation"] == "none" and options["excludeCredentials"] == []
    added = await service.register(
        who.context, ceremony.id, key.create(options), "  My   laptop ", ip=None, user_agent=None
    )
    assert (added.name, added.synced, added.transports) == (
        "My laptop",
        True,
        ["hybrid", "internal"],
    )
    login = await sign_in(service, key)
    assert login.context.user_id == who.user_id and login.session_token
    async with app_db.tenant(who.organization_id) as session:
        row = await session.scalar(select(Passkey).where(Passkey.id == added.id))
        assert row is not None and row.sign_count == 1 and row.last_used_at is not None
    again = await service.registration_options(who.context)
    assert [item["id"] for item in again.options["excludeCredentials"]] == [
        key.create(ceremony.options)["id"]
    ]
    step = await service.step_up_options(who.context)
    assert len(step.options["allowCredentials"]) == 1
    await service.step_up(who.context, step.id, key.get(step.options), ip=None, user_agent=None)
    async with app_db.tenant(who.organization_id) as session:
        web = await session.get_one(WebSession, who.context.session_id)
        assert web.stepped_up_at is not None


async def test_synced_passkeys_with_a_zero_counter_keep_working(
    service: PasskeyService, person
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN, counts=False)
    await register(service, who, key)
    for _ in range(2):
        assert (await sign_in(service, key)).context.user_id == who.user_id


async def test_a_copied_passkey_whose_counter_goes_back_is_refused(
    service: PasskeyService, person, audit_count
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN)
    await register(service, who, key)
    copy = key.clone()
    await sign_in(service, key)
    await sign_in(service, key)
    with pytest.raises(PasskeyRefused, match="invalid"):
        await sign_in(service, copy)
    assert await audit_count(who.organization_id, "auth.login.failed") == 1


async def test_ceremonies_are_single_use_and_bound(service: PasskeyService, person) -> None:
    who, other = await person(), await person()
    key = FakeAuthenticator(origin=ORIGIN)
    ceremony = await service.registration_options(who.context)
    created = key.create(ceremony.options)
    with pytest.raises(PasskeyRefused, match="expired"):
        await service.register(other.context, ceremony.id, created, "x", ip=None, user_agent=None)
    with pytest.raises(PasskeyRefused, match="expired"):
        await service.register(who.context, ceremony.id, created, "x", ip=None, user_agent=None)
    await register(service, who, key)
    login = await service.login_options()
    assertion = key.get(login.options)
    await service.login(login.id, assertion, ip=None, user_agent=None)
    with pytest.raises(PasskeyRefused, match="expired"):
        await service.login(login.id, assertion, ip=None, user_agent=None)
    step = await service.step_up_options(who.context)
    with pytest.raises(PasskeyRefused, match="expired"):
        await service.login(step.id, key.get(step.options), ip=None, user_agent=None)


@pytest.mark.parametrize("changes", [{"origin": "https://evil.example"}, {"rp_id": "example.test"}])
async def test_another_origin_or_relying_party_is_refused(
    service: PasskeyService, person, changes: dict[str, str]
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN)
    ceremony = await service.registration_options(who.context)
    with pytest.raises(PasskeyRefused, match="invalid"):
        await service.register(
            who.context,
            ceremony.id,
            key.create(ceremony.options, **changes),
            "x",
            ip=None,
            user_agent=None,
        )
    await register(service, who, key)
    with pytest.raises(PasskeyRefused, match="invalid"):
        await sign_in(service, key, **changes)


async def test_user_verification_is_required(service: PasskeyService, person) -> None:
    who = await person()
    with pytest.raises(PasskeyRefused, match="invalid"):
        await register(service, who, FakeAuthenticator(origin=ORIGIN, user_verified=False))


async def test_a_challenge_from_another_ceremony_is_refused(
    service: PasskeyService, person
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN)
    await register(service, who, key)
    first, second = await service.login_options(), await service.login_options()
    with pytest.raises(PasskeyRefused, match="invalid"):
        await service.login(second.id, key.get(first.options), ip=None, user_agent=None)


async def test_unknown_and_disabled_accounts_are_refused(
    service: PasskeyService, person, admin_engine: AsyncEngine
) -> None:
    who = await person()
    key = FakeAuthenticator(origin=ORIGIN)
    await register(service, who, key)
    with pytest.raises(PasskeyRefused, match="invalid"):
        await sign_in(service, FakeAuthenticator(origin=ORIGIN))
    async with admin_engine.begin() as connection:
        await connection.execute(
            text("UPDATE users SET status = 'disabled' WHERE id = :id"), {"id": who.user_id}
        )
    with pytest.raises(PasskeyRefused, match="invalid"):
        await sign_in(service, key)


async def test_only_your_own_passkey_steps_you_up(service: PasskeyService, person) -> None:
    who, other = await person(), await person()
    mine, theirs = FakeAuthenticator(origin=ORIGIN), FakeAuthenticator(origin=ORIGIN)
    await register(service, who, mine)
    await register(service, other, theirs)
    step = await service.step_up_options(who.context)
    with pytest.raises(PasskeyRefused, match="invalid"):
        await service.step_up(
            who.context, step.id, theirs.get(step.options), ip=None, user_agent=None
        )
    with pytest.raises(PasskeyRefused, match="none"):
        await service.step_up_options((await person()).context)


async def test_managing_passkeys(
    service: PasskeyService, person, monkeypatch: pytest.MonkeyPatch
) -> None:
    who, other = await person(), await person()
    first = await register(service, who, FakeAuthenticator(origin=ORIGIN))
    renamed = await service.rename(who.context, first.id, "Phone", ip=None, user_agent=None)
    assert renamed.name == "Phone"
    with pytest.raises(PasskeyRefused, match="name"):
        await service.rename(who.context, first.id, " ", ip=None, user_agent=None)
    with pytest.raises(PasskeyRefused, match="not_found"):
        await service.remove(other.context, first.id, ip=None, user_agent=None)
    monkeypatch.setattr(passkeys, "MAX_PASSKEYS", 2)
    await register(service, who, FakeAuthenticator(origin=ORIGIN))
    with pytest.raises(PasskeyRefused, match="limit"):
        await service.registration_options(who.context)
    await service.remove(who.context, first.id, ip=None, user_agent=None)
    assert [item.name for item in await service.list(who.context)] == ["My laptop"]


# The SSO-only mode


async def require_sso(app_db: Database, admin: Person) -> None:
    actor = Actor(admin.user_id, admin.organization_id, frozenset(permissions_for(["org_admin"])))
    async with app_db.tenant(admin.organization_id) as session:
        with pytest.raises(Conflict, match="sso-not-configured"):
            async with session.begin_nested():
                await set_security(session, actor, mfa="optional", sso_only=True)
        await save_connection(
            session,
            actor,
            ConnectionInput(
                provider="saml",
                name="Acme SAML",
                client_id=None,
                client_secret=None,
                metadata_xml=FakeSamlIdp().metadata(),
            ),
            settings=SETTINGS,
            oidc=OidcClient(allow_private=False),
        )
        policy = await set_security(session, actor, mfa="optional", sso_only=True)
    assert policy.sso_only is True


async def test_sso_only_takes_passwords_and_passkeys_from_members_not_admins(
    service: PasskeyService, auth: AuthService, person, app_db: Database, audit_count
) -> None:
    admin = await person(role="org_admin")
    member = await person(admin.organization_id)
    member_key, admin_key = FakeAuthenticator(origin=ORIGIN), FakeAuthenticator(origin=ORIGIN)
    await register(service, member, member_key)
    await register(service, admin, admin_key)
    await require_sso(app_db, admin)
    async with app_db.tenant(admin.organization_id) as session:
        assert (await get_security(session, admin.organization_id)).sso_only is True
    assert isinstance(
        await auth.login(member.email, PASSPHRASE, ip=None, user_agent=None), SsoRequired
    )
    wrong = await auth.login(member.email, "not the password at all", ip=None, user_agent=None)
    assert not isinstance(wrong, SsoRequired), "a wrong password reveals nothing"
    assert isinstance(
        await auth.login(admin.email, PASSPHRASE, ip=None, user_agent=None), LoginOk | MfaChallenge
    )
    with pytest.raises(PasskeyRefused, match="sso_required"):
        await sign_in(service, member_key)
    assert (await sign_in(service, admin_key)).context.user_id == admin.user_id
    refused = await auth.step_up(member.context, PASSPHRASE, ip=None, user_agent=None)
    assert refused == "sso_required"
    assert await auth.step_up(admin.context, PASSPHRASE, ip=None, user_agent=None) == "ok"
    for call in (service.registration_options, service.step_up_options):
        with pytest.raises(PasskeyRefused, match="sso_required"):
            await call(member.context)
    view = await auth.session_view(member.context)
    assert (view.sso_only, view.has_passkey) == (True, True)
    assert not (await auth.session_view(admin.context)).sso_only
    await auth.request_reset(member.email, ip=None, user_agent=None)
    await auth.request_reset(admin.email, ip=None, user_agent=None)
    async with app_db.tenant(admin.organization_id) as session:
        resets = await session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.payload["template"].astext == "reset_password")
        )
    assert resets == 1, "only the admin's reset email goes"
    assert await audit_count(admin.organization_id, "auth.login.refused") == 2
